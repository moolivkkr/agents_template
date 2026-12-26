#!/usr/bin/env bash
# code-index-guidance.test.sh — every session that reads code is told to ask the code index first: framework agents
# (operating contract), built-in agents (SubagentStart card), the main session (SessionStart hook, CLAUDE.md
# template) and the commands that trace code themselves. The commands named must exist in sdlc-graph.py.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$ROOT"
fail=0; n=0
# Read all input before matching: `writer | grep -q` closes the pipe early, and under pipefail Linux reports
# the writer's SIGPIPE as a failure.
match_all() { local t; t="$(cat)"; grep "$@" <<<"$t"; }
ok() { n=$((n+1)); if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fail=$((fail+1)); fi; }
names_all() { local t; t="$(cat)"; for w in sdlc-graph.py consumers impact flow possible_callers; do [[ "$t" == *"$w"* ]] || { echo "  missing: $w"; return 1; }; done; }

missing=""
for f in .claude/agents/core/*.md .claude/agents/templates/*.tmpl; do
  grep -q 'BEGIN operating-contract' "$f" || continue
  names_all < "$f" >/dev/null || missing="$missing $f"
done
ok "every agent and template with the operating contract carries the code-index rule${missing:+ (missing:$missing)}" '[ -z "$missing" ]'
ok "agents without the contract: none" '[ -z "$(grep -L "BEGIN operating-contract" .claude/agents/core/*.md .claude/agents/templates/*.tmpl)" ]'

W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
mkdir -p "$W/p/.claude/hooks"; cp .claude/hooks/sdlc-graph.py .claude/hooks/tc-inventory.py "$W/p/.claude/hooks/"
ok "SessionStart: a project with no facts still gets the rule" '(cd "$W/p" && HOME="$W" bash "$ROOT/.claude/hooks/inject-project-facts.sh") | names_all'
mkdir -p "$W/bare"
ok "SessionStart: silent where the index is not installed" '[ -z "$(cd "$W/bare" && HOME="$W" bash "$ROOT/.claude/hooks/inject-project-facts.sh")" ]'
card() { (cd "$1" && printf '{"hook_event_name":"SubagentStart","agent_id":"a%s","agent_type":"%s","cwd":"."}' "$RANDOM" "$2" | python3 "$ROOT/.claude/hooks/agent-budget.py"); }
for t in general-purpose Explore Plan; do ok "SubagentStart: $t gets the rule" 'card "$W/p" '"$t"' | names_all'; done
ok "SubagentStart: a framework agent is not told twice" '! card "$W/p" code_reviewer_I | match_all -q "CODE INDEX"'
ok "SubagentStart: nothing where the index is not installed" '! card "$W/bare" general-purpose | match_all -q "CODE INDEX"'
ok "CLAUDE.md template carries the rule" 'names_all < .claude/templates/CLAUDE.md.template'
for c in diagnose:flow hotfix:impact review:consumers; do
  ok "/${c%%:*} uses ${c##*:}" 'grep -q "sdlc-graph.py '"${c##*:}"'\|sdlc-graph.py.*'"${c##*:}"'" .claude/commands/'"${c%%:*}"'.md'
done
for c in consumers impact flow; do ok "sdlc-graph.py has $c" 'python3 .claude/hooks/sdlc-graph.py '"$c"' --help >/dev/null'; done
ok "every agent and template is told to look documents up with find and trace" '[ -z "$(grep -L "other words>" .claude/agents/core/*.md .claude/agents/templates/*.tmpl)" ]'
# every agent is either given a brief or listed with the reason it needs none
ok "every agent and template is classified: brief or no brief" 'python3 - <<"PY"
import glob, importlib.util, os, sys
s = importlib.util.spec_from_file_location("g", ".claude/hooks/sdlc-graph.py"); g = importlib.util.module_from_spec(s); s.loader.exec_module(g)
names = {os.path.basename(f).split(".")[0] for f in glob.glob(".claude/agents/core/*.md") + glob.glob(".claude/agents/templates/*.tmpl")}
known = (set(g.BRIEF_PARTS) - {"main_session"}) | set(g.NO_BRIEF)
print("  unclassified:", sorted(names - known), "gone:", sorted(known - names), "both:", sorted(set(g.BRIEF_PARTS) & set(g.NO_BRIEF)))
sys.exit(names != known or bool(set(g.BRIEF_PARTS) & set(g.NO_BRIEF)))
PY'
B="$W/b"; mkdir -p "$B/.claude/hooks" "$B/docs/design/phases/1/specs" "$B/agent_state/phases/1"; cp .claude/hooks/*.py "$B/.claude/hooks/"
printf '# BRD\n\n### FR-001: One\n- Phase: 1\nalpha\n' > "$B/docs/BRD.md"; printf '# Plan\n\nbeta\n' > "$B/docs/design/phases/1/phase_context.md"
hook() { printf '{"hook_event_name":"SubagentStart","agent_type":"%s"}' "$1" | CLAUDE_PROJECT_DIR="$B" python3 "$B/.claude/hooks/agent-brief.py"; }
ok "brief hook: a phase agent is pointed to its brief" 'hook unit_test_agent | jq -e ".hookSpecificOutput.additionalContext | test(\"briefs/phase-1/unit_test_agent.md\")" >/dev/null && grep -q beta "$B/agent_state/graph/briefs/phase-1/unit_test_agent.md"'
ok "brief hook: other agents get nothing" '[ -z "$(hook general-purpose; hook brd_writer; hook Explore)" ]'
ok "brief hook: twelve agents starting together all get one" '
  for a in unit_test_agent ui_test_agent code_reviewer_I code_reviewer_II security_reviewer spec_impl_reconciler dependency_scanner acceptance_test_agent ui_standards_auditor accessibility_auditor code_quality_verifier test_runner; do hook $a > "$W/h.$a" & done; wait
  [ "$(cat "$W"/h.* | grep -c "BRIEF ")" = 12 ] && [ ! -e "$B/agent_state/graph/briefs-errors.log" ]'
ok "orchestrator: no fix round before the last first review, test changes checked before 3v" '
  O=.claude/commands/develop-orchestrator.md; grep -q "No fix round before the last first review" $O &&
  [ "$(grep -n "^### Before 3v" $O | cut -d: -f1)" -lt "$(grep -n "^### Wave 3 Verification" $O | cut -d: -f1)" ]'
ok "gate: final claims are requirements, and a refuted requirement still blocks" 'grep -q "as a requirement the product must meet" .claude/skills/core/gate-verification.md && grep -q "limits word for word from the requirement" .claude/skills/core/gate-verification.md && grep -q "Majority-refute → the item fails" .claude/skills/core/gate-verification.md'
# the early test-change check, exactly as the orchestrator prints it
Q="$W/q"; mkdir -p "$Q/.claude/hooks" "$Q/agent_state/phases/1" "$Q/e2e"; cp .claude/hooks/*.py "$Q/.claude/hooks/"; git -C "$Q" init -q; echo x > "$Q/a"; git -C "$Q" add a; git -C "$Q" -c user.name=t -c user.email=t@t commit -qm a
git -C "$Q" rev-parse HEAD > "$Q/agent_state/phases/1/base_sha"; awk '/^### Before 3v/{s=1} s&&/^```$/{exit} f{print} s&&/^```bash/{f=1}' .claude/commands/develop-orchestrator.md > "$W/early.sh"
early() { git -C "$Q" add -A; (cd "$Q" && PHASE=1 bash "$W/early.sh"); }
ok "early check: a skip without a reason in a new test is reported" 'printf "test.skip(\"TC-E2E-10101 x\", () => {});\n" > "$Q/e2e/a.spec.ts"; early | match_all -q "added_skip e2e/a.spec.ts:1"'
ok "early check: with a dated reason it prints nothing" 'printf "// TEST-CHANGE 2026-12-26 phase 1: this browser has no such setting to emulate (spec: TC-E2E-10101)\ntest.skip(\"TC-E2E-10101 x\", () => {});\n" > "$Q/e2e/a.spec.ts"; [ -z "$(early)" ]'
# the project's index setting: off removes look-ups, briefs and instructions, never the traceability commands
G="$B/.claude/hooks/sdlc-graph.py"; ix() { python3 "$G" --root "$B" "$@"; }
facts() { (cd "$B" && HOME="$W" bash "$ROOT/.claude/hooks/inject-project-facts.sh"); }
ok "index setting: auto by default, and in use" 'ix index | match_all -q "^index: on (setting auto"'
ix interactive on >/dev/null; ix index off >/dev/null
ok "index off: saved next to the other settings" 'jq -e ".index == \"off\" and .interactive == true" "$B/agent_state/config/graph-policy.json" >/dev/null'
ok "index off: every look-up says so and exits 5" 'for c in "find x" "status" "consumers x" "impact x" "flow x" "context --agent unit_test_agent --phase 1" "brief --agents unit_test_agent --phase 1" "diff-context --phase 1" "repomap"; do o=$(ix $c); [ $? = 5 ] && [[ "$o" == "GRAPH UNAVAILABLE"* ]] || { echo "  $c"; false; break; }; done'
ok "index off: build, tc, trace, orphans, split and the gate still answer" 'ix build >/dev/null && for c in "tc --phase 1" "trace FR-001" "orphans" "split --phase 1" "gate --phase 1 --tc-only"; do o=$(ix $c 2>&1); [ $? -le 1 ] && ! grep -q "UNAVAILABLE\|Traceback" <<<"$o" || { echo "  $c: $o"; false; break; }; done'
ok "index off: a starting agent gets no brief and is told to read directly" 'o=$(hook unit_test_agent); grep -q "switched off" <<<"$o" && ! grep -q "BRIEF " <<<"$o"'
ok "index off: built-in agents and the main session are not told to use it" '! card "$B" general-purpose | match_all -q "CODE INDEX" && facts | match_all -q "^INDEX OFF" && ! facts | match_all -q "CODE INDEX"'
ok "index setting: SDLC_INDEX wins for one session" 'SDLC_INDEX=on ix index | match_all -q "^index: on"'
ix index auto >/dev/null
ok "index auto: briefs and instructions are back" 'hook unit_test_agent | match_all -q "BRIEF " && facts | match_all -q "CODE INDEX"'
rm -f "$B/agent_state/config/graph-policy.json"
# one component per agent: full text for its own spec, a map with line ranges for the rest
printf '# Spec: Orders\n\nCovers FR-001.\n\n## Rules\norders text\n' > "$B/docs/design/phases/1/specs/orders.md"; printf '# Spec: Billing\n\nCovers FR-002.\n\n## Totals\nbilling text\n' > "$B/docs/design/phases/1/specs/billing.md"
printf '\n### FR-002: Two\n- Phase: 1\nbeta requirement\n\n**FR-003: Three**\ngamma requirement\n' >> "$B/docs/BRD.md"
spawn() { python3 -c 'import json,sys; print(json.dumps({"hook_event_name":"PreToolUse","session_id":"s","tool_name":"Agent","tool_input":{"subagent_type":sys.argv[1],"prompt":sys.argv[2]}}))' "$1" "$2" | CLAUDE_PROJECT_DIR="$B" python3 "$B/.claude/hooks/agent-brief.py"; }
start() { printf '{"hook_event_name":"SubagentStart","session_id":"s","agent_type":"%s"}' "$1" | CLAUDE_PROJECT_DIR="$B" python3 "$B/.claude/hooks/agent-brief.py"; }
BD="$B/agent_state/graph/briefs/phase-1"; spawn spec_verifier "Verify docs/design/phases/1/specs/orders.md"
ok "scoped brief: own spec and requirement in full, the rest of the phase as a map" '
  start spec_verifier | match_all -q "spec_verifier__orders" && T=$(cat "$BD"/spec_verifier__orders_*.md) && grep -q "orders text" <<<"$T" && grep -q "alpha" <<<"$T" && ! grep -q "billing text\|beta requirement\|gamma requirement" <<<"$T" &&
  grep -q "^5-7   Totals" <<<"$T" && grep -q "FR-002: Two" <<<"$T" && grep -q "FR-003: Three" <<<"$T"'
spawn spec_verifier "Verify docs/design/phases/1/specs/billing.md"
ok "scoped brief: agents with one role that start together are each offered both, to take their own" 'start spec_verifier > "$W/o"; grep -q "Take the ONE brief" "$W/o" && grep -q spec_verifier__orders "$W/o" && grep -q spec_verifier__billing "$W/o"'
ok "scoped brief: a developer gets its whole spec, not only the sections with test rows" 'spawn backend_developer "Build specs/billing.md"; cat "$BD"/backend_developer__billing_*.md | match_all -q "billing text"'
# a component's brief: table rows and decisions about other things become one line each, its own stay in full
L="$W/l"; mkdir -p "$L/docs/design/phases/1/specs"; python3 - "$L" <<'PY'
import sys
L = sys.argv[1]; w = lambda p, t: open(f"{L}/docs/{p}", "w").write(t)
w("BRD.md", "# BRD\n\n### FR-001: One\n- Phase: 1\nalpha\n\n### FR-002: Two\n- Phase: 1\nbeta\n\n## Matrix\n| ID | Test |\n|---|---|\n| FR-001 | own-row |\n| FR-002 | other-row |\n| FR-001 to FR-005 | range-row |\n| none | plain-row |\n| FR-002, NFR-SEC-001 | nfr-row |\n")
d = lambda n, t, b: f"### D-{n:03d} {t}\n- decision: {b}\n" + "filler words here\n" * 90 + "\n"
w("DECISIONS.md", "# Decisions\n\nintro-line\n\n" + d(1, "Cited", "cited-text") + d(2, "Limits", "the orders API retries, named-text") + d(3, "Other", "unrelated-text") + d(4, "Req", "FR-001 requirement-text") + d(5, "D-001 amended", "amending-text") + d(6, "Cache rule stays", "more unrelated-text2") * 14)
w("design/phases/1/specs/orders.md", "# Spec: Orders\n\nCovers FR-001. See D-001.\n"); w("design/phases/1/specs/billing.md", "# Spec: Billing\n\nCovers FR-002.\n")
PY
lb() { python3 .claude/hooks/sdlc-graph.py brief --root "$L" --phase 1 --agents "$1" --focus "$2" | tr ' ' '\n' | grep briefs/ | sed "s#^#$L/#" | xargs cat; }
ok "scoped brief: BRD table rows of other requirements are listed by line, its own, ranges and NFR rows are quoted" 'T=$(lb code_reviewer_I "Component: orders"); for x in own-row range-row plain-row nfr-row; do grep -q "$x" <<<"$T" || exit 1; done; ! grep -q other-row <<<"$T" && grep -q "table rows about FR-002" <<<"$T"'
ok "scoped brief: decisions that are cited, name the component or its requirement, or amend one stay in full; the others keep their ruling" 'T=$(lb code_reviewer_I "Component: orders"); for x in intro-line cited-text named-text requirement-text amending-text; do grep -q "$x" <<<"$T" || exit 1; done; ! grep -q "unrelated-text" <<<"$T" && grep -qE "^[0-9]+-[0-9]+ D-003 Other" <<<"$T"'
# a decision that no longer holds is a heading, marked as such, in every brief; the active ones keep their text
R="$W/rv"; cp -R "$L" "$R"; rm -rf "$R/agent_state"; printf '# Decisions\n\nintro-line\n\n### D-001 Old rule\n- status: reversed\n- decision: old-text\n\n### D-002 New rule\n- status: active\n- decision: new-text\n' > "$R/docs/DECISIONS.md"
rb() { python3 .claude/hooks/sdlc-graph.py brief --root "$R" --phase 1 --agents "$1" ${2:+--focus "$2"} | tr ' ' '\n' | grep briefs/ | sed "s#^#$R/#" | xargs cat; }
ok "brief: a reversed decision is one marked line, an active one is quoted" 'for f in "" "Component: orders"; do T=$(rb code_reviewer_I "$f"); grep -q new-text <<<"$T" && grep -q intro-line <<<"$T" && ! grep -q old-text <<<"$T" && grep -q "D-001 Old rule \[REVERSED" <<<"$T" || exit 1; done'
ok "planning: the agents that set rules test them first, with combinations" 'for a in phase_assumptions_analyzer decision_researcher spec_writer adr_agent impl_guidelines_agent spec_verifier; do grep -q "decision-check.md" .claude/agents/core/$a.md || exit 1; done; grep -q "Combinations" .claude/skills/core/decision-check.md'
ok "planning: an absolute rule states its range, and security rules stay absolute" 'grep -q "say where it holds" .claude/agents/core/brd_agent.md && grep -q "never add a range to those" .claude/agents/core/brd_agent.md && grep -q "Absolute rules without a range" .claude/agents/core/spec_verifier.md && grep -q "a range added to one of them = \*\*BLOCKING" .claude/agents/core/spec_verifier.md'
ok "models: the list in model-routing.md, the inventory and the agents' own files agree" 'python3 - <<"PY"
import glob, os, re
fm = {}
for f in glob.glob(".claude/agents/core/*.md") + glob.glob(".claude/agents/templates/*.tmpl"):
    h = open(f).read().split("\n---", 1)[0]
    fm[re.sub(r"\..*", "", os.path.basename(f))] = tuple(re.search(rf"^{k}: *(\S+)", h, re.M).group(1) for k in ("model", "effort"))
line = next(l for l in open(".claude/skills/core/model-routing.md") if l.startswith("- **`sonnet`:**"))
listed = set(re.findall(r"`(\w+)`", line.split("These are:")[1]))
assert listed == {k for k, v in fm.items() if v[0] == "sonnet"}, listed ^ {k for k, v in fm.items() if v[0] == "sonnet"}
for a, m in re.findall(r"\| `(\w+)` \| ((?:opus|sonnet)/\w+) \|", open(".claude/agents/INVENTORY.md").read()):
    assert a not in fm or "/".join(fm[a]) == m, (a, m, fm[a])
PY'
ok "models: generated agents keep the model of their template" 'grep -q "keeps the .model. and .effort. of its template" .claude/agents/core/agent_factory.md && grep -q "equal those of the template" .claude/commands/init.md && ! grep -q "every agent is .model: opus" .claude/commands/init.md'
ML="$W/model"; mkdir -p "$ML/.claude/agents/generated" "$ML/.claude/agents/rule_board"
printf -- '---\nname: own_a\nmodel: opus\n---\n<!-- BEGIN operating-contract -->\n' > "$ML/.claude/agents/generated/own_a.md"
printf -- '---\nname: other_a\nmodel: opus\n---\nnot a framework agent\n' > "$ML/.claude/agents/other_a.md"
cp "$ML/.claude/agents/generated/own_a.md" "$ML/.claude/agents/rule_board/rule_a.md"
lock() { printf '{"hook_event_name":"PreToolUse","tool_name":"Agent","tool_input":{"subagent_type":"%s","prompt":"p","description":"d"%s}}' "$1" "${2:+,\"model\":\"$2\"}" | HOME="$W" CLAUDE_PROJECT_DIR="$ML" python3 .claude/hooks/agent-brief.py; }
ok "models: another model for a framework agent is removed, the rest of the start is kept" 'lock own_a sonnet | jq -e ".hookSpecificOutput.updatedInput == {\"subagent_type\":\"own_a\",\"prompt\":\"p\",\"description\":\"d\"} and (.hookSpecificOutput | has(\"permissionDecision\") | not)" >/dev/null'
ok "models: fable, the own model, no model, other agents and the off switch are left alone" '[ -z "$(lock own_a fable; lock own_a opus; lock own_a; lock other_a sonnet; lock rule_a sonnet; lock missing sonnet; SDLC_MODEL_LOCK=0 lock own_a sonnet)" ]'
ok "house style: copied into the guidelines" 'grep -q "house-style.md" .claude/agents/core/impl_guidelines_agent.md'
python3 - "$L" <<'PY'
import sys
open(sys.argv[1] + "/docs/design/phases/1/specs/ledger.md", "w").write("# Spec: Ledger\n\nCovers FR-001.\n\n## Rules\nrule-text\n" + "long rule text here\n" * 6000 + "\n## Tests\n| ID | Case |\n|---|---|\n| TC-UNIT-10001 | row-one |\n| TC-UNIT-10002 | row-two |\n\n## After\nafter-text\n")
PY
ok "scoped brief: test rows of a long spec are listed by line for the code reviewers, quoted for the test check" 'T=$(lb code_reviewer_I "Component: ledger"); grep -q rule-text <<<"$T" && grep -q after-text <<<"$T" && ! grep -q row-one <<<"$T" && grep -q "TC-UNIT-10001 to TC-UNIT-10002" <<<"$T" && U=$(lb spec_test_reconciler "Component: ledger") && grep -q row-two <<<"$U"'
ok "brief command: says to open the parts with Read, one call per file, because two parts in one shell command are cut off" 'python3 .claude/hooks/sdlc-graph.py brief --root "$L" --phase 1 --agents main_session | match_all -q "one call per file.*cut off"'
ok "scoped brief: over the size limit a reviewer gets its spec as line ranges and its own requirements in full; the test check is unchanged" 'export SDLC_REVIEW_BRIEF_CHARS=60000; T=$(lb code_reviewer_I "Component: ledger"); U=$(lb spec_test_reconciler "Component: ledger"); unset SDLC_REVIEW_BRIEF_CHARS; ! grep -q "| rule-text" <<<"$T" && grep -qE "^[0-9]+-[0-9]+ +Rules" <<<"$T" && grep -q "| alpha" <<<"$T" && ! grep -q "| beta" <<<"$T" && grep -q "| rule-text" <<<"$U"'
ok "whole-phase brief: every decision and table row is quoted" 'T=$(lb code_reviewer_I "Review phase 1"); grep -q "unrelated-text2" <<<"$T" && grep -q other-row <<<"$T"'
# a developer in its own worktree: queries answer from its own code, its brief has full paths
( cd "$B" && git init -q . && printf 'agent_state/\n' > .gitignore && git add -A && git -c user.name=t -c user.email=t@t commit -qm x && git worktree add -q --detach agent_state/phases/1/tasks/t-1 )
WT="$B/agent_state/phases/1/tasks/t-1"; printf 'def only_here():\n    return 1\n\n\ndef user():\n    return only_here()\n' > "$WT/w.py"
q() { (cd "$1"; CLAUDE_PROJECT_DIR="$B" python3 "$B/.claude/hooks/sdlc-graph.py" consumers only_here 2>&1); }
ok "worktree: the index answers from the worktree the command runs in, and the main checkout does not see it" 'q "$WT" | match_all -q "w.py:6" && ! q "$B" | match_all -q "w.py" && mkdir -p "$WT/sub" && q "$WT/sub" | match_all -q "w.py:6"'
spawn api_developer "Build specs/orders.md. WORKING DIRECTORY: $WT."
ok "worktree: the agent gets its brief by full path and is told to query its own code" 'start api_developer > "$W/o"; F=$(jq -r .hookSpecificOutput.additionalContext "$W/o" | grep -o "[^ ]*/briefs/phase-1/api_developer__[^ ]*\.md" | head -1); [ "${F#/}" != "$F" ] && [ -f "$F" ] && grep -q "cd $WT && python3" "$W/o"'
spawn unit_test_agent "Test FR-001 to FR-002"
ok "scoped brief: requirement ranges in the prompt are understood" 'T=$(cat "$BD"/unit_test_agent__FR_001_FR_002_*.md); T2=$(spawn spec_writer "Write the spec for FR-002 to FR-003"; cat "$BD"/spec_writer__FR_002_FR_003_*.md); grep -q "beta requirement" <<<"$T2" && grep -q "gamma requirement" <<<"$T2" && ! grep -q "^[0-9]*| alpha" <<<"$T2"'
ok "scoped brief: specs/* means the whole phase, whatever file is named next to it" 'L=$(cd "$B"; python3 .claude/hooks/sdlc-graph.py brief --phase 1 --agents brd_spec_reconciler --focus "Compare docs/design/phases/1/specs/*.md INCLUDING orders.md with the BRD"); grep -q "HOLDS in full: .*specs/billing.md.*specs/orders.md" <<<"$L"'
ok "scoped brief: requirements of later phases named as out of scope do not narrow it" '(cd "$B"; python3 - <<PY
import argparse, importlib.util, unittest.mock as k
s = importlib.util.spec_from_file_location("g", ".claude/hooks/sdlc-graph.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
class G:
    def nodes(self, q, *a): return [{"file": f"docs/design/phases/1/specs/{x}.md"} for x in ("orders", "billing-api")]
    def edges(self, q, *a): return [{"src": f"req:FR-00{n}", "dst": "phase:1"} for n in (1, 2)] if "assigned_to" in q else []
f = lambda t: m.brief_focus(G(), 1, t)
assert f("FR-003..FR-009 are later phases") == ([], set()), f("FR-003..FR-009 are later phases")
assert f("Check FR-001 to FR-002 with the code") == ([], set())
assert f("Only FR-002") == ([], {"FR-002"})
assert f("Component: billing. Review the code")[0] == ["docs/design/phases/1/specs/billing-api.md"]
assert f("Component: shipping. Review the code")[0] == []
PY
)'
ok "reviewers that compare with the specs hold them when they are short" '(cd "$B"; for r in code_reviewer_II spec_test_reconciler; do python3 .claude/hooks/sdlc-graph.py brief --phase 1 --agents $r | match_all -q "HOLDS in full: .*specs/billing.md.*specs/orders.md" || exit 1; done)'
ok "short project documents are quoted, long ones become line ranges" '(cd "$B"; b() { python3 .claude/hooks/sdlc-graph.py brief --phase 1 --agents spec_impl_reconciler; }; b | match_all -q "HOLDS in full: .*phase_context.md" || exit 1
  cp docs/design/phases/1/phase_context.md "$W/ctx"; for i in $(seq 1 700); do echo "a long line of context to pass the limit of a short document"; done >> docs/design/phases/1/phase_context.md; b > "$W/o"; cp "$W/ctx" docs/design/phases/1/phase_context.md; grep -q "line ranges for: .*phase_context.md" "$W/o")'
