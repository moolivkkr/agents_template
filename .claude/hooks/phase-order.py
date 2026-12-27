#!/usr/bin/env python3
"""phase-order.py: which agent of a phase may start now, which was forgotten, and which gate claims still need a check.

  phase-order.py status [--phase N]            READY / RUNNING / WAITS / DONE for the roster, plus the open claims
  phase-order.py claims --phase N [--check]    gate claims: CURRENT, or CHECK with the reason (--check: exit 1 while any is open)

As a hook (event JSON on stdin):
  PreToolUse  Agent   refuses an agent whose inputs don't exist yet, and a fix round while a first review is missing. Before this, a
                      build found out at the gate, or an agent polled 12 minutes for a file. `ORDER: <reason>` in the prompt lets it start.
  PostToolUse Agent   when the last running agent has returned, tells the main session what is ready and what is missing.

State: roster.json, wave4_sha (written just before the first test and review batch; no order is checked before it exists),
execution.jsonl, and the ledger, which hooks write. Off: SDLC_ORDER=0. Any problem in hook mode: exit 0, nothing refused.

Claims: agent_state/phases/N/claims.json {"claims": [{"id": "C1", "claim": "<the requirement, word for word>", "source": "docs/BRD.md:101",
"files": ["src/engine/"], "security": false}]}. claim_verifier writes reports/claims/C1.json {"id", "claim", "verdict": "STANDS|REFUTED",
"code_sha"}. A verdict holds until the claim's text or a file it depends on changes; without "files", or with "security": true, any product
file counts."""
import argparse, datetime, glob, json, os, re, subprocess, sys, time

WRITERS = ("unit_test_agent", "integration_test_agent", "ui_test_agent", "mobile_test_agent")
RUNS = ("e2e_orchestrator", "mobile_e2e_orchestrator")
BUILDERS = ("backend_developer", "api_developer", "ui_developer", "mobile_developer", "database_agent", "migration_agent")
READERS = ("code_reviewer_I", "code_reviewer_II", "security_reviewer", "dependency_scanner", "tenant_isolation_verifier", "accessibility_auditor",
           "ui_standards_auditor", "migration_safety_reviewer", "breaking_change_reviewer", "spec_impl_reconciler", "acceptance_test_agent",
           "reliability_agent")
# role -> the roster agents whose output it reads. Names the roster doesn't list don't count.
NEEDS = {
    **{r: () for r in WRITERS + READERS},
    "e2e_orchestrator": ("ui_test_agent",),
    "mobile_e2e_orchestrator": ("mobile_test_agent",),
    "mobile_platform_auditor": ("mobile_e2e_orchestrator",),
    "code_quality_verifier": WRITERS + ("acceptance_test_agent",),
    "test_runner": WRITERS + RUNS,
    "spec_test_reconciler": ("test_runner", "acceptance_test_agent"),
    "performance_agent": ("test_runner", "spec_test_reconciler"),
    "system_test_agent": ("test_runner", "spec_test_reconciler", "performance_agent"),
}
VERIFIER = "claim_verifier"
STALE = 5400                                                # an agent with no end after 90 minutes is gone, not running


def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def lines(p):
    try:
        with open(p, encoding="utf-8") as f:
            for l in f:
                try:
                    x = json.loads(l)
                except ValueError:
                    continue
                if isinstance(x, dict):
                    yield x
    except OSError:
        return


def secs(ts):
    try:
        return datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def agent_state(events, done, now):
    """(returned at least once, running now) as sets of roles. A spawn that hasn't started yet counts as running for a minute: agents of one
    message start one after the other, and a refused one never starts."""
    live, asked, back = {}, {}, set(done)
    for e in events:
        k, t = e.get("event"), secs(e.get("ts"))
        if k == "spawn_requested":
            asked[e.get("tool_use_id")] = (e.get("subagent_type"), t)
        elif k == "started":
            live[e.get("agent")] = (e.get("agent_type"), t)
            asked.pop(e.get("tool_use_id"), None)
        elif k == "finished":
            live.pop(e.get("agent"), None)
            asked.pop(e.get("tool_use_id"), None)
            back.add(e.get("agent_type"))
    run = {r for r, t in live.values() if now - t < STALE} | {r for r, t in asked.values() if now - t < 60}
    name = lambda s: {str(r).split(":")[-1] for r in s if r}
    return name(back), name(run)


def blockers(role, required, back, running):
    """Why `role` can't start yet: [] = it can."""
    req = set(required)
    if role in BUILDERS:                                    # after the first batch has begun, a builder means a fix round
        first = [r for r in required if r in NEEDS and r not in ("performance_agent", "system_test_agent")]
        return [f"{r} is still running" for r in first if r in running and r not in back] + [f"{r} hasn't reported" for r in first if r not in back and r not in running]
    out = []
    for r in NEEDS.get(role, ()):
        if r in req and r in running:
            out.append(f"{r} is still running")
        elif r in req and r not in back:
            out.append(f"{r} hasn't reported")
    return out


