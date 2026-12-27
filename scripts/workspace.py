#!/usr/bin/env python3
"""workspace.py: lets one session in a main folder drive changes in several project folders, each with its own checks.

Claude Code loads hooks only from the folder a session starts in. In a workspace of several folders the projects' own hooks
therefore never run. This router is the only hook of the main folder; for each event it runs the hooks that the project
concerned has in ITS .claude/settings.json, with CLAUDE_PROJECT_DIR set to that project. It knows nothing about any one project.

  (hook mode, event JSON on stdin)
  workspace.py status [--json]        per project: open phase, what is running, ready and missing; what would have been refused

Set up by `workspace-setup.py`, which reads the workspace definition and writes .claude/workspace.json:
  {"mode": "warn|enforce|off", "members": [{"name": "api", "path": "../api", "role": "project|plain"}]}
warn: a refusal of a project's hook is logged (and shown when it concerns starting an agent), never applied. enforce: it applies.

Which project an event belongs to
  start of an agent   the line `REPO: <name>` in its prompt; else the one member its prompt has paths of; else the member the session is in;
                      else the project of the agent that starts it. `ROLE: <agent>` uses that project's agent file with a general agent.
  inside an agent     the project it was started for, plus any member whose files the call names
  the main session    the member whose files the call names, else the member it is in; at Stop every project the session worked in
A linked worktree counts as its repository, wherever it lies. State: .claude/.workspace/ (ignores itself in git).
Devin and Grok Build load .claude/settings.json too: their events are translated (native()), so the projects' hooks always see Claude Code's names.
Off for one session: SDLC_WORKSPACE=0. A bug here must never stop work: any error ends with exit 0."""
import concurrent.futures as cf, glob, json, os, re, shlex, subprocess, sys, time

sys.dont_write_bytecode = True
SELF = "workspace.py"
# never run for a project from the main folder: they steer or greet a session of their own
NOT_ROUTED = {SELF, "estate-dispatch.py", "autonomous-continue.sh", "autonomous-reorient.sh", "autonomous-stopfailure.sh", "inject-project-facts.sh"}
TREE_HOOKS = {"manifest-write-check.sh"}                    # checks files of the checkout that was written to; the others keep state in the main checkout
SPAWN = ("Agent", "Task")
GENERAL = ("", "general-purpose", "claude", "fork", "subagent_general")
# other agents' tool names (docs.devin.ai lifecycle-hooks, grok-build user-guide 10-hooks) -> Claude Code's
TOOLS = {"exec": "Bash", "run_terminal_command": "Bash", "read": "Read", "read_file": "Read", "edit": "Edit", "search_replace": "Edit", "apply_patch": "Edit", "write": "Write",
         "notebook_edit": "NotebookEdit", "grep": "Grep", "glob": "Glob", "list_dir": "Glob", "run_subagent": "Agent", "spawn_subagent": "Agent", "todo_write": "TodoWrite"}
LINE = lambda key, s: (re.findall(rf"^[ \t>*`-]*{key}:[ \t]*`?([^\n`]+?)`?[ \t]*$", s, re.M) or [""])[0]


def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def real(p, base=""):
    return os.path.realpath(os.path.join(base, os.path.expanduser(p)))


def inside(p, d):
    return p == d or p.startswith(d.rstrip(os.sep) + os.sep)


