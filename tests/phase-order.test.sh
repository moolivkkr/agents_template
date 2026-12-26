#!/usr/bin/env bash
# phase-order.test.sh: the order hook refuses what starts too early and nothing else, names what is ready or forgotten, and claim
# verdicts hold only while the code they describe is unchanged.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 - "$ROOT" <<'PY'
import datetime, json, os, subprocess, sys, tempfile, shutil, time
ROOT = sys.argv[1]; H = ROOT + "/.claude/hooks/phase-order.py"; bad = n = 0
def ok(name, cond, got=""):
    global bad, n
    n += 1; bad += not cond; print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  got: {str(got)[:400]}"))
def iso(t): return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
W = tempfile.mkdtemp(); P = W + "/agent_state/phases/1"; T0 = time.time() - 3000
def put(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(s if isinstance(s, str) else json.dumps(s))
def git(*a): return subprocess.run(["git", "-C", W, "-c", "user.name=t", "-c", "user.email=t@t", *a], capture_output=True, text=True).stdout.strip()
REQ = ["backend_developer", "ui_developer", "unit_test_agent", "ui_test_agent", "e2e_orchestrator", "test_runner", "code_reviewer_I",
       "code_quality_verifier", "spec_test_reconciler", "acceptance_test_agent", "performance_agent"]
def ledger(*ev):                                            # (event, role, seconds ago[, id])
    put(W + "/agent_state/ledger/events-2026-01-01.jsonl", "".join(json.dumps(
        {"ts": iso(time.time() - e[2]), "event": e[0], "agent": "main" if e[0] == "spawn_requested" else (e[3] if len(e) > 3 else e[1]), "agent_type": e[1],
         "subagent_type": e[1], "tool_use_id": "t-" + (e[3] if len(e) > 3 else e[1])}) + "\n" for e in ev))
def ran(*roles): return [x for r in roles for x in (("started", r, 900), ("finished", r, 600))]
def hook(role, prompt="PHASE=1. Do it.", event="PreToolUse", env=None, **kw):
    ev = {"hook_event_name": event, "tool_name": "Agent", "tool_use_id": "own", "tool_input": {"subagent_type": role, "prompt": prompt, "description": "d"}, **kw}
    r = subprocess.run([sys.executable, H], input=json.dumps(ev), capture_output=True, text=True, env={**os.environ, "CLAUDE_PROJECT_DIR": W, **(env or {})})
    if r.returncode: return f"EXIT {r.returncode} {r.stderr}"
    return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}
def why(*a, **k): return hook(*a, **k).get("permissionDecisionReason", "")
def cli(*a):
    r = subprocess.run([sys.executable, H, *a, "--root", W], capture_output=True, text=True); return r.returncode, r.stdout + r.stderr
FIRST = ("unit_test_agent", "ui_test_agent", "code_reviewer_I", "acceptance_test_agent")

git("init", "-q"); put(W + "/src/engine/a.ts", "1"); put(W + "/src/ui/b.ts", "1"); put(W + "/package.json", "{}"); put(W + "/docs/BRD.md", "x")
git("add", "-A"); git("commit", "-qm", "a"); SHA = git("rev-parse", "HEAD")
put(P + "/roster.json", {"phase": 1, "generated": iso(T0), "required": REQ})
ledger()
ok("before the first batch nothing is refused", hook("test_runner") == {} and hook("backend_developer") == {})
put(P + "/wave4_sha", SHA)
ok("test_runner before the test writers: refused, and it says for whom", "unit_test_agent hasn't reported" in why("test_runner") and "e2e_orchestrator hasn't" in why("test_runner"))
ok("the first batch itself starts freely", all(hook(r) == {} for r in FIRST))
ok("a plugin-style name is recognised", "hasn't reported" in why("startup:test_runner"))
ledger(*ran(*FIRST))
ok("inputs there: e2e and the quality check may start", hook("e2e_orchestrator") == {} and hook("code_quality_verifier") == {})
ok("a fix round before every first check has reported is refused", "code_quality_verifier hasn't reported" in why("ui_developer"))
ok("with ORDER: and a reason it runs", hook("ui_developer", "PHASE=1.\nORDER: the app doesn't start\nFix it.") == {})
ledger(*ran(*FIRST, "e2e_orchestrator", "code_quality_verifier"), ("spawn_requested", "test_runner", 2))
ok("same message as the agent it reads from: refused", "test_runner is still running" in why("spec_test_reconciler"))
ledger(*ran(*FIRST, "e2e_orchestrator", "code_quality_verifier"), ("spawn_requested", "test_runner", 200))
ok("a refused start doesn't count as running for long", "hasn't reported" in why("spec_test_reconciler"))
ledger(*ran(*FIRST, "e2e_orchestrator", "code_quality_verifier", "test_runner", "spec_test_reconciler"), ("started", "performance_agent", 30))
ok("the fix round starts when all first checks have reported", hook("ui_developer") == {})
ledger(*ran(*FIRST, "e2e_orchestrator", "code_quality_verifier", "test_runner", "spec_test_reconciler"), ("started", "ui_test_agent", 30, "again"))
ok("in a fix round a code fix may run beside a test fix", hook("ui_developer") == {})
ledger(("started", "test_runner", 9000), *ran(*FIRST, "e2e_orchestrator", "code_quality_verifier"))
ok("an agent that never ended isn't running for ever", "hasn't reported" in why("spec_test_reconciler"))
ledger(*ran("unit_test_agent"))
put(P + "/execution.jsonl", "".join(json.dumps({"agent": a, "status": "completed", "ts": iso(time.time() - 60)}) + "\n" for a in FIRST) + "not json\n")
ok("without ledger entries execution.jsonl counts", hook("e2e_orchestrator") == {})
put(P + "/execution.jsonl", json.dumps({"agent": "ui_test_agent", "status": "completed", "ts": iso(T0 - 999)}) + "\n")
ok("a run from before this roster doesn't count", "ui_test_agent hasn't" in why("e2e_orchestrator"))
os.remove(P + "/execution.jsonl"); ledger()
ok("an agent outside the roster, a helper and a subagent's own spawn are left alone",
   hook("security_reviewer") == {} and hook("debate_moderator") == {} and hook("test_runner", agent_id="a1") == {})
