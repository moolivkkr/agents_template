#!/usr/bin/env python3
"""agent-brief.py: SubagentStart hook. Gives every phase agent the text it needs from the project index, whatever
command started it, so it doesn't read whole documents to find its part.

It writes agent_state/graph/briefs/phase-N/<agent>.md with `sdlc-graph.py brief` and tells the agent to read it first.
Roles that need no brief are listed in sdlc-graph.py (BRIEF_PARTS, NO_BRIEF). Phase: run.json while a run is active, else
the newest phase without a passed gate. /accept covers every phase, so it gets none.
Off: SDLC_BRIEF=0. Any problem: no brief, one line in agent_state/graph/briefs-errors.log, exit 0 (never blocks an agent)."""
import glob, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def phase_of(root):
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
    open_ = [n for n in ns if not os.path.exists(os.path.join(root, f"agent_state/phases/{n}/gate.passed"))]
    return max(open_) if open_ else None


def main():
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        ev = json.load(sys.stdin)
        role = (ev.get("agent_type") or "").split(":")[-1]
        if os.environ.get("SDLC_BRIEF") == "0" or not re.fullmatch(r"\w+", role) or not os.path.exists(os.path.join(root, "docs/BRD.md")):
            return
        n = phase_of(root)
        if n is None:
            return
        r = subprocess.run([sys.executable, os.path.join(HERE, "sdlc-graph.py"), "brief", "--root", root, "--phase", str(n), "--agents", role],
                           capture_output=True, text=True, timeout=60)
        line = next((l for l in r.stdout.splitlines() if l.startswith("BRIEF ")), "")
        if not line:
            if r.returncode or r.stderr.strip():
                raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
            return                                          # a role that needs none
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext":
              f"{line}\nOpen every file named above in your first turn with the Read tool, one call per file, all in one message. They hold "
              f"the current text of docs/PROJECT_FACTS.md, docs/DECISIONS.md, the requirements, spec sections and work list for your role in "
              f"phase {n}. That covers any instruction to read those documents first, so don't open or `cat` them, and don't run `context` or "
              "`diff-context` again. For a fix or a re-review, read only the parts that the findings name."}}))
    except Exception as e:                                  # noqa: BLE001 — a bug here must never stop an agent
        try:
            with open(os.path.join(root, "agent_state/graph/briefs-errors.log"), "a") as f:
                f.write(f"{type(e).__name__}: {e}\n")
        except OSError:
            pass


main()