# agents that need only a part of a document get that part and the document's map
N="$W/narrow"; mkdir -p "$N/docs/design/phases/1/specs" "$N/agent_state/phases/1/reports"; ( cd "$N"; git init -q
  printf '# BRD\n\n### FR-001: One\n- Phase: 1\n' > docs/BRD.md; printf '# Context\n\nctx-rule\n' > docs/design/phases/1/phase_context.md
  printf '# Guide\n\n## 1. Naming\n\nnaming-text\n\n## 2. Dependency Management\n\npinned-versions\n\n## 3. Build\n\nnpm install scripts of a package stay off\n' > docs/IMPLEMENTATION_GUIDELINES.md
  printf '# Screen\n\n## Rules\n\nrule-text\n\n## Test cases\n\n| ID | What | Priority | Tier |\n|---|---|---|---|\n| TC-E2E-10101 | FR-001 row-text | HIGH | e2e |\n' > docs/design/phases/1/specs/screen.md
  echo a > a.txt; git add .; git -c user.name=t -c user.email=t@t commit -qm one; git rev-parse HEAD > agent_state/phases/1/wave4_sha; echo b > later.txt; git add .; git -c user.name=t -c user.email=t@t commit -qm two )
nb() { python3 .claude/hooks/sdlc-graph.py brief --root "$N" --phase 1 --agents "$1" --focus "$2" | tr ' ' '\n' | grep briefs/ | sed "s#^#$N/#" | xargs cat; }
ok "brief: the dependency scan gets the sections about packages, and a map of the rest" 'T=$(nb dependency_scanner "Phase 1"); grep -q pinned-versions <<<"$T" && grep -q "scripts of a package" <<<"$T" && ! grep -q naming-text <<<"$T" && grep -q "Map of docs/IMPLEMENTATION_GUIDELINES.md" <<<"$T"'
ok "brief: the browser run gets its test rows and a map of the spec, even when its prompt names the spec" 'T=$(nb e2e_orchestrator "Run specs/screen.md"); grep -q row-text <<<"$T" && ! grep -q "| rule-text" <<<"$T" && grep -q "Map of docs/design/phases/1/specs/screen.md" <<<"$T"'
ok "brief: a first security review gets the phase rules in full" 'nb security_reviewer "Security review of phase 1" | match_all -q ctx-rule; r1=$?; touch "$N/agent_state/phases/1/reports/security_review.md"; [ $r1 = 0 ] && nb security_reviewer "Security review of phase 1" | match_all -q ctx-rule'
ok "brief: a security re-review gets the changes since the first one and a map of the rules" 'T=$(nb security_reviewer "Wave 5v re-review of phase 1"); ! grep -q ctx-rule <<<"$T" && grep -q "Map of docs/design/phases/1/phase_context.md" <<<"$T" && grep -q "later.txt" <<<"$T" && ! grep -q "a.txt" <<<"$T"'
ok "brief: a security re-review without a known start commit still gets the rules in full" 'rm "$N/agent_state/phases/1/wave4_sha"; nb security_reviewer "Wave 5v re-review of phase 1" | match_all -q ctx-rule'
ok "split: a small phase is one group; a large one is split with every spec in exactly one group" '(cd "$B"; python3 .claude/hooks/sdlc-graph.py split --phase 1 | match_all -q "1 group" && [ "$(python3 .claude/hooks/sdlc-graph.py split --phase 1 --tokens 20 | grep -c "^group")" = 2 ])'
ok "brief hook: says which documents the brief holds, before the agent opens anything" 'start spec_verifier | match_all -q "HOLDS in full: .*specs/billing.md"'
ok "main session brief: facts, and a map with line ranges instead of the documents" '(cd "$B"; python3 .claude/hooks/sdlc-graph.py brief --phase 1 --agents main_session >/dev/null; T=$(cat agent_state/graph/briefs/phase-1/main_session.md); grep -q "Map of docs/BRD.md" <<<"$T" && grep -q "^5-7   Totals" <<<"$T" && ! grep -q "billing text\|alpha" <<<"$T")'
ok "index usage: a words search in the documents is a miss, a pattern or a count is not" 'python3 - <<PY
import importlib.util
s = importlib.util.spec_from_file_location("u", "scripts/index-usage.py"); u = importlib.util.module_from_spec(s); s.loader.exec_module(u)
k = lambda c: [x for x, _ in u.calls("Bash", {"command": c}, "/p", set())]
assert k("grep -n \"live region|hidden\" docs/BRD.md") == ["text"]
assert k("grep -rnE \"BD-(32|33)\\b\" docs/BRD.md") == ["text"]
assert k("grep -rnE \"^. TC-[A-Z0-9]+\" docs/BRD.md") == ["pattern"]
assert k("grep -c FR-001 docs/BRD.md") == ["pattern"]
PY'
mkdir -p "$B/docs/design/phases/2"; printf '# Plan\n\nlater phase\n' > "$B/docs/design/phases/2/phase_context.md"; rm "$B/agent_state/graph/briefs/prepared.jsonl"
ok "brief hook: the phase in the prompt wins over a later phase that already has documents" 'spawn brd_spec_reconciler "Reconcile phase 1"; start brd_spec_reconciler | match_all -q "briefs/phase-1/brd_spec_reconciler.*in phase 1,"'
touch "$B/agent_state/phases/1/gate.passed"; mkdir -p "$B/agent_state/phases/2"; touch "$B/agent_state/phases/2/gate.passed"
ok "brief hook: re-checking a phase whose gate has passed still gets its brief" 'spawn plan_goal_verifier "Re-check docs/design/phases/1/PHASE_PLAN.md"; start plan_goal_verifier | match_all -q "briefs/phase-1/plan_goal_verifier"'
rm -r "$B/agent_state/phases/1/gate.passed" "$B/agent_state/phases/2" "$B/docs/design/phases/2"
rm "$B/agent_state/graph/briefs/prepared.jsonl"
{ echo "# Plan"; for i in $(seq 1 1500); do echo "line $i of a long plan, long enough to need several parts in the brief"; done; } > "$B/docs/design/phases/1/PHASE_PLAN.md"
ok "brief: no part is long enough for a shell command to cut it off, and every line is there" '
  hook plan_goal_verifier | match_all -q "then agent_state/graph/briefs/phase-1/plan_goal_verifier-2.md to "; F=$(cd "$B" && ls agent_state/graph/briefs/phase-1/plan_goal_verifier*.md); [ "$(echo "$F" | wc -l)" -ge 4 ] && (cd "$B" && [ "$(wc -c $F | grep -v total | sort -n | tail -1 | awk "{print \$1}")" -lt 29000 ] && [ "$(cat $F | grep -c "of a long plan")" = 1500 ] && grep -q "What starts where: part 1" $F)'