ok("a prompt about another phase is left alone", hook("test_runner", "Phase 7: run") == {})
ok("SDLC_ORDER=0 switches it off", hook("test_runner", env={"SDLC_ORDER": "0"}) == {})
r = subprocess.run([sys.executable, H], input="{broken", capture_output=True, text=True, env={**os.environ, "CLAUDE_PROJECT_DIR": W})
ok("broken input never blocks", r.returncode == 0 and not r.stdout)

# what is ready, what was forgotten
ledger(*ran("unit_test_agent", "ui_test_agent", "acceptance_test_agent", "backend_developer", "ui_developer"))
rc, o = cli("status", "--phase", "1")
ok("status names a forgotten reviewer as ready", "READY, start these now in one message: e2e_orchestrator, code_reviewer_I, code_quality_verifier" in o, o)
ok("status names what waits and for whom", "spec_test_reconciler (test_runner hasn't reported)" in o, o)
m = hook("ui_test_agent", event="PostToolUse").get("additionalContext", "")
ok("after the last agent returns, the session is told what is still missing", "code_reviewer_I" in m, m)
ledger(*ran("unit_test_agent"), ("started", "ui_test_agent", 20))
ok("while another agent runs it stays quiet", hook("unit_test_agent", event="PostToolUse") == {})

# claims
C = {"claims": [{"id": "C1", "claim": "0.1 + 0.2 shows 0.3", "source": "docs/BRD.md:1", "files": ["src/engine/**"]},
                {"id": "C2", "claim": "input is never run as code", "source": "docs/BRD.md:2", "files": ["src/ui/"], "security": True}]}
def verdict(i, v="STANDS", sha=SHA, claim=None): put(f"{P}/reports/claims/{i}.json", {"id": i, "claim": claim or next(c["claim"] for c in C["claims"] if c["id"] == i), "verdict": v, "code_sha": sha})
def claims(): return cli("claims", "--phase", "1", "--check")
ok("no claims.json: nothing to check", claims()[0] == 0)
put(P + "/claims.json", C); rc, o = claims()
ok("a claim nobody checked blocks", rc == 1 and o.count("BLOCKING") == 2 and "never checked" in o, o)
verdict("C1"); verdict("C2"); rc, o = claims()
ok("two standing claims on this code pass", rc == 0 and o.count("CURRENT") == 2, o)
put(W + "/src/engine/a.test.ts", "t"); put(W + "/tests/x.ts", "t"); put(W + "/docs/BRD.md", "y")
ok("changed tests and documents don't reopen a claim", claims()[0] == 0, claims())
put(W + "/src/engine/a.ts", "2"); rc, o = claims()
ok("a changed file it depends on reopens it, uncommitted too", rc == 1 and "C1: CHECK: changed since the check: src/engine/a.ts" in o, o)
ok("a security claim is reopened by any product file", "C2: CHECK" in o, o)
put(W + "/src/engine/a.ts", "1"); put(W + "/src/ui/b.ts", "2"); rc, o = claims()
ok("a change elsewhere leaves an ordinary claim standing", "C1: CURRENT" in o and "C2: CHECK" in o, o)
put(W + "/src/ui/b.ts", "1"); put(W + "/src/ui/new.ts", "n"); ok("a new file counts as a change", "C2: CHECK" in claims()[1]); os.remove(W + "/src/ui/new.ts")
put(W + "/package.json", '{"a":1}'); ok("build configuration reopens every claim", claims()[1].count("CHECK") == 2); put(W + "/package.json", "{}")
verdict("C1", "REFUTED"); ok("a refuted claim blocks", "C1: CHECK: refuted" in claims()[1] and claims()[0] == 1)
verdict("C1", claim="0.1 + 0.2 shows about 0.3"); ok("a verdict on another wording doesn't count", "text changed" in claims()[1])
verdict("C1", sha="deadbeef"); ok("an unknown commit doesn't count", "doesn't know" in claims()[1])
verdict("C1", sha="--output=x"); ok("a commit that isn't one never reaches git", "doesn't know" in claims()[1])
verdict("C1"); C2 = json.loads(json.dumps(C)); del C2["claims"][0]["files"]; put(P + "/claims.json", C2); put(W + "/src/ui/b.ts", "3")
ok("a claim without files is reopened by any product file", claims()[1].count("CHECK") == 2); put(W + "/src/ui/b.ts", "1")
put(P + "/claims.json", '{"claims": []}'); ok("an empty or broken claims.json blocks", claims()[0] == 1)
put(P + "/claims.json", C); verdict("C2", "REFUTED")
ok("status asks for the open claims", "CLAIMS TO CHECK" in cli("status", "--phase", "1")[1])
put(P + "/gate.passed", ""); ledger(); ok("after the gate nothing is refused", hook("test_runner") == {})
s = json.load(open(ROOT + "/.claude/settings.json"))["hooks"]
ok("the hook is registered before and after every agent start", all(any("phase-order.py" in h["command"] for m in s[e] for h in m["hooks"]) for e in ("PreToolUse", "PostToolUse")))
shutil.rmtree(W); print(f"phase-order: {n - bad}/{n} passed"); sys.exit(bool(bad))
PY
