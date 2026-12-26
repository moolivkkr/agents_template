#!/usr/bin/env bash
# direct-track.test.sh: the Direct track (/direct) passes the gate for small safe phases, and risky work can't use it.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; H="$ROOT/.claude/hooks"
PASS=0; FAIL=0; T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
ok()  { echo "  ✓ $1"; PASS=$((PASS+1)); }
bad() { echo "  ✗ FAIL: $1"; FAIL=$((FAIL+1)); [ -z "${OUT:-}" ] || printf '%s\n' "$OUT" | tail -12 | sed 's/^/      /'; }
is()  { [ "$2" = "$3" ] && { [ -z "${4:-}" ] || printf '%s' "$OUT" | grep -qF -- "$4"; } && ok "$1" || bad "$1 (exit $3, want $2${4:+, text: $4})"; }
SAFE='{"sign_in":false,"secrets":false,"customer_data":false,"payments":false,"database":false,"infrastructure":false,"public_contract":false,"unclear_scope":false}'
# stand-ins for the scanners: clean unless the test sets SCAN_FAIL
mkdir -p "$T/bin"; for t in gitleaks semgrep npm; do printf '#!/bin/bash\n[ "${SCAN_FAIL:-}" = %s ] && { echo "%s found something"; exit 1; }; exit 0\n' "$t" "$t" > "$T/bin/$t"; chmod +x "$T/bin/$t"; done
export PATH="$T/bin:$PATH"
dt() { OUT="$(cd "$D" && CLAUDE_PROJECT_DIR="$D" python3 "$H/direct-track.py" "$@" 2>&1)"; RC=$?; }
gate() { OUT="$(CLAUDE_PROJECT_DIR="$D" bash "$H/verify-gate.sh" 1 2>&1)"; RC=$?; }
ci() { git -C "$D" add -A; git -C "$D" -c user.name=t -c user.email=t@t commit -qm "$1"; }
sha() { git -C "$D" log -1 --format=%H -- . ':(exclude)agent_state' ':(exclude)docs' ':(exclude).claude' ':(exclude)deploy/k8s/overlays'; }
review() { # review [findings-json] [covered-json]
  local b; b="$(printf '%s' "${1:-[]}" | jq '[.[]|select(.severity=="BLOCKING" and .resolved!=true)]|length')"
  jq -n --arg s "$(sha)" --argjson f "${1:-[]}" --argjson c "${2:-[\"correctness\",\"security\",\"structure\",\"tests\",\"dependencies\"]}" \
    '{reviewed_sha:$s,covered:$c,findings:$f}' > "$D/agent_state/phases/1/reports/phase_review.json"
  printf '# Review\nBLOCKING:%s WARNING:0 INFO:0\n' "$b" > "$D/agent_state/phases/1/reports/phase_review.md"
}
log() { echo "{\"agent\":\"$1\",\"phase\":1,\"status\":\"completed\",\"report\":${2:-null},\"ts\":\"t\"}" >> "$D/agent_state/phases/1/execution.jsonl"; }
proj() { # a finished small phase, up to the review; $1 = name
  D="$T/$1"; mkdir -p "$D/src" "$D/docs" "$D/agent_state/config" "$D/agent_state/phases/1/reports"; git -C "$D" init -q
  printf 'agent_state/phases/*/junit/\n' > "$D/.gitignore"
  printf '| ID | Phase | Check | Requirement | Source |\n|---|---|---|---|---|\n| FR-101 | 1 | test | adds | b |\n| FR-102 | 1 | manual | looks right | b |\n| FR-201 | 2 | test | later | b |\n' > "$D/docs/BRD.md"
  jq -n '{commands:{build:"true",lint:"true","test:unit":"cp unit.xml agent_state/phases/$PHASE/junit/unit.xml"},test:"true"}' > "$D/agent_state/config/verify-commands.json"
  echo '<testsuite><testcase name="FR-101 adds two numbers"/></testsuite>' > "$D/unit.xml"; ci start
  dt start --phase 1 --answers "$SAFE" --why small; echo 'export const add = (a, b) => a + b' > "$D/src/add.js"; ci build
  log phase_builder
}

echo "── choosing the track"
proj ok; is "all answers false → direct" 0 "$RC" "TRACK: direct"
[ "$(jq -c .required "$D/agent_state/phases/1/roster.json")" = '["phase_builder","phase_reviewer","direct_verify"]' ] && ok "roster written" || bad "roster"
D="$T/risky"; mkdir -p "$D"; git -C "$D" init -q; touch "$D/x"; ci a
dt start --phase 1 --why x --answers "${SAFE/\"sign_in\":false/\"sign_in\":true}"; is "sign-in → full track" 2 "$RC" "TRACK: full"
[ ! -f "$D/agent_state/phases/1/roster.json" ] && ok "full track leaves the roster to /develop" || bad "roster written for full"
dt start --phase 1 --why x --answers '{"sign_in":false}'; is "unanswered questions are refused" 3 "$RC"
D="$T/ok"; b="$(cat "$D/agent_state/phases/1/base_sha")"; dt start --phase 1 --answers "$SAFE" --why again
[ "$b" = "$(cat "$D/agent_state/phases/1/base_sha")" ] && ok "starting again keeps the original base commit" || bad "base_sha moved"