def open_phase(root, text=""):
    """The phase whose first test and review batch has begun and whose gate hasn't passed; the one the prompt names, else the newest."""
    ns = [int(os.path.basename(os.path.dirname(p))) for p in glob.glob(os.path.join(root, "agent_state/phases/*/wave4_sha"))
          if os.path.basename(os.path.dirname(p)).isdigit()]
    ns = [n for n in ns if os.path.exists(os.path.join(root, f"agent_state/phases/{n}/roster.json"))
          and not os.path.exists(os.path.join(root, f"agent_state/phases/{n}/gate.passed"))]
    named = [int(x) for x in re.findall(r"\bphase[\s=:#*`-]{1,4}(\d+)\b", text, re.I)]
    if named and not set(named) & set(ns):
        return None                                         # about another phase
    return max([n for n in ns if n in named] or ns, default=None)


def phase_state(root, n, skip=None):
    d = os.path.join(root, f"agent_state/phases/{n}")
    roster = load(os.path.join(d, "roster.json"), {}) or {}
    since = secs(roster.get("generated")) or 0
    ev = [e for p in sorted(glob.glob(os.path.join(root, "agent_state/ledger/events-*.jsonl"))) for e in lines(p)
          if secs(e.get("ts")) >= since and e.get("tool_use_id") != (skip or 0) and e.get("event") in ("spawn_requested", "started", "finished")]
    done = {x.get("agent") for x in lines(os.path.join(d, "execution.jsonl")) if x.get("status") == "completed" and secs(x.get("ts")) >= since}
    back, run = agent_state(ev, done, time.time())
    return [r for r in roster.get("required") or [] if isinstance(r, str)], back, run


# ─── claims ─────────────────────────────────────────────────────────────────────────────────────────
NOT_PRODUCT = re.compile(r"^(agent_state|docs|requirements|\.claude|\.github|tests?|e2e)/|(^|/)__tests__/|\.(test|spec)\.\w+$|_test\.go$|(^|/)test_[^/]*\.py$|\.md$")


def changed_since(root, sha):
    """Product files that differ from `sha` in the working tree, or None when git doesn't know it."""
    if not re.fullmatch(r"[0-9a-f]{7,40}", str(sha or "")):
        return None
    out = []
    for cmd in (["diff", "--name-only", "--no-renames", sha, "--"], ["ls-files", "--others", "--exclude-standard"]):
        r = subprocess.run(["git", "-C", root, "-c", "core.quotepath=off"] + cmd, capture_output=True, text=True)
        if r.returncode:
            return None
        out += r.stdout.splitlines()
    return [f for f in out if not NOT_PRODUCT.search(f)]


def claim_rows(root, n):
    """[(id, 'CURRENT'|'CHECK', reason)]; None when the phase has no claims.json."""
    d = os.path.join(root, f"agent_state/phases/{n}")
    if not os.path.exists(os.path.join(d, "claims.json")):
        return None
    doc = load(os.path.join(d, "claims.json"))
    cs = doc.get("claims") if isinstance(doc, dict) else None
    if not isinstance(cs, list) or not cs or not all(isinstance(c, dict) and c.get("id") and c.get("claim") for c in cs):
        return [("claims.json", "CHECK", "it must hold {\"claims\": [{\"id\", \"claim\", \"source\", \"files\"}]}")]
    norm, diffs, out = (lambda s: " ".join(str(s).split())), {}, []
    for c in cs:
        r = load(os.path.join(d, "reports/claims", f"{c['id']}.json"))
        if not isinstance(r, dict):
            out.append((c["id"], "CHECK", "never checked")); continue
        if r.get("verdict") != "STANDS":
            out.append((c["id"], "CHECK", "refuted: fix it or have it decided, then check it again" if r.get("verdict") == "REFUTED" else "no verdict")); continue
        if norm(r.get("claim")) != norm(c["claim"]):
            out.append((c["id"], "CHECK", "the claim's text changed since the check")); continue
        sha = r.get("code_sha")
        if sha not in diffs:
            diffs[sha] = changed_since(root, sha)
        if diffs[sha] is None:
            out.append((c["id"], "CHECK", f"git doesn't know the checked commit {sha!r}")); continue
        pre = [str(f).split("*")[0].lstrip("./") for f in c.get("files") or []]
        # a file in the project's top folder is build configuration: it can change anything
        hit = [f for f in diffs[sha] if c.get("security") or not all(pre) or not pre or "/" not in f or any(f.startswith(p) for p in pre)]
        out.append((c["id"], "CHECK", f"changed since the check: {', '.join(hit[:4])}{' …' if len(hit) > 4 else ''}") if hit
                   else (c["id"], "CURRENT", f"stands, checked at {str(sha)[:7]}"))
    return out


