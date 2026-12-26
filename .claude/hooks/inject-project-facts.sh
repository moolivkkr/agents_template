#!/usr/bin/env bash
# SessionStart hook — surfaces Tier 0 ground-truth facts AND Tier 0.5 active decisions into every
# new session. Part of the Shared Context Protocol (~/.claude/skills/core/shared-context-protocol.md).
# Safe by design: no-ops silently if the source files are absent or have no active entries.

set -euo pipefail

FACTS_FILE="docs/PROJECT_FACTS.md"
DECISIONS_FILE="docs/DECISIONS.md"

# Extract ACTIVE fact headings (a fact heading followed by "status: active").
active_facts=""
if [ -f "$FACTS_FILE" ]; then
  active_facts=$(awk '
    !c && /<!--/ { c=1 } c { if (/-->/) c=0; next }   # skip commented example blocks (phantom facts)
    /^### F-/ { title=$0; capture=1 }
    capture && /^- status: active/ { print title; capture=0 }
  ' "$FACTS_FILE")
fi

# Extract ACTIVE decision headings (a decision heading followed by "status: active").
active_decisions=""
if [ -f "$DECISIONS_FILE" ]; then
  active_decisions=$(awk '
    !c && /<!--/ { c=1 } c { if (/-->/) c=0; next }   # skip commented example blocks
    /^### D-/ { title=$0; capture=1 }
    capture && /^- status: active/ { print title; capture=0 }
  ' "$DECISIONS_FILE")
fi

# The code index, for the main session (agents get it from their operating contract). Printed whether or not there are facts.
if [ -f .claude/hooks/sdlc-graph.py ]; then
  cat <<'INDEX'
CODE INDEX — to learn who uses something, what a change reaches, or how a request flows, run
`python3 .claude/hooks/sdlc-graph.py <command>` before you grep or open files, then read only the lines it names:
  consumers <symbol | file | "METHOD /path" | table:NAME>   callers, importers, frontend callers, readers and writers ("a; b; c" for several)
  impact <symbol | file>                                    callers of callers, endpoints, tests to run
  flow <symbol | "METHOD /path">                            route → handler → service → repository → tables
`callers` are resolved; check `possible_callers` yourself. Search text for strings, config and comments, or if it fails.
DOCUMENTS (BRD, guidelines, plans, specs): in any command, before you open one, run
`python3 .claude/hooks/sdlc-graph.py brief --phase N --agents main_session` and Read the files it names: facts and decisions in full,
and the line range of every section of the rest. Open sections by line range, and look a topic up with
`python3 .claude/hooks/sdlc-graph.py find "<words>; <other words>"`. Agents you start get their own text: don't read documents for them.

INDEX
fi

# Nothing more to inject if both are empty.
[ -n "$active_facts" ] || [ -n "$active_decisions" ] || exit 0

# Emit as additionalContext for the session (stdout is injected by Claude Code SessionStart).
echo "GROUND TRUTH — active facts + settled decisions every action must honor. These override any"
echo "conflicting assumption. Read the source files for detail; if a task touches anything RETIRED,"
echo "superseded, or reversed here, stop and flag it."
echo ""

if [ -n "$active_facts" ]; then
  echo "## Facts (docs/PROJECT_FACTS.md) — Tier 0, immutable ground truth"
  echo "$active_facts"
  echo ""
fi

if [ -n "$active_decisions" ]; then
  echo "## Decisions (docs/DECISIONS.md) — Tier 0.5, settled calls with rationale"
  echo "$active_decisions"
  echo ""
fi

echo "(Add/change facts with /remember; decisions are recorded only via .claude/hooks/remember.sh decide"
echo " (ADR/debate agents do it; others propose, the parent records). Both reach every session and subagent.)"