echo "── independent test run"
dt verify --phase 1; is "verify passes; later phases' and manual requirements don't block" 0 "$RC" "1 to check by hand"
jq -e '.verdict=="PASS" and .total==1 and (.code_sha|length)==40 and .requirements.manual_open==["FR-102"]' "$D/agent_state/phases/1/reports/direct_verify.json" >/dev/null && ok "sidecar bound to the code commit" || bad "sidecar"
proj untested; echo '<testsuite><testcase name="adds"/><testcase name="FR-1010 other"/></testsuite>' > "$D/unit.xml"; ci t; dt verify --phase 1; is "a requirement with no test named after it fails" 2 "$RC" "FR-101 has no passing test"
proj failing; echo '<testsuite><testcase name="FR-101 adds"/><testcase name="x"><failure/></testcase></testsuite>' > "$D/unit.xml"; ci t; dt verify --phase 1; is "a failing test fails even when the command exits 0" 2 "$RC"
proj broken; jq '.commands.lint="echo lint broke; exit 4"' "$D/agent_state/config/verify-commands.json" > "$D/c" && mv "$D/c" "$D/agent_state/config/verify-commands.json"; dt verify --phase 1; is "a failing command fails, with its output" 2 "$RC" "lint broke"
proj notests; jq 'del(.commands["test:unit"])' "$D/agent_state/config/verify-commands.json" > "$D/c" && mv "$D/c" "$D/agent_state/config/verify-commands.json"; dt verify --phase 1; is "no test command fails" 2 "$RC" "no test command ran"

echo "── security scans"
proj scans; echo '{}' > "$D/package-lock.json"; ci lock
for t in gitleaks semgrep npm; do export SCAN_FAIL=$t; dt verify --phase 1; is "$t finding → fail" 2 "$RC" "$t found something"; done; unset SCAN_FAIL
dt verify --phase 1; is "clean scans → pass" 0 "$RC"
jq -e '.scans|length==3 and all(.=="PASS")' "$D/agent_state/phases/1/reports/direct_verify.json" >/dev/null && ok "each scan is recorded" || bad "scans not recorded"
printf '#!/bin/bash\nexit 127\n' > "$T/bin/semgrep"; dt verify --phase 1; is "a scanner that can't run → fail, not a clean scan" 2 "$RC" "FAIL scan:code"; printf '#!/bin/bash\nexit 0\n' > "$T/bin/semgrep"
echo "── gate"
finish() { dt verify --phase 1; review "$@"; log phase_reviewer '"agent_state/phases/1/reports/phase_review.md"'; }
D="$T/ok"; finish; gate; is "small safe phase passes with one reviewer" 0 "$RC"
proj nodirect; finish; rm "$D/agent_state/phases/1/track.json"; gate; is "same evidence without the track → full review floor" 2 "$RC" "omits required agent 'code_reviewer_I'"
proj noreview; dt verify --phase 1; gate; is "no review → block" 2 "$RC" "the phase has no review"
proj stale; finish; echo 'export const sub = (a, b) => a - b' > "$D/src/sub.js"; ci later; dt verify --phase 1; gate; is "code changed after the review → block" 2 "$RC" "review the later changes"
proj partial; finish '[]' '["correctness"]'; gate; is "review that skipped security → block" 2 "$RC" "does not cover: security"
proj blocking; finish '[{"id":"PR-1","severity":"BLOCKING","area":"correctness","resolved":false}]'; gate; is "open BLOCKING finding → block" 2 "$RC"
echo '{"blockers":["x"],"user_rationale":"ok"}' > "$D/agent_state/phases/1/gate.forced"; gate; is "it can't be forced without an answer per finding" 2 "$RC" "security_acknowledged"

echo "── risky work can't use the track"
risky() { # name, file, content, expected text
  proj "$1"; mkdir -p "$(dirname "$D/$2")"; printf '%s\n' "$3" > "$D/$2"; ci risky; finish; gate; is "$1 → block" 2 "$RC" "$4"
}
risky "sign-in code"   src/login.ts   'export function check(userPassword: string) {}' "sign-in or session code: src/login.ts:1"
risky "a migration"    db/migrations/001_init.up.sql 'create table t(id int)' "database change"
risky "a CI change"    .github/workflows/ci.yml 'on: push' "CI change"
risky "infrastructure" infra/main.tf  'resource "x" "y" {}' "infrastructure change"
risky "payments"       src/pay.ts     'import Stripe from "stripe"' "payments"
risky "customer data"  src/list.ts    'const q = { tenantId: 1 }' "customer or tenant data"
risky "a huge phase"   src/big.js     "$(seq 1 3001 | sed 's/^/x/')" "added source lines"
echo '{"blockers":["x"],"user_rationale":"ok","security_acknowledged":[{"finding":"a","approved_by":"b","reason":"c"},{"finding":"a","approved_by":"b","reason":"c"}]}' > "$D/agent_state/phases/1/gate.forced"
gate; is "and forcing the gate doesn't help" 2 "$RC"
proj testwords; mkdir "$D/tests"; echo "password" > "$D/tests/a.test.js"; ci t; finish; gate; is "risky words only in tests don't count" 0 "$RC"
echo "────────────────────────────────────────────"
echo "direct-track.test.sh: $PASS passed, $FAIL failed"; [ "$FAIL" = 0 ]
