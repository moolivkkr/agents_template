#!/usr/bin/env bash
# manifest-write-check.sh — PostToolUse hook: re-verify a phase gate whenever a phase manifest is
# written. Handles the Write/Edit tools (tool_input.file_path) AND Bash (tool_input.command), because
# the canonical manifest write is `jq … > manifest.json.tmp && mv …` — a Bash `mv` that a
# Write|Edit-only matcher never saw (review 2026-09-30, B4). Only acts when the manifest claims a
# passed gate, so ordinary manifest edits during a phase stay quiet.
#
# Bash is judged by what changed, not by what the command mentions: a command that only reads a manifest used
# to run the whole gate, and a write through "${PHASE}" was missed. So for Bash every phase manifest is a
# candidate, and one is verified only if its content differs from the last verified content. The Stop hook
# (verify-gate.sh) stays the backstop.
set -uo pipefail
INPUT="$(cat 2>/dev/null || true)"
command -v jq >/dev/null 2>&1 || exit 0
DIR="${CLAUDE_PROJECT_DIR:-$(printf '%s' "$INPUT" | jq -r '.cwd // empty')}"; DIR="${DIR:-$PWD}"
file="$(printf '%s' "$INPUT" | jq -r '.tool_input.file_path // empty')"
cmd="$(printf '%s' "$INPUT" | jq -r '.tool_input.command // empty')"
STATE="$DIR/agent_state/graph/manifest-check"        # agent_state/graph/ is git-ignored in every project

claims_pass() {
  [ "$(jq -r 'try (.gate.passed) catch false' "$1/manifest.json" 2>/dev/null)" = "true" ] || [ -f "$1/gate.passed" ]
}
hash_of() { git hash-object --no-filters "$1" 2>/dev/null || cksum < "$1"; }

phases=()
if [ -n "$file" ]; then
  p="$(printf '%s' "$file" | grep -Eo 'agent_state/phases/[0-9]+/manifest\.json$' | grep -Eo '[0-9]+' | head -1)"
  [ -n "$p" ] && phases=("$p")
elif [[ "$cmd" == *manifest.json* ]]; then
  for m in "$DIR"/agent_state/phases/*/manifest.json; do
    [ -f "$m" ] || continue
    p="$(basename "$(dirname "$m")")"; [[ "$p" =~ ^[0-9]+$ ]] || continue
    if [ -f "$STATE-$p" ]; then
      [ "$(cat "$STATE-$p")" = "$(hash_of "$m")" ] && continue
    elif [ -z "$(find "$m" -mmin -120 2>/dev/null)" ]; then
      continue                                       # never verified here, and not written recently: a read
    fi
    phases+=("$p")
  done
fi

RC=0
for p in ${phases[@]+"${phases[@]}"}; do
  D="$DIR/agent_state/phases/$p"
  [ -f "$D/manifest.json" ] && claims_pass "$D" || continue
  h="$(hash_of "$D/manifest.json")"
  if "$DIR/.claude/hooks/verify-gate.sh" "$p"; then
    mkdir -p "$(dirname "$STATE")" && printf '%s\n' "$h" > "$STATE-$p"
  else
    RC=$?                                            # not recorded, so the next command checks it again
  fi
done
exit "$RC"
