#!/usr/bin/env python3
"""agent-brief.py: PreToolUse (Agent) and SubagentStart hook. Gives every phase agent the text it needs from the project index, whatever
command started it, so it doesn't read whole documents to find its part.

It writes agent_state/graph/briefs/phase-N/<agent>.md with `sdlc-graph.py brief` and tells the agent to read it first.
When the prompt names spec files or requirement IDs, the brief holds those in full and a map (line ranges) of the rest of the
phase. A starting agent isn't told its own prompt's brief by the event, so PreToolUse prepares it and records it, and SubagentStart
lists the ones prepared for that role in the last minutes; the agent takes the one that matches its task.
Roles that need no brief are listed in sdlc-graph.py (BRIEF_PARTS, NO_BRIEF). Phase: run.json while a run is active, else
the one the prompt names, else the newest without a passed gate (a later phase can already have specs). /accept covers every phase, so it gets none.
PreToolUse also removes a `model` other than fable from the start of a framework agent, so it runs on the model in its own file
(model-routing.md; the main session overrode it in a measured build). Off: SDLC_MODEL_LOCK=0.
Briefs off: SDLC_BRIEF=0. Whole index off (`sdlc-graph.py index off`): no brief, and each agent is told to read and search directly. Any problem: no brief, one line in agent_state/graph/briefs-errors.log, exit 0 (never blocks an agent)."""
import glob, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))


def phase_of(root, text=""):
    try:
        run = json.load(open(os.path.join(root, "agent_state/autonomous/run.json")))
    except (OSError, ValueError):
        run = {}
    if run.get("active") and run.get("status") == "running":
        if "accept" in (run.get("next_step"), run.get("step")):
            return None
        n = str(run.get("phase") or 0)
        return max(1, int(n)) if n.isdigit() else None     # /init is phase 0 and starts phase 1's first agents
    ns = {int(m.group(1)) for p in glob.glob(os.path.join(root, "docs/design/phases/*/")) + glob.glob(os.path.join(root, "agent_state/phases/*/"))
          for m in [re.search(r"/(\d+)/$", p)] if m and m.group(1) != "0"}
    for pat in (r"phases/(\d+)/", r"\bphase[\s=:#*`]{1,4}(\d+)\b"):          # paths first: they say where the work is
        named = [int(x) for x in re.findall(pat, text, re.I) if int(x) in ns]
        if named:
            return max(dict.fromkeys(named), key=named.count)
    open_ = [n for n in ns if not os.path.exists(os.path.join(root, f"agent_state/phases/{n}/gate.passed"))]
    return max(open_) if open_ else None


def brief(root, n, role, focus=""):
    """'BRIEF role: files (~N tokens)' or '' for a role that needs none."""
    r = subprocess.run([sys.executable, os.path.join(HERE, "sdlc-graph.py"), "brief", "--root", root, "--phase", str(n), "--agents", role]
                       + (["--focus", focus[:60000]] if focus else []), capture_output=True, text=True, timeout=60)
    line = next((l for l in r.stdout.splitlines() if l.startswith("BRIEF ")), "")
    if not line and (r.returncode or r.stderr.strip()):
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    return line


INDEX_OFF = ("The project index is switched off for this project. Skip every instruction to run `sdlc-graph.py` for a brief, context, "
             "diff-context, find, consumers, impact or flow: read the documents your task names and search the code directly. "
             "`sdlc-graph.py` tc, trace, orphans, split and gate still work. This is a setting, not a fault: don't report it.")


def index_off(root):
    r = subprocess.run([sys.executable, os.path.join(HERE, "sdlc-graph.py"), "index", "--root", root], capture_output=True, text=True, timeout=20)
    return r.stdout.startswith("index: off")


def absolute(root, line):
    """The brief's own files with their full path, for an agent that works in another folder."""
    return re.sub(r"(?<!\S)(agent_state/graph/briefs/)", lambda m: os.path.join(root, m.group(1)), line)


def prepared(root, session, role, now):
    """Briefs made for this role in the current batch: within three minutes of the newest one."""
    out = []
    try:
        for l in open(os.path.join(root, "agent_state/graph/briefs/prepared.jsonl")):
            try:
                x = json.loads(l)
            except ValueError:
                continue
            if x["session"] == session and x["role"] == role and now - x["ts"] < 900:
                out.append(x)
    except OSError:
        return []
    last = max((x["ts"] for x in out), default=0)
    return list({x["line"]: x for x in out if last - x["ts"] < 180}.values())


def own_model(root, ti, role):
    """The start without its `model`, when it differs from the one the framework agent's own file sets; None = leave it."""
    if os.environ.get("SDLC_MODEL_LOCK") == "0" or (ti.get("model") or "fable") == "fable" or not re.fullmatch(r"\w+", role):
        return None
    for d in (os.path.join(root, ".claude/agents"), os.path.expanduser("~/.claude/agents")):
        for sub in ("generated", "", "core"):                # not rule_board: its commands take a model on purpose
            try:
                text = open(os.path.join(d, sub, role + ".md"), encoding="utf-8").read()
            except OSError:
                continue
            m = re.search(r"^model: *(\w+)", text.split("\n---", 1)[0], re.M)
            if "BEGIN operating-contract" not in text or not m or m.group(1) == ti["model"]:
                return None                                 # not ours, or already right
            return {k: v for k, v in ti.items() if k != "model"}
    return None


