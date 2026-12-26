#!/usr/bin/env bash
# workflow-fixes.test.sh — the 2026-12 review fixes stay fixed: plan-tasks.py batches, the manifest hook checks
# writes and ignores reads, third-party actions are pinned to SHAs, no command stashes the user's work, wave 3.5
# survives a resume, and requirement IDs with a middle segment are matched.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
ROOT="$PWD"; PASS=0; FAIL=0
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
check() { if [ "$1" -eq 0 ]; then PASS=$((PASS+1)); echo "  ✓ $2"; else FAIL=$((FAIL+1)); echo "  ✗ FAIL: $2"; fi; }

echo "▶ plan-tasks.py"
pt() { printf '## Task graph\n\n| Task | Agent | Files | Depends on |\n|---|---|---|---|\n%s\n' "$1" > "$T/p.md"; python3 .claude/hooks/plan-tasks.py --file "$T/p.md" > "$T/out" 2>&1; }
pt '| T1 | a | db/ | - |
| T2 | b | internal/orders/ | T1 |
| T3 | c | internal/users/ | T1 |'
RC=$?; [ $RC -eq 0 ] && grep -q '^batch 2 (parallel): T2 b, T3 c' "$T/out"; check $? "independent tasks share a batch"
pt '| T1 | a | web/src/** | - |
| T2 | b | web/src/orders/list.tsx | - |'
[ $? -eq 0 ] && [ "$(grep -c '^batch' "$T/out")" = 2 ]; check $? "tasks owning overlapping files never run together"
pt '| T1 | a | web/src | - |
| T2 | b | web/src2 | - |'
grep -q 'batch 1 (parallel)' "$T/out"; check $? "a shared name prefix is not an overlap"
pt '| T1 | a | x/ | T2 |
| T2 | b | y/ | T1 |'; [ $? -eq 1 ]; check $? "a cycle is refused"
pt '| T1 | a | x/ | T9 |'; [ $? -eq 1 ]; check $? "an unknown dependency is refused"
pt '| T1 | a | - | - |'; [ $? -eq 1 ]; check $? "a task without files is refused"
echo '# plan' > "$T/p.md"; python3 .claude/hooks/plan-tasks.py --file "$T/p.md" >/dev/null 2>&1; [ $? -eq 2 ]; check $? "no table exits 2"
python3 .claude/hooks/plan-tasks.py --file .claude/agents/core/project_planner.md >/dev/null 2>&1; check $? "the planner's own example is valid"

echo "▶ manifest-write-check.sh"
D="$T/proj"; mkdir -p "$D/.claude/hooks" "$D/agent_state/phases/1"; git init -q "$D"
cp .claude/hooks/manifest-write-check.sh "$D/.claude/hooks/"
printf '#!/bin/bash\necho "$1" >> "%s/ran"; exit "$(cat "%s/rc" 2>/dev/null || echo 0)"\n' "$T" "$T" > "$D/.claude/hooks/verify-gate.sh"; chmod +x "$D/.claude/hooks/"*
M="$D/agent_state/phases/1/manifest.json"
hook() { rm -f "$T/ran"; jq -nc --arg c "$1" --arg d "$D" '{cwd:$d,tool_name:"Bash",tool_input:{command:$c}}' | CLAUDE_PROJECT_DIR="$D" "$D/.claude/hooks/manifest-write-check.sh" >/dev/null 2>&1; }
echo '{"gate":{"passed":true}}' > "$M"
hook 'mv x "agent_state/phases/${PHASE}/manifest.json"'; [ -f "$T/ran" ]; check $? 'a write through ${PHASE} is verified'
hook 'cat agent_state/phases/1/manifest.json'; [ ! -f "$T/ran" ]; check $? "a read of a verified manifest doesn't run the gate"
echo '{"gate":{"passed":true},"x":1}' > "$M"; echo 2 > "$T/rc"
hook 'jq . > agent_state/phases/1/manifest.json'; RC=$?; [ $RC -eq 2 ]; check $? "a failing gate still blocks (exit 2)"
hook 'cat agent_state/phases/1/manifest.json'; [ -f "$T/ran" ]; check $? "a failed check is repeated, not remembered"
echo '{"gate":{"passed":false}}' > "$M"; hook 'jq . > agent_state/phases/1/manifest.json'; [ ! -f "$T/ran" ]; check $? "a manifest that claims nothing is ignored"

echo "▶ shipped text"
BAD="$(grep -rnE 'uses: +[^ ./]+/[^ ]+@' .claude/skills .claude/templates .claude/agents .claude/commands .claude/commands-rule-board .github | grep -vE '@[0-9a-f]{40}( |$)')"
[ -z "$BAD" ]; check $? "every third-party action is pinned to a full SHA ${BAD:+— $BAD}"
! grep -nE '^ *git stash' .claude/commands/workstream.md; check $? "/workstream never stashes for the user"
grep -q '3\.5' .claude/commands/resume.md; check $? "/resume knows wave 3.5"
! grep -q 'WAVE_NUM + 1' .claude/commands/develop-orchestrator.md; check $? "no checkpoint computes the next wave by adding 1"
RX="$(grep -oE '\(FR\|NFR\|OBJ\)[^" ]*\+' .claude/agents/core/pipeline_completeness_agent.md | head -1 | tr -d "'")"
[ "$(printf 'NFR-PERF-001 FR-012 NFR-SEC-AUTH-2\n' | grep -oE "$RX" | wc -l | tr -d ' ')" = 3 ]; check $? "requirement IDs with a middle segment are matched ($RX)"
! grep -rqn 'append a reversing entry' .claude/agents; check $? "no agent is told to edit the protected decision ledger"
grep -q 'plan-tasks.py; do' .claude/commands/develop-orchestrator.md; check $? "Wave 0c installs plan-tasks.py"

echo "workflow-fixes.test.sh: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