mkdir -p "$B/agent_state/autonomous"; echo "{\"active\":true,\"status\":\"running\",\"phase\":1,\"next_step\":\"accept\"}" > "$B/agent_state/autonomous/run.json"
ok "brief hook: none while /accept covers every phase" '[ -z "$(hook acceptance_test_agent)" ]'
echo "{\"active\":true,\"status\":\"running\",\"phase\":0,\"next_step\":\"init\"}" > "$B/agent_state/autonomous/run.json"
ok "brief hook: during /init (phase 0) the first phase 1 agents get one" 'hook phase_assumptions_analyzer | match_all -q "BRIEF phase_assumptions_analyzer"'
rm "$B/agent_state/autonomous/run.json"; touch "$B/agent_state/phases/1/gate.passed"
ok "every agent knows what to do after a refused command, and stops only its own servers" 'for f in $(grep -rl "BEGIN operating-contract" .claude/agents --include="*.md" --include="*.tmpl"); do grep -q "A refused command:" "$f" && grep -q "Stop only what you started" "$f" || { echo "$f"; exit 1; }; done'
ok "develop: no agent waits for another agent's file" 'grep -q "Never tell an$" .claude/commands/develop-orchestrator.md && grep -q "starts after that agent has returned" .claude/commands/develop-orchestrator.md'
ok "brief hook: none when no phase is open" '[ -z "$(hook unit_test_agent)" ]'
# the usage checker, on made-up session logs
L="$W/logs/s1/subagents"; mkdir -p "$L"; BF="agent_state/graph/briefs/phase-1/unit_test_agent.md"
log() { python3 - "$@" <<"PY"
import json, sys
out, second = sys.argv[1], sys.argv[2]; bf = "agent_state/graph/briefs/phase-1/unit_test_agent.md"
u = lambda i, c: json.dumps({"type": "assistant", "timestamp": "2026-01-01T00:00:00Z", "message": {"id": i, "usage": {"input_tokens": 9}, "content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": c}}]}})
r = lambda i, t: json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": t}]}})
open(out, "w").write("\n".join([json.dumps({"attachment": "BRIEF unit_test_agent: " + bf})] + ([u("a", "cat " + bf), r("a", "## docs/BRD.md\n")] if second != "unread" else []) + [u("b", second), r("b", "x" * 20000)]))
PY
echo "{\"agentType\":\"unit_test_agent\"}" > "${1%.jsonl}.meta.json"; }
use() { python3 scripts/index-usage.py "$B" --logs "$W/logs"; }
log "$L/agent-1.jsonl" "ls src"; ok "index-usage: brief read, nothing re-read → ok" 'use >/dev/null'
sed "s/BRIEF unit_test_agent: \([^\"]*\)/BRIEF unit_test_agent: \1 (~9,000 tokens)/" "$L/agent-1.jsonl" > "$W/cut" && mv "$W/cut" "$L/agent-1.jsonl"
ok "index-usage: a brief whose output was cut off is not counted as read" '! use > "$W/u" && grep -q "brief not read" "$W/u"'
log "$L/agent-1.jsonl" unread; ok "index-usage: brief not read → problem" '! use > "$W/u" && grep -q "brief not read" "$W/u"'
head -c 20000 /dev/zero | tr "\0" x >> "$B/docs/BRD.md"; log "$L/agent-1.jsonl" "cd $B; cat docs/BRD.md"
ok "index-usage: a document from the brief read again → problem" '! use > "$W/u" && grep -q "re-read docs/BRD.md" "$W/u"'
python3 - "$L/agent-2.jsonl" "$B" <<"PY"
import json, sqlite3, sys, os
out, root = sys.argv[1:]; rows = []
def call(i, cmd, res):
    rows.append({"type": "assistant", "timestamp": "2026-01-02T00:00:00Z", "message": {"id": i, "usage": {"input_tokens": 1000}, "content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": cmd}}]}})
    r = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": res}]}}
    rows.extend([r, r])                                     # real logs repeat results