class Workspace:
    def __init__(self, root):
        self.root = os.path.realpath(root)
        doc = load(os.path.join(root, ".claude/workspace.json"))
        self.doc = doc if isinstance(doc, dict) else {}
        self.mode = self.doc.get("mode", "warn")
        self.state = os.path.join(self.root, ".claude/.workspace")
        self.members = {}
        for m in self.doc.get("members") or []:
            if isinstance(m, dict) and isinstance(m.get("name"), str) and isinstance(m.get("path"), str):
                p = real(m["path"], self.root)
                if p != self.root and os.path.isdir(p):
                    self.members[m["name"]] = p
        self.trees = {}

    def of_path(self, p):
        """(member, checkout) of a path: the innermost member it lies in, or the member whose linked worktree it lies in."""
        hit = max((n for n, d in self.members.items() if inside(p, d)), key=lambda n: len(self.members[n]), default=None)
        d, seen = p, []
        while True:                                         # a worktree may lie anywhere, also inside another member
            if d in self.trees:
                found = self.trees[d]; break
            seen.append(d)
            g = os.path.join(d, ".git")
            if os.path.isfile(g):
                found = None
                try:
                    m = re.match(r"gitdir:\s*(.+?)[/\\]\.git[/\\]worktrees[/\\][^/\\]+\s*$", open(g).read())
                    main = real(m.group(1), d) if m else None
                    found = next(((n, d) for n, r in self.members.items() if r == main), None)
                except OSError:
                    pass
                break
            if os.path.isdir(g) or os.path.dirname(d) == d:
                found = None; break
            d = os.path.dirname(d)
        for s in seen:
            self.trees[s] = found
        return found or ((hit, self.members[hit]) if hit else None)

    def named(self, text):
        """The member that a REPO value means: its name, its folder name or a path."""
        t = text.strip().strip("\"'")
        for n, d in self.members.items():
            if t.lower() in (n.lower(), os.path.basename(d).lower()):
                return n
        w = self.of_path(real(t, self.root)) if "/" in t else None
        return w[0] if w else None

    # ── what this session knows: append-only, so that agents of one message can't lose each other's lines ──
    def file(self, sid):
        return os.path.join(self.state, "session-" + re.sub(r"[^\w-]", "_", str(sid or "none")) + ".jsonl")

    def note(self, sid, **x):
        os.makedirs(self.state, exist_ok=True)
        ig = os.path.join(self.state, ".gitignore")
        if not os.path.exists(ig):
            with open(ig, "w") as f:
                f.write("*\n")
        with open(self.file(sid), "a") as f:
            f.write(json.dumps({"ts": round(time.time(), 1), **x}) + "\n")

    def notes(self, sid):
        try:
            with open(self.file(sid)) as f:
                return [json.loads(l) for l in f if l.endswith("\n")]
        except (OSError, ValueError):
            return []


