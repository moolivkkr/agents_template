#!/usr/bin/env python3
"""workspace-setup.py: reads a workspace definition, decides what each of its folders needs, and installs that.

  workspace-setup.py [PATH ...] [--apply] [--mode warn|enforce|off] [--main DIR] [--as NAME=project|plain|skip ...] [--busy-ok] [--json]

PATH is one of
  a workspace file   *.code-workspace (VS Code, Cursor, Devin Desktop and other editors built on VS Code), *.sublime-project, .idea/jb-workspace.xml or
                     .idea/modules.xml (JetBrains), *.sln, *.slnx (Visual Studio), *.xcworkspace (Xcode), .gitmodules, go.work
  a folder           the first of these files in it that names several folders, else the repositories in it
  several folders    the main one first; for tools that keep no such file (Zed, Grok Build, a terminal)
Without --apply it only shows the plan. What a folder gets:
  main      the folder sessions start in (the first one, or --main): .claude/hooks/workspace.py, .claude/workspace.json, one settings entry per event
  project   a repository that uses the framework: its hooks and settings brought up to date (startup-project-update.sh)
  plain     code without the framework: nothing installed; agents can be sent to it, no phase checks. Adopt it with `/init --from-code`
  docs      no code: nothing
  worktree  a linked worktree: nothing; it counts as its repository
Never commits, never removes or changes settings of yours. A folder where a Claude session wrote in the last 15 minutes is left alone unless --busy-ok.
Exit: 0 done or nothing to do, 1 something was left out, 2 bad input."""
import argparse, glob, json, os, re, subprocess, sys, time
import xml.etree.ElementTree as ET
from urllib.parse import unquote

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
EVENTS = ("SessionStart", "PreToolUse", "PostToolUse", "PermissionDenied", "SubagentStart", "SubagentStop", "TaskCreated", "TaskCompleted", "Stop", "StopFailure")
# Claude Code and Grok Build set the first variable, Devin the second
COMMAND = 'python3 "${CLAUDE_PROJECT_DIR:-${DEVIN_PROJECT_DIR:-.}}"/.claude/hooks/workspace.py'
CODE = re.compile(r"\.(go|py|ts|tsx|js|jsx|mjs|rs|java|kt|kts|scala|rb|php|cs|c|cc|cpp|h|hpp|swift|m|dart|ex|exs|clj|sql|vue|svelte|tf|proto|sh)$")
NOT_CODE = re.compile(r"(^|/)(\.claude|\.github|docs?|artifacts|presentations?|node_modules|vendor|scripts?|requirements|contracts)/")


class Bad(Exception):
    pass