name = "loadTotals"
db = sqlite3.connect(root + "/agent_state/graph/graph.sqlite"); db.execute("INSERT INTO nodes(id, kind, name, file) VALUES ('s1', 'symbol', ?, 'src/totals.ts')", (name,)); db.commit()
call("a", "cat docs/BRD.md", "x" * 4000)
call("b", f"grep -rn '{name}' src", "y" * 400)
call("c", "grep -n 'FR-001' docs/BRD.md | head", "z" * 400)
call("d", "npm test | grep FAIL; grep -rn 'TODO' src; grep -n x run.log; grep -rn foo .claude/hooks", "ok")
call("e", f"python3 .claude/hooks/sdlc-graph.py consumers {name}", "{}")
open(out, "w").write("\n".join(map(json.dumps, rows)))
PY
echo "{\"agentType\":\"code_reviewer_I\",\"description\":\"Review phase 1\"}" > "$L/agent-2.meta.json"
python3 scripts/index-usage.py "$B" --logs "$W/logs" --since 2026-01-02 --json > "$W/u.json"
ok "index-usage: each kind of miss is counted once, by step; pattern, log and framework searches are not misses" '
  jq -e ".steps[0].step == \"7 review\" and .steps[0].misses == {\"no brief\":1,\"unread\":0,\"re-read\":0,\"whole\":1,\"text\":1,\"code\":1} and .total.used == 1" "$W/u.json" >/dev/null || { jq .steps "$W/u.json"; false; }'
ok "index-usage: a result the log repeats is read once" '[ "$(jq .total.read_tok "$W/u.json")" -lt 1300 ]'
ok "no agent carries the skill list (disallowedTools: Skill): 7,700 to 11,300 tokens on every turn, and no agent uses it" '
  ( for f in .claude/agents/core/*.md .claude/agents/templates/*.tmpl; do sed -n "2,/^---$/p" "$f" | match_all -qx "disallowedTools: Skill" || { echo "missing in $f"; exit 1; }; done )'
echo; echo "code-index-guidance: $((n-fail))/$n passed"; [ "$fail" -eq 0 ]