def report(root, n):
    required, back, run = phase_state(root, n)
    started = os.path.exists(os.path.join(root, f"agent_state/phases/{n}/wave4_sha"))
    ready, waits = [], []
    for r in required:
        if r in NEEDS and r not in back and r not in run:
            b = blockers(r, required, back, run)
            (waits if b else ready).append(f"{r} ({'; '.join(b)})" if b else r)
    rows = claim_rows(root, n)
    todo = [f"{i} ({why})" for i, s, why in rows or [] if s == "CHECK"]
    L = [f"phase {n}: {sum(r in back for r in required)} of {len(required)} roster agents have reported"]
    if not started:
        L.append("the first test and review batch hasn't begun (no wave4_sha)")
    L += [f"{k}: {', '.join(v)}" for k, v in (("RUNNING", sorted(run)), ("READY, start these now in one message", ready if started else []), ("WAITS", waits),
                                             ("BUILDERS WITHOUT A REPORT", [r for r in required if r not in NEEDS and r not in back and r not in run])) if v]
    if rows is None:
        L.append("CLAIMS: no claims.json yet (gate-verification.md, Layer 3)")
    elif todo:
        L.append(f"CLAIMS TO CHECK, one {VERIFIER} each, in the same message: " + "; ".join(todo))
    if started and not (run or ready or waits):
        L.append("every first test and review has reported: the fix round, 5v or the gate can start")
    return "\n".join(L), bool(ready or waits or todo)


def hook(root):
    ev = json.load(sys.stdin)
    ti = ev.get("tool_input") or {}
    if ev.get("tool_name") not in ("Agent", "Task") or ev.get("agent_id"):      # only the main session starts phase agents
        return
    role, text = str(ti.get("subagent_type") or "").split(":")[-1], f"{ti.get('description', '')} {ti.get('prompt', '')}"
    if role not in NEEDS and role not in BUILDERS and role != VERIFIER:
        return
    if not os.environ.get("SDLC_WORKSPACE_ROOT") and os.path.isfile(os.path.join(root, ".claude/workspace.json")):
        said = re.search(r"^[ \t>*`-]*REPO:[ \t]*`?([^\n`]+)", str(ti.get("prompt") or ""), re.M)
        if said and said.group(1).strip().rstrip("/") not in (".", os.path.basename(os.path.realpath(root))):
            return                                          # for another project of the workspace: workspace.py asks that project's check
    n = open_phase(root, text)
    if n is None:
        return
    if ev.get("hook_event_name") == "PreToolUse":
        if re.search(r"^\s*ORDER:\s*\S", str(ti.get("prompt") or ""), re.M):
            return
        required, back, run = phase_state(root, n, ev.get("tool_use_id"))
        why = blockers(role, required, back, run) if role in required else []
        if why:
            what = "A fix round starts after every first test and review has reported, so that one round covers all findings" if role in BUILDERS else \
                   f"{role} reads what these agents produce"
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason":
                  f"Not started: {what}. Phase {n}: {'; '.join(why)}. Start or wait for them first (`python3 .claude/hooks/phase-order.py status "
                  f"--phase {n}`). If this must run now, for example because the app doesn't start, add a line `ORDER: <reason>` to the prompt."}}))
        return
    msg, todo = report(root, n)
    if "\nRUNNING" not in msg and todo:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "PHASE ORDER. " + msg}}))


def main():
    if len(sys.argv) == 1:
        root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        try:
            if os.environ.get("SDLC_ORDER") != "0":
                hook(root)
        except Exception as e:                              # noqa: BLE001 — a bug here must never stop an agent
            print(f"phase-order: {type(e).__name__}: {e}", file=sys.stderr)
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("status", "claims"))
    ap.add_argument("--phase", type=int); ap.add_argument("--root", default="."); ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    n = a.phase if a.phase is not None else open_phase(a.root)
    if n is None or not os.path.isdir(os.path.join(a.root, f"agent_state/phases/{n}")):
        print("phase-order: no open phase; pass --phase N", file=sys.stderr)
        return 2
    if a.cmd == "status":
        print(report(a.root, n)[0])
        return 0
    rows = claim_rows(a.root, n)
    if rows is None:
        print(f"no claims.json for phase {n}")
        return 0
    doc = load(os.path.join(a.root, f"agent_state/phases/{n}/claims.json"))
    sec = {c.get("id") for c in (doc.get("claims") if isinstance(doc, dict) else None) or [] if isinstance(c, dict) and c.get("security")}
    for i, s, why in rows:
        print(f"{'BLOCKING: ' + ('security ' if i in sec else '') + 'claim ' if a.check and s == 'CHECK' else ''}{i}: {s}: {why}")
    return int(a.check and any(s == "CHECK" for _, s, _ in rows))


if __name__ == "__main__":
    sys.exit(main())