def git(d, *a):
    r = subprocess.run(["git", "-C", d, *a], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def jsonc(text):
    """JSON with comments and trailing commas, as editors write it."""
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
    return json.loads(re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', lambda m: m.group(1) or "", text))


def repo_of(p):
    """The repository a file or folder lies in, else the folder itself."""
    d = p if os.path.isdir(p) else os.path.dirname(p)
    top = git(d, "rev-parse", "--show-toplevel") if os.path.isdir(d) else None
    return os.path.realpath(top or d)


def folders_key(f):
    """VS Code and everything built on it (Cursor, Devin Desktop, Windsurf, Kiro ...), and Sublime Text: {"folders": [{"name", "path" or "uri"}]}."""
    try:
        doc = jsonc(open(f, encoding="utf-8").read())
        out = []
        for x in doc["folders"]:
            p = x.get("path")
            if p is None and str(x.get("uri", "")).startswith("file://"):
                p = unquote(x["uri"][7:])
            if p is None and x.get("uri"):
                print(f"workspace-setup: left out, not on this machine: {x['uri']}", file=sys.stderr)
            if p is not None:
                p = os.path.realpath(os.path.join(os.path.dirname(f), os.path.expanduser(p)))
                out.append((x.get("name") or os.path.basename(p), p))
        return out
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Bad(f"{f} isn't a workspace definition with \"folders\": {e}")


def xml_paths(f, *names):
    """The values of these attributes in an XML file."""
    try:
        return [e.attrib[n] for e in ET.parse(f).iter() for n in names if e.attrib.get(n)]
    except (ET.ParseError, OSError) as e:
        raise Bad(f"{f}: {e}")


def jetbrains(f, base):
    """.idea/jb-workspace.xml: <project path="$PROJECT_DIR$/../api">. .idea/modules.xml: <module filepath="$PROJECT_DIR$/../api/.idea/api.iml">, also of attached projects."""
    out = []
    for p in xml_paths(f, "path", "filepath"):
        p = os.path.realpath(p.replace("$PROJECT_DIR$", base).replace("$USER_HOME$", os.path.expanduser("~")))
        d = os.path.dirname(p) if p.endswith(".iml") else p
        d = os.path.dirname(d) if os.path.basename(d) == ".idea" else d
        out.append(repo_of(d) if p.endswith(".iml") else d)
    return out


def solution(f):
    """Visual Studio .sln, .slnx and Xcode .xcworkspace: the repositories that their projects lie in."""
    base = os.path.dirname(f)
    if f.endswith(".sln"):
        ps = re.findall(r'^Project\([^)]*\)\s*=\s*"[^"]*",\s*"([^"]+\.\w+proj)"', open(f, encoding="utf-8-sig", errors="replace").read(), re.M)
    elif f.endswith(".slnx"):
        ps = [p for p in xml_paths(f, "Path") if re.search(r"\.\w+proj$", p)]
    else:
        ps = [p.split(":", 1)[-1] for p in xml_paths(os.path.join(f, "contents.xcworkspacedata"), "location") if not p.startswith(("self:", "developer:"))]
    return [repo_of(os.path.realpath(os.path.join(base, p.replace("\\", "/")))) for p in ps]


def from_file(f):
    """(label, folders); the first folder is the one that sessions start in."""
    base, name = os.path.dirname(f), os.path.basename(f)
    if name in ("jb-workspace.xml", "modules.xml"):
        base = os.path.dirname(base)
        ps = jetbrains(f, base)
    elif f.endswith((".sln", ".slnx", ".xcworkspace")):
        ps, base = solution(f), repo_of(base)
    elif name == ".gitmodules":
        out = git(base, "config", "-f", ".gitmodules", "--get-regexp", r"\.path$") or ""
        ps = [os.path.realpath(os.path.join(base, l.split(None, 1)[1])) for l in out.splitlines()]
    elif name == "go.work":
        s = re.sub(r"//.*", "", open(f).read())
        ps = [os.path.realpath(os.path.join(base, u.strip('"'))) for u in " ".join(re.findall(r"^use\s*\(([^)]*)\)", s, re.M) + re.findall(r"^use\s+([^\s(]+)", s, re.M)).split()]
    else:
        fs = folders_key(f)
        if not fs:
            raise Bad(f"{f} lists no local folders")
        if name.endswith(".sublime-project") and all(p != base for _, p in fs):
            fs.insert(0, (os.path.basename(base), base))
        return name, fs
    ps = [p for p in dict.fromkeys(ps) if p != base]
    return name, [(os.path.basename(base), base)] + [(os.path.basename(p), p) for p in ps]


# in this order; the first that names more than one folder is used
KINDS = ("*.code-workspace", "*.sublime-project", ".idea/jb-workspace.xml", ".idea/modules.xml", "*.xcworkspace", "*.slnx", "*.sln", ".gitmodules", "go.work")


def definition(paths):
    """(what was read, [(name, folder)]) with the first folder the one that sessions start in."""
    paths = [os.path.realpath(os.path.expanduser(p)) for p in paths]
    if len(paths) > 1:
        if not all(map(os.path.isdir, paths)):
            raise Bad("several paths must all be folders, the main one first: " + ", ".join(p for p in paths if not os.path.isdir(p)))
        return "the folders you named", [(os.path.basename(p), p) for p in paths]
    path = paths[0]
    if not os.path.exists(path):
        raise Bad(f"not found: {path}")
    if os.path.basename(path) == ".idea":
        path = os.path.dirname(path)
    if os.path.isfile(path) or path.endswith(".xcworkspace"):
        return from_file(path)
    for k in KINDS:
        fs = sorted(glob.glob(os.path.join(glob.escape(path), k)))
        many = [x for x in map(from_file, fs) if len({p for _, p in x[1]}) > 1] if fs else []
        if len(many) > 1:
            raise Bad("several workspace files, name one: " + ", ".join(x[0] for x in many))
        if many:
            return many[0]
    kids = [os.path.join(path, d) for d in sorted(os.listdir(path)) if not d.startswith(".") and os.path.isdir(os.path.join(path, d, ".git"))]
    if kids:
        return "the repositories in the folder", [(os.path.basename(p), p) for p in [path] + kids]
    raise Bad(f"no workspace file in {path} that names several folders, and no repositories in it. Name the folders yourself, the main one first")


def busy(d):
    """Did a Claude session that started in this folder write in the last 15 minutes?"""
    slug = re.sub(r"[^A-Za-z0-9]", "-", d)
    return any(time.time() - os.path.getmtime(f) < 900 for f in glob.glob(os.path.expanduser(f"~/.claude/projects/{glob.escape(slug)}/*.jsonl")))


def role_of(d):
    """(role, why)"""
    if not os.path.isdir(d):
        return "missing", "folder not found"
    g = os.path.join(d, ".git")
    if os.path.isfile(g):
        m = re.search(r"gitdir:\s*(.+?)[/\\]\.git[/\\]worktrees[/\\]", open(g).read())
        if m:
            return "worktree", "linked worktree of " + os.path.basename(m.group(1))
    has = lambda *ps: next((p for p in ps if glob.glob(os.path.join(d, p))), None)
    sign = has(".claude/hooks/.framework-manifest.json", ".claude/hooks/verify-gate.sh", "docs/design/phases/*/PHASE_PLAN.md", "agent_state/phases/*/roster.json")
    if sign:
        return "project", "uses the framework (" + sign + ")"
    if git(d, "rev-parse", "--show-toplevel") is None:
        files = [os.path.relpath(p, d) for k in ("*", "*/*", "*/*/*", "*/*/*/*") for p in glob.glob(os.path.join(glob.escape(d), k))]
    else:
        files = (git(d, "ls-files", ".") or "").splitlines()
    n = sum(1 for f in files if CODE.search(f) and not NOT_CODE.search(f))
    return ("plain", f"{n} code files, no framework") if n >= 3 else ("docs", "no code of its own")


def updater(d, a, dry):
    cmd = ["bash", os.path.join(HERE, "startup-project-update.sh"), "--project", d, "--quiet"] if not dry else \
          ["bash", os.path.join(HERE, "startup-project-update.sh"), "--project", d, "--dry-run"]
    for k in ("source", "settings"):
        if getattr(a, k):
            cmd += ["--" + k, getattr(a, k)]
    r = subprocess.run(cmd + (["--no-build"] if a.no_build else []), capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def service_plan(d, a):
    rc, out = updater(d, a, True)
    if rc not in (0, 1):
        return ["the updater can't run here: " + (out.strip().splitlines() or ["no message"])[-1]], True
    L = []
    for key, label in (("hooks added: ", "add"), ("hooks refreshed (stale): ", "refresh")):
        m = re.search(r"^\s*" + re.escape(key) + "(.+)$", out, re.M)
        if m and m.group(1).strip() not in ("none", "-", "0"):
            L.append(f"{label} {m.group(1).strip()}")
    m = re.search(r"locally modified, kept: (.+?) \(", out)
    if m:
        L.append(f"keep your edited {m.group(1)}")
    m = re.search(r"settings\.json: added (.+)$", out, re.M)
    if re.search(r"settings\.json: (?!added|current|already|up to date)", out):
        L.append("write .claude/settings.json")
    if m:
        L.append("switch on " + ", ".join(dict.fromkeys(re.findall(r"\+ ([\w.-]+)", m.group(1))) or ["missing settings"]))
    change = re.search(r"files that would change: (.+)$", out, re.M)
    return L or ["up to date"], bool(change and change.group(1).strip() != "none")


def write(p, text, mode=0o644):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp-ws", "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(p + ".tmp-ws", mode)
    os.replace(p + ".tmp-ws", p)


def main_files(root, source, members, mode):
    """{path: (new text, file mode)} of the main folder's files that would change, and one line per change."""
    out, say = {}, []
    src, dst = open(os.path.join(HERE, "workspace.py"), encoding="utf-8").read(), os.path.join(root, ".claude/hooks/workspace.py")
    if not os.path.isfile(dst) or open(dst, encoding="utf-8").read() != src:
        out[dst] = (src, 0o755); say.append(("refresh" if os.path.exists(dst) else "add") + " the router .claude/hooks/workspace.py")
    p = os.path.join(root, ".claude/workspace.json")
    old = json.load(open(p)) if os.path.isfile(p) else {}
    doc = {"schema": 1, "source": source, "mode": mode or old.get("mode") or "warn", "members": members}
    if old != doc:
        out[p] = (json.dumps(doc, indent=2) + "\n", 0o644); say.append(f"write .claude/workspace.json ({len(members)} members, mode {doc['mode']})")
    p = os.path.join(root, ".claude/settings.json")
    old = json.load(open(p)) if os.path.isfile(p) else {}
    if not isinstance(old, dict) or not isinstance(old.get("hooks", {}), dict):
        raise Bad(f"{p}: unexpected content, nothing changed")
    new = json.loads(json.dumps(old)); hooks = new.setdefault("hooks", {}); gone = 0
    for ev in list(hooks):                                  # the framework's earlier router would run every check twice
        for g in hooks[ev]:
            k = [h for h in g.get("hooks") or [] if "/.claude/hooks/estate-dispatch.py" not in str(h.get("command"))]
            gone += len(g.get("hooks") or []) - len(k); g["hooks"] = k
        hooks[ev] = [g for g in hooks[ev] if g["hooks"]] if gone else hooks[ev]
    stale = [h for g in sum((v for v in hooks.values()), []) for h in g.get("hooks") or [] if "/.claude/hooks/workspace.py" in str(h.get("command")) and h["command"] != COMMAND]
    for h in stale:
        h["command"] = COMMAND
    if stale:
        say.append(f"refresh the router's own command in {len(stale)} settings entries")
    add = [ev for ev in EVENTS if not any("/.claude/hooks/workspace.py" in str(h.get("command")) for g in hooks.get(ev) or [] for h in g.get("hooks") or [])]
    for ev in add:
        hooks.setdefault(ev, []).append({"hooks": [{"type": "command", "command": COMMAND, "timeout": 90}]})
    if gone:
        say.append(f"replace {gone} entries of the earlier router estate-dispatch.py")
    if add:
        say.append(f"add the router to .claude/settings.json for {len(add)} events")
    if new != old:
        out[p] = (json.dumps(new, indent=2, ensure_ascii=False) + "\n", 0o644)
    return out, say


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", nargs="*", default=["."]); ap.add_argument("--apply", action="store_true"); ap.add_argument("--mode", choices=("warn", "enforce", "off"))
    ap.add_argument("--main"); ap.add_argument("--as", dest="roles", action="append", default=[], metavar="NAME=ROLE"); ap.add_argument("--busy-ok", action="store_true")
    ap.add_argument("--json", action="store_true"); ap.add_argument("--no-build", action="store_true"); ap.add_argument("--source"); ap.add_argument("--settings")
    a = ap.parse_args()
    try:
        source, folders = definition(a.path)
        root = os.path.realpath(os.path.expanduser(a.main)) if a.main else folders[0][1]
        if not os.path.isdir(root):
            raise Bad(f"the main folder doesn't exist: {root}")
        want = dict(x.split("=", 1) for x in a.roles if "=" in x)
        names = {n for n, _ in folders} | {os.path.basename(p) for _, p in folders}
        if set(want) - names or set(want.values()) - {"project", "plain", "skip"} or len(want) != len(a.roles):
            raise Bad("--as takes NAME=project, NAME=plain or NAME=skip with a name from the workspace: " + ", ".join(sorted(names)))
        rows, members, seen, used = [], [], {root}, set()
        if not any(p == root for _, p in folders):
            folders.insert(0, (os.path.basename(root), root))
        for label, d in folders:
            base = os.path.basename(d)
            role, why = role_of(d)
            forced = want.get(label) or want.get(base)
            if forced and role != "missing":
                role, why = forced, "you chose this"
            row = {"name": base, "path": d, "role": role, "why": why, "do": [], "change": False, "busy": os.path.isdir(d) and busy(d)}
            if d in seen and d != root:
                row.update(role="skip", why="listed twice")
            seen.add(d)
            if row["role"] == "project" and os.path.realpath(os.path.join(HERE, "..")) != d:
                row["do"], row["change"] = service_plan(d, a)
            if d != root and row["role"] in ("project", "plain", "docs"):
                name = base if base not in used else re.sub(r"\W+", "-", label).strip("-")
                used.add(name)
                members.append({"name": name, "path": os.path.relpath(d, root), "role": "project" if row["role"] == "project" else "plain"})
                row["name"] = name
            rows.append(row)
        files, say = main_files(root, source, members, a.mode)
        m = next(r for r in rows if r["path"] == root)
        m["main"] = True
        m["do"] = say + m["do"]
    except (Bad, ValueError) as e:
        print(f"workspace-setup: {e}", file=sys.stderr)
        return 2
    rc = 0
    if a.apply:
        for r in rows:
            if not (r["change"] or r.get("main") and files):
                r["result"] = "nothing to do"
            elif r["busy"] and not a.busy_ok:
                r["result"] = "LEFT ALONE: a Claude session is active there"; rc = 1
            else:
                if r.get("main"):
                    for p, (text, mode) in files.items():
                        write(p, text, mode)
                r["result"] = "done"
                if r["change"]:
                    c, out = updater(r["path"], a, False)
                    if c == 1:
                        r["result"] = "done; an edited hook was kept"
                    elif c:
                        r["result"], rc = "FAILED: " + (out.strip().splitlines() or ["no message"])[-1], 1
    if a.json:
        print(json.dumps({"source": source, "main": root, "applied": a.apply, "folders": rows}, indent=1))
        return rc
    print(f"workspace: {source}; sessions start in {root}\n")
    for r in rows:
        print(f"{r['name']}  [{'main' + ('' if r['role'] in ('docs', 'plain') else ' + ' + r['role']) if r.get('main') else r['role']}]  {r['why']}" + ("  (a session is active there)" if r["busy"] else ""))
        for x in r["do"] or ["install nothing"]:
            print("    " + x)
        if "result" in r:
            print("    -> " + r["result"])
    print("\nNothing is committed. " + ("Start a new session in the main folder." if a.apply else "Nothing was changed: add --apply to install."))
    return rc


if __name__ == "__main__":
    sys.exit(main())