def native(ev):
    """(the event in Claude Code's words, the agent's own tool input or None when Claude Code sent it, the name of its prompt field)."""
    if not (os.environ.get("DEVIN_PROJECT_DIR") or os.environ.get("GROK_HOOK_EVENT") or "toolName" in ev or "hookEventName" in ev):
        return ev, None, "prompt"
    out = {re.sub(r"(?<=[a-z])([A-Z])", lambda m: "_" + m.group(1).lower(), k): v for k, v in ev.items()}
    out["hook_event_name"] = ev.get("hook_event_name") or "".join(w.capitalize() for w in str(ev.get("hookEventName") or "").split("_"))
    if out.get("subagent_type"):
        out.setdefault("agent_type", out["subagent_type"])
    own = out.get("tool_input") if isinstance(out.get("tool_input"), dict) else {}
    ti, name = dict(own), str(out.get("tool_name") or "")
    first = lambda *ks: next((k for k in ks if isinstance(own.get(k), str)), ks[0])
    key = first("prompt", "task", "instructions", "message")
    if name:
        out["tool_name"] = tool = TOOLS.get(name, name)
        if tool == "Agent":
            ti["prompt"], ti["subagent_type"] = own.get(key, ""), own.get(first("subagent_type", "profile", "agent")) or ""
            out.setdefault("tool_use_id", f"call-{time.time_ns()}")
        elif tool in ("Read", "Edit", "Write"):
            f = own.get(first("file_path", "path", "target_file", "file", "filename"))
            f = f or (re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", "\n".join(v for v in own.values() if isinstance(v, str)), re.M) or [None])[0]
            if f:
                ti["file_path"] = f
        out["tool_input"] = ti
    return out, own, key


def paths_in(text, base):
    """Paths in free text or a shell command: absolute, ~ and relative ones with a slash."""
    out = []
    for t in re.findall(r"(?<![\w:/.~$-])(?:~|\.{1,2})?/?[\w.@+-]+(?:/[\w.@+-]+)*/?", text):
        if "/" in t:
            out.append(real(t.rstrip("/."), base))
    return out


def command_paths(cmd, cwd):
    out, base = [], cwd
    for m in re.finditer(r"(?:^|[;&|(\s])(?:cd|pushd|git\s+-C|make\s+-C)\s+(\"[^\"]+\"|'[^']+'|[^\s;&|)]+)", cmd):
        base = real(m.group(1).strip("\"'"), base)
        out.append(base)
    return out + paths_in(cmd, out[0] if out else cwd)


def touched(ws, ev):
    """{member: checkout} of the files a tool call names."""
    ti, cwd, ps = ev.get("tool_input") or {}, ev.get("cwd") or ws.root, []
    for k in ("file_path", "notebook_path", "path"):
        if isinstance(ti.get(k), str) and ti[k]:
            ps.append(real(ti[k], cwd))
    if isinstance(ti.get("command"), str):
        ps += command_paths(ti["command"], cwd)
    out = {}
    for p in ps:
        w = ws.of_path(p)
        if w:
            out.setdefault(*w)
    return out


def home_of_spawn(ws, ev, notes):
    """(member or None, how it was found) for an agent that is about to start."""
    ti = ev.get("tool_input") or {}
    text = f"{ti.get('description', '')}\n{ti.get('prompt', '')}"
    said = LINE("REPO", text)
    if said:
        return ws.named(said), "REPO line"
    ms = {w[0] for w in map(ws.of_path, {real(str(ti["cwd"]), ws.root)} if ti.get("cwd") else set(paths_in(text, ws.root))) if w}
    if len(ms) == 1:
        return ms.pop(), "paths in the prompt"
    if ms:
        return None, "several projects: " + ", ".join(sorted(ms))
    if ev.get("agent_id"):
        h = home_of_agent(ws, ev, notes)
        if h.get("home"):
            return h["home"], "the agent that started it"
    w = ws.of_path(real(ev.get("cwd") or ws.root))
    return (w[0], "the session's folder") if w else (None, "no project named")


def home_of_agent(ws, ev, notes):
    """The note of the spawn that started this agent. Claude Code's own record of the agent names the call; until it exists, the oldest
    unclaimed spawn of the same type (agents of one message start in order)."""
    aid = str(ev.get("agent_id") or "")
    spawns = {n["call"]: n for n in notes if n.get("call")}
    t = str(ev.get("transcript_path") or "")
    if aid and re.fullmatch(r"[\w-]+", aid):
        for d in (os.path.join(os.path.splitext(t)[0], "subagents"), os.path.dirname(t)):
            m = load(os.path.join(d, f"agent-{aid}.meta.json"))
            if isinstance(m, dict) and m.get("toolUseId") in spawns:
                return spawns[m["toolUseId"]]
    mine = [n["claim"] for n in notes if n.get("agent") == aid and n.get("claim") in spawns]
    if mine:
        return spawns[mine[-1]]
    if ev.get("hook_event_name") == "SubagentStart":
        taken = {n["claim"] for n in notes if n.get("claim")}
        for c, n in spawns.items():
            if c not in taken and n["type"] == str(ev.get("agent_type") or "") and time.time() - n["ts"] < 120:
                return n
    return {}


def agent_file(d, role):
    for base in (os.path.join(d, ".claude/agents"), os.path.expanduser("~/.claude/agents")):
        for sub in ("generated", "", "core"):
            p = os.path.join(base, sub, role + ".md")
            if re.fullmatch(r"[\w-]+", role) and os.path.isfile(p):
                return p
    return None


# ─── the project's own hooks ────────────────────────────────────────────────────────────────────────
def hooks_of(d, ev):
    """[(script path, args, timeout)] of the hooks in d/.claude/settings.json for this event. Only scripts in d/.claude/hooks count."""
    name, what = ev.get("hook_event_name"), ev.get("tool_name") or ev.get("agent_type") or ev.get("source") or ""
    base, out = os.path.realpath(os.path.join(d, ".claude/hooks")), []
    doc = load(os.path.join(d, ".claude/settings.json"))
    groups = (doc.get("hooks") if isinstance(doc, dict) else None) or {}
    for g in groups.get(name) or []:
        m = g.get("matcher") or "*"
        try:
            if m != "*" and not re.fullmatch(m, what):
                continue
        except re.error:
            continue
        for h in g.get("hooks") or []:
            cmd = str(h.get("command") or "").replace('"$CLAUDE_PROJECT_DIR"', "@@").replace("$CLAUDE_PROJECT_DIR", "@@").replace("${CLAUDE_PROJECT_DIR}", "@@")
            try:
                tok = shlex.split(cmd)
            except ValueError:
                continue
            tok = tok[1:] if tok and os.path.basename(tok[0]) in ("python3", "python", "bash", "sh", "node") else tok
            if not tok or any(c in cmd for c in ";|&<>`$"):
                continue                                    # only a plain call of one script
            p = os.path.realpath(os.path.join(d, tok[0].replace("@@", d)))
            if os.path.dirname(p) == base and os.path.isfile(p) and os.path.basename(p) not in NOT_ROUTED:
                out.append((p, tok[1:], min(float(h.get("timeout") or 60), 80)))
    return out


def run(job):
    member, d, (p, args, limit), ev, root = job
    argv = [sys.executable, p] if p.endswith(".py") else ["node", p] if p.endswith(".mjs") else ["bash", p]
    env = dict(os.environ, CLAUDE_PROJECT_DIR=d, SDLC_WORKSPACE_ROOT=root)
    r = {"member": member, "dir": d, "hook": os.path.basename(p), "context": "", "input": None, "refused": ""}
    try:
        x = subprocess.run(argv + args, input=json.dumps(ev), text=True, capture_output=True, cwd=d, env=env, timeout=limit)
    except (OSError, subprocess.TimeoutExpired) as e:
        return dict(r, error=type(e).__name__)
    if x.returncode == 2:
        r["refused"] = x.stderr.strip() or "refused"
        return r
    for part in [x.stdout] if x.stdout.count("\n") < 2 or x.stdout.lstrip().startswith("{\n") else x.stdout.splitlines():
        try:
            o = json.loads(part)
        except ValueError:
            continue                                        # plain text is only context at SessionStart, which isn't routed
        if not isinstance(o, dict):
            continue
        h = o.get("hookSpecificOutput") if isinstance(o.get("hookSpecificOutput"), dict) else {}
        r["context"] = "\n".join(s for s in (r["context"], str(h.get("additionalContext") or "")) if s)
        r["input"] = h.get("updatedInput") or r["input"]
        if h.get("permissionDecision") in ("deny", "ask") or o.get("decision") == "block" or o.get("continue") is False:
            r["refused"] = str(h.get("permissionDecisionReason") or o.get("reason") or o.get("stopReason") or "refused")
    return r


def phases(d):
    """(newest phase, 'passed' or 'open'), or None."""
    ns = [int(os.path.basename(p)) for p in glob.glob(os.path.join(d, "agent_state/phases/*")) if os.path.basename(p).isdigit()]
    return (max(ns), "passed" if os.path.exists(os.path.join(d, f"agent_state/phases/{max(ns)}/gate.passed")) else "open") if ns else None


def greeting(ws):
    rows = []
    for m in ws.doc["members"]:
        d = ws.members.get(m.get("name"))
        if d:
            ph, own = phases(d), len(glob.glob(os.path.join(d, ".claude/agents/generated/*.md")))
            rows.append(f"- {m['name']}: {d}" + (f"; newest phase {ph[0]}, gate {ph[1]}" if ph else "") + (f"; {own} own agents in .claude/agents/generated/" if own else "")
                        + ("" if m.get("role") == "project" else "; no phase checks here"))
    return ("WORKSPACE. This session starts in the main folder and drives changes in these projects. Each keeps its own specs, phases, tests and gate:\n"
            + "\n".join(rows) + "\nRules:\n"
            "- An agent works in ONE project. Put the line `REPO: <name>` in its prompt: that project's brief, order check, budget and activity record then apply. "
            "A change across projects is one agent per project.\n"
            "- To use one of a project's own agents, start a general-purpose agent and add the line `ROLE: <agent name>`.\n"
            "- Contracts and other files shared by projects change in the main folder first; the project agents get their path.\n"
            f"- Where everything stands: `python3 {os.path.join(ws.root, '.claude/hooks', SELF)} status`. A change across projects is done when every project it touched passes its own gate."
            + ("\nThe projects' checks only warn at the moment." if ws.mode == "warn" else ""))


def spawn_text(d, member, role):
    """What the agent is told about its project; `role` only when a general agent takes a project's role."""
    facts = [f for f in ("docs/PROJECT_FACTS.md", "docs/DECISIONS.md") if os.path.isfile(os.path.join(d, f))]
    t = (f"PROJECT: {member}, in {d}. Relative paths in your agent file, brief and skills are relative to that folder, or to your worktree of it: `cd` there before "
         "you run commands." + (f" Ground truth: {' and '.join(os.path.join(d, f) for f in facts)}." if facts else ""))
    p = agent_file(d, role) if role else None
    return t + (f"\nYOUR ROLE: {role}. Read {p} first and work as it says." if p else "")


def handle(ws, ev):
    ev, own, key = native(ev)
    name, sid, ti = ev.get("hook_event_name"), ev.get("session_id"), ev.get("tool_input") or {}
    if name == "SessionStart":
        return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": greeting(ws)}}
    spawn, aid = ev.get("tool_name") in SPAWN, ev.get("agent_id")
    notes = ws.notes(sid)
    where, send, home, text, role = {}, dict(ev), None, "", ""
    if spawn:
        old = next((n for n in reversed(notes) if n.get("call") == ev.get("tool_use_id")), None) if name != "PreToolUse" else None
        typ = str(ti.get("subagent_type") or "")
        if old:
            home, role, how = old["home"], old["role"], ""
        else:
            home, how = home_of_spawn(ws, ev, notes)
            role = LINE("ROLE", str(ti.get("prompt") or "")) if typ in GENERAL else ""
            role = role if home and agent_file(ws.members[home], role) else ""
        if name == "PreToolUse":
            ws.note(sid, call=ev.get("tool_use_id"), home=home, how=how, role=role, type=typ or "general-purpose", what=str(ti.get("description") or "")[:80])
            if home:
                text = spawn_text(ws.members[home], home, role)
        if role:
            send["tool_input"] = dict(ti, subagent_type=role)
        if home:
            where[home] = ws.members[home]
    else:
        n = home_of_agent(ws, ev, notes) if aid else {}
        home = n.get("home")
        if name == "SubagentStart" and n:
            ws.note(sid, agent=str(aid), claim=n["call"])
        if home:
            where[home] = ws.members.get(home)
            if n.get("role"):
                send["agent_type"] = n["role"]
        if ev.get("tool_name"):
            t = touched(ws, ev)
            for m, d in t.items():
                where[m] = d
            if not where and not aid:
                w = ws.of_path(real(ev.get("cwd") or ws.root))
                where.update([w] if w else [])
            if not aid and ev["tool_name"] in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                for m in t:
                    if not any(x.get("edited") == m for x in notes):
                        ws.note(sid, edited=m)
        elif name in ("Stop", "StopFailure") and not aid:
            where = {m: ws.members[m] for m in {n.get("home") or n.get("edited") for n in notes} if m in ws.members}
    jobs = []
    for m, d in where.items():
        if not d or m not in ws.members:
            continue
        for h in hooks_of(ws.members[m], ev):
            b = os.path.basename(h[0])
            if b == "agent-budget.py" and (m != home or not aid) or b == "agent-brief.py" and name == "SubagentStart":
                continue                                    # a budget belongs to the agent's own project; the brief is in the prompt already
            use = d if b in TREE_HOOKS else ws.members[m]
            jobs.append((m, use, h, send, ws.root))
    if not jobs and not text:
        return None
    with cf.ThreadPoolExecutor(8) as ex:
        res = list(ex.map(run, jobs))
    many = len(where) > 1
    say = lambda r, s: f"[{r['member']}, {r['dir']}] {s}" if many or spawn else s
    refused, ctx = [r for r in res if r["refused"]], []
    for r in refused:
        if ws.mode != "enforce":
            os.makedirs(ws.state, exist_ok=True)
            with open(os.path.join(ws.state, "would-refuse.jsonl"), "a") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "session": sid, "event": name, "tool": ev.get("tool_name"), "agent": aid,
                                    "project": r["member"], "hook": r["hook"], "why": r["refused"][:600]}) + "\n")
            if spawn or r["hook"] in TREE_HOOKS:
                ctx.append(say(r, f"WARNING ONLY, this check doesn't block yet: {r['refused'][:1500]}"))
    if refused and ws.mode == "enforce":
        why = "\n".join(say(r, r["refused"]) for r in refused)
        if name == "PreToolUse":
            if spawn:
                ws.note(sid, agent="", claim=ev.get("tool_use_id"))     # it never starts, so no agent may be matched to it
            if own is not None:                             # exit 2 is the refusal that all of them know; one takes only the first line
                print(" ".join(why.split()), file=sys.stderr)
                return 2
            return {"hookSpecificOutput": {"hookEventName": name, "permissionDecision": "deny", "permissionDecisionReason": why}}
        print(why, file=sys.stderr)
        return 2
    new = None
    if name == "PreToolUse":
        for r in res:
            if spawn and r["hook"] == "agent-brief.py" and r["context"]:
                text += "\n" + r["context"]                 # the brief goes into the prompt: agents of one type that start together can't swap briefs
                r["context"] = ""
            if r["input"] and not role:
                new = dict(r["input"])
        if text and isinstance(ti.get("prompt"), str):
            new = dict(new or ti)
            new["prompt"] = ti["prompt"].rstrip() + "\n\n" + text
            m = re.search(r"^model: *(\w+)", open(agent_file(ws.members[home], role), encoding="utf-8").read().split("\n---", 1)[0], re.M) if role else None
            if m:
                new["model"] = m.group(1)
        if new and own is not None:                         # their own fields back, and their own choice of model
            new = dict(own, **{key: new["prompt"]}) if new.get("prompt") != ti.get("prompt") else None
    ctx += [say(r, r["context"]) for r in res if r["context"]]
    out = {"hookEventName": name}
    if new:
        out["updatedInput"] = new
    if ctx and name in ("PreToolUse", "PostToolUse", "SubagentStart"):
        out["additionalContext"] = "\n".join(ctx)[:9500]
    return {"hookSpecificOutput": out} if len(out) > 1 else None


