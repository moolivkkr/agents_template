#!/usr/bin/env bash
# code-index-guidance.test.sh — every session that reads code is told to ask the code index first: framework agents
# (operating contract), built-in agents (SubagentStart card), the main session (SessionStart hook, CLAUDE.md
# template) and the commands that trace code themselves. The commands named must exist in sdlc-graph.py.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$ROOT"
fail=0; n=0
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
ok "SessionStart: a project with no facts still gets the rule" '(cd "$W/p" && bash "$ROOT/.claude/hooks/inject-project-facts.sh") | names_all'
mkdir -p "$W/bare"
ok "SessionStart: silent where the index is not installed" '[ -z "$(cd "$W/bare" && bash "$ROOT/.claude/hooks/inject-project-facts.sh")" ]'
card() { (cd "$1" && printf '{"hook_event_name":"SubagentStart","agent_id":"a%s","agent_type":"%s","cwd":"."}' "$RANDOM" "$2" | python3 "$ROOT/.claude/hooks/agent-budget.py"); }
for t in general-purpose Explore Plan; do ok "SubagentStart: $t gets the rule" 'card "$W/p" '"$t"' | names_all'; done
ok "SubagentStart: a framework agent is not told twice" '! card "$W/p" code_reviewer_I | grep -q "CODE INDEX"'
ok "SubagentStart: nothing where the index is not installed" '! card "$W/bare" general-purpose | grep -q "CODE INDEX"'
ok "CLAUDE.md template carries the rule" 'names_all < .claude/templates/CLAUDE.md.template'
for c in diagnose:flow hotfix:impact review:consumers; do
  ok "/${c%%:*} uses ${c##*:}" 'grep -q "sdlc-graph.py '"${c##*:}"'\|sdlc-graph.py.*'"${c##*:}"'" .claude/commands/'"${c%%:*}"'.md'
done
for c in consumers impact flow; do ok "sdlc-graph.py has $c" 'python3 .claude/hooks/sdlc-graph.py '"$c"' --help >/dev/null'; done
ok "\`find\` stays off by default" '! grep -rn "sdlc-graph.py find" .claude/agents .claude/skills/core/agent-common.md'
echo; echo "code-index-guidance: $((n-fail))/$n passed"; [ "$fail" -eq 0 ]