def short(line):
    """'x.md x-2.md ... x-9.md' in few words, because a hook may add at most 10,000 characters."""
    return re.sub(r"(\S+)\.md (\S+-2\.md)(?: \S+-\d+\.md)*? (\S+-(\d+)\.md)(?= \()", r"\1.md, then \1-2.md to \1-\4.md", line)


def told(line, n):
    return (f"{line}\nOpen every file of your brief in your first turn with the Read tool, one call per file, all in one message. "
            f"Every document after HOLDS is in it word for word, as it is now in phase {n}, with line numbers: don't open or `cat` it as "
            "well, even when your prompt or your agent file names it. Don't run `context` or "
            "`diff-context` again. Anything else: `sdlc-graph.py find \"<words>; <other words>\"` for a topic in the documents, "
            "`consumers \"<name>; <name>\"` for where functions or types are defined and used, before a text search. For a fix or a re-review, read only the parts that the findings name.")


def for_other_project(root, ti):
    """In the main folder of a workspace: the prompt's REPO line names one of the other projects."""
    said = re.search(r"^[ \t>*`-]*REPO:[ \t]*`?([^\n`]+)", str(ti.get("prompt") or ""), re.M)
    return bool(said and os.path.isfile(os.path.join(root, ".claude/workspace.json")) and said.group(1).strip().rstrip("/") not in (".", os.path.basename(os.path.realpath(root))))


def main():
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        ev = json.load(sys.stdin)
        spawn = ev.get("hook_event_name") == "PreToolUse"
        ti = ev.get("tool_input") or {}
        role = ((ti.get("subagent_type") if spawn else ev.get("agent_type")) or "").split(":")[-1]
        routed = bool(os.environ.get("SDLC_WORKSPACE_ROOT"))   # called by workspace.py for an agent that a main folder starts
        if spawn and not routed and for_other_project(root, ti):
            return                                          # workspace.py handles it; two hooks must not rewrite one start
        fixed = own_model(root, ti, role) if spawn else None
        if fixed:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": fixed}}), flush=True)
        if re.fullmatch(r"\w+", role) and index_off(root):
            if routed and spawn:
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": INDEX_OFF}}))
            if not spawn:
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": INDEX_OFF}}))
            return
        if os.environ.get("SDLC_BRIEF") == "0" or not re.fullmatch(r"\w+", role) or not os.path.exists(os.path.join(root, "docs/BRD.md")):
            return
        text = f"{ti.get('description', '')} {ti.get('prompt', '')}"
        ready = [] if spawn else [x["line"] for x in prepared(root, ev.get("session_id"), role, time.time())]
        n = phase_of(root, text)
        if n is None and not ready:
            return
        if spawn:
            line = brief(root, n, role, text)
            tree = re.search(r"agent_state/phases/\d+/(?:tasks|candidates)/\w[\w.-]*\w|agent_state/phases/\d+/(?:tasks|candidates)/\w", text)
            tree = os.path.join(root, tree.group(0)) if tree else ""
            if line and os.path.isfile(os.path.join(tree, ".git")):         # a developer in its own worktree
                line = absolute(root, line) + (f"\n  For the agent whose working directory is {tree}: run every index command as `cd {tree} && python3 "
                        f"{os.path.join(HERE, 'sdlc-graph.py')} ...`, so that it answers from your own code and not from the main checkout.")
            if line:
                with open(os.path.join(root, "agent_state/graph/briefs/prepared.jsonl"), "a") as f:
                    f.write(json.dumps({"ts": time.time(), "session": ev.get("session_id"), "role": role, "line": line}) + "\n")
            if routed and line:                             # one JSON object a line; workspace.py puts the text into the prompt
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": told(short(absolute(root, line)), n)}}))
            return
        lines = ready or [brief(root, n, role)]
        if not lines[0]:
            return                                          # a role that needs none
        if os.path.realpath(ev.get("cwd") or root) != os.path.realpath(root):
            lines = [absolute(root, l) for l in lines]
        n = (re.search(r"briefs/phase-(\d+)/", lines[0]) or [0, n])[1]
        line = short(lines[0]) if len(lines) == 1 else ("Several agents with your role start now, one per component. Take the ONE brief whose "
               "file name matches the spec or requirements in your prompt:\n" + "\n".join(map(short, lines)))
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": told(line, n)}}))
    except Exception as e:                                  # noqa: BLE001 — a bug here must never stop an agent
        try:
            with open(os.path.join(root, "agent_state/graph/briefs-errors.log"), "a") as f:
                f.write(f"{type(e).__name__}: {e}\n")
        except OSError:
            pass


main()