def status(ws, as_json):
    rows = []
    for m in ws.doc.get("members") or []:
        d = ws.members.get(m.get("name"))
        if not d:
            rows.append({"name": m.get("name"), "state": "folder not found"}); continue
        ph, x = phases(d), {"name": m["name"], "path": d, "role": m.get("role")}
        x["state"] = f"phase {ph[0]}, gate {ph[1]}" if ph else "no phases"
        po = os.path.join(d, ".claude/hooks/phase-order.py")
        if ph and ph[1] == "open" and os.path.isfile(po):
            r = subprocess.run([sys.executable, po, "status", "--phase", str(ph[0])], cwd=d, capture_output=True, text=True, timeout=60)
            x["order"] = r.stdout.strip()
        rows.append(x)
    since, seen, loose = time.time() - 7 * 86400, {}, 0
    for f in glob.glob(os.path.join(ws.state, "session-*.jsonl")):
        if os.path.getmtime(f) > since:
            for l in open(f):
                n = json.loads(l) if l.endswith("\n") else {}
                if n.get("call"):
                    if n.get("home"): seen[n["home"]] = seen.get(n["home"], 0) + 1
                    else: loose += 1
    ref = {}
    try:
        for l in open(os.path.join(ws.state, "would-refuse.jsonl")):
            k = json.loads(l); k = (k["project"], k["hook"]); ref[k] = ref.get(k, 0) + 1
    except (OSError, ValueError):
        pass
    if as_json:
        print(json.dumps({"mode": ws.mode, "projects": rows, "agents_7_days": seen, "agents_without_project": loose, "would_refuse": [[*k, v] for k, v in ref.items()]}))
        return
    print(f"workspace {ws.root}, mode {ws.mode}")
    for x in rows:
        print(f"- {x['name']}: {x['state']}" + "".join("\n    " + l for l in x.get("order", "").splitlines()))
    print("agents started in the last 7 days: " + (", ".join(f"{k} {v}" for k, v in sorted(seen.items())) or "none") + f"; without a project: {loose}")
    if ref:
        print("would have been refused: " + ", ".join(f"{p} {h} {n}x" for (p, h), n in sorted(ref.items())) + f" (.claude/.workspace/would-refuse.jsonl)")


def main():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # from our own place, never from the environment
    if len(sys.argv) > 1:
        ws = Workspace(root)
        if sys.argv[1] != "status":
            print(__doc__); return 2
        if not ws.doc:
            print("no .claude/workspace.json: run workspace-setup.py", file=sys.stderr); return 2
        status(ws, "--json" in sys.argv)
        return 0
    try:
        ev = json.load(sys.stdin)
        if os.environ.get("SDLC_WORKSPACE") == "0" or os.environ.get("SDLC_WORKSPACE_ROOT") or not isinstance(ev, dict):
            return 0
        ws = Workspace(root)
        if not ws.members or ws.mode == "off":
            return 0
        out = handle(ws, ev)
        if out == 2:
            return 2
        if out:
            print(json.dumps(out))
    except Exception as e:                                  # noqa: BLE001
        print(f"workspace: {type(e).__name__}: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
