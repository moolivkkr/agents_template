#!/usr/bin/env bash
# new-project.sh — bootstrap a new project directory
# Usage: ./new-project.sh <project-name> [/path/to/parent] [--rule-board]
#
# Creates:
#   <project-name>/
#   ├── requirements/          ← drop your docs here
#   ├── requirements/IMPLEMENTATION_GUIDELINES.md  ← editable template
#   ├── docs/                  ← BRD + phase specs will go here
#   ├── agent_state/           ← phase gates, manifests, reports
#   └── .claude/
#       └── agents/generated/  ← /init will populate this

set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Optional --rule-board flag (anywhere in the args) adds the vertix rule board specialists.
WITH_RULE_BOARD=0; ARGS=()
for a in "$@"; do if [ "$a" = "--rule-board" ]; then WITH_RULE_BOARD=1; else ARGS+=("$a"); fi; done
PROJECT_NAME="${ARGS[0]:?Usage: $0 <project-name> [/path/to/parent] [--rule-board]}"
PARENT_DIR="${ARGS[1]:-$(pwd)}"
PROJECT_DIR="$PARENT_DIR/$PROJECT_NAME"

# Preflight before anything is created: the hooks and the sdlc-graph store need python3 >= 3.9 with sqlite3.
bash "$REPO_DIR/scripts/graph-preflight.sh" || { echo "new-project.sh: fix python3 (above) and re-run — nothing was created" >&2; exit 3; }

if [ -d "$PROJECT_DIR" ]; then
  echo "Note: $PROJECT_DIR already exists — continuing with scaffold"
else
  echo "Creating project: $PROJECT_DIR"
fi
echo

# Directory scaffold
mkdir -p "$PROJECT_DIR/requirements"
mkdir -p "$PROJECT_DIR/docs"
mkdir -p "$PROJECT_DIR/agent_state/phases"
mkdir -p "$PROJECT_DIR/agent_state/reconciliation"
mkdir -p "$PROJECT_DIR/.claude/agents/generated"
# Hooks + project settings (.claude/hooks, .claude/settings.json) are installed at the end by
# scripts/startup-project-update.sh — the same updater existing projects use.

# Rule board specialists (vertix security-rule boards) — only when asked for with --rule-board;
# the /rules-board* commands read these project-relative
if [ "$WITH_RULE_BOARD" = 1 ] && [ -d "$REPO_DIR/.claude/agents/rule_board" ]; then
  mkdir -p "$PROJECT_DIR/.claude/agents/rule_board"
  cp -R "$REPO_DIR/.claude/agents/rule_board/." "$PROJECT_DIR/.claude/agents/rule_board/"
  mkdir -p "$PROJECT_DIR/.claude/commands"
  cp "$REPO_DIR/.claude/commands-rule-board/"*.md "$PROJECT_DIR/.claude/commands/"
  RB_COUNT=$(find "$PROJECT_DIR/.claude/agents/rule_board" -name "*.md" | wc -l | tr -d ' ')
  echo "  Scaffolded $RB_COUNT rule board agents → .claude/agents/rule_board/"
fi

# IMPLEMENTATION_GUIDELINES template
cat > "$PROJECT_DIR/requirements/IMPLEMENTATION_GUIDELINES.md" << 'TMPL'
# Implementation Guidelines — DRAFT
# Fill in what you know. /init will ask about anything left blank or ambiguous.

## Tech Stack

### Frontend
- Framework:         (e.g. React 18, Vue 3, SvelteKit — or: none)
- State Management:  (e.g. Zustand, Pinia — or: n/a)
- Component Library: (e.g. shadcn/ui, MUI, Tailwind — or: none)

### Backend
- Language:    (e.g. Go 1.22, Python 3.12, TypeScript/Node 20)
- Framework:   (e.g. Gin, FastAPI, Express, NestJS)
- API Style:   (REST / GraphQL / gRPC)

### Data Layer
- Database:       (e.g. PostgreSQL 16, MongoDB 7, SQLite)
- ORM / Query:    (e.g. GORM, SQLAlchemy, Prisma, raw SQL)
- Migration Tool: (e.g. goose, Alembic, Flyway, prisma migrate)
- Cache:          (e.g. Redis — or: none)

### Auth
- Strategy: (e.g. JWT, session-based, OAuth2/OIDC)
- Library:  (e.g. Auth.js, Clerk, Passport.js — or: custom)

### Infrastructure
- Cloud / Platform: (e.g. AWS, GCP, Fly.io, self-hosted)
- Containers:       (e.g. Docker Compose for local + Kubernetes for prod)

## Local Dev
- How to start the stack: (e.g. docker compose up -d)
- How to verify it's healthy: (e.g. curl http://localhost:8080/health)

## CI/CD
- Platform: (e.g. GitHub Actions, GitLab CI)
- Required stages: lint → test → build → deploy

## Testing
- Unit:        (e.g. testify, pytest, vitest)
- Integration: (e.g. testify + real DB, pytest + testcontainers)
- E2E:         (e.g. Playwright, Cypress — or: none)
- Coverage target: 80%

## Notes / Constraints
(Any other technical constraints, naming conventions, or decisions already made)
TMPL

# git init
# git init + .gitignore (append, don't overwrite)
cd "$PROJECT_DIR"
if [ ! -d ".git" ]; then
  git init -q
fi
GITIGNORE_ENTRY=".claude/agents/generated/"
if [ -f ".gitignore" ]; then
  # Append only if not already present
  grep -qxF "$GITIGNORE_ENTRY" .gitignore || echo "$GITIGNORE_ENTRY" >> .gitignore
else
  echo "$GITIGNORE_ENTRY" > .gitignore
fi

# Framework hooks + manifest, settings.json (created, or merged into an existing one: the SessionStart facts
# injection, Stop verify-gate/autonomous-continue, PostToolUse, and env CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=2, the
# spawn-depth cap the debate protocol relies on; a value the project set is kept), agent_state/graph/ in
# .gitignore, and the initial sdlc-graph build. Paths in settings.json resolve via $CLAUDE_PROJECT_DIR.
UPD_RC=0
bash "$REPO_DIR/scripts/startup-project-update.sh" --project "$PWD" --source "$REPO_DIR/.claude/hooks" \
  --settings "$REPO_DIR/.claude/settings.json" || UPD_RC=$?
if [ "$UPD_RC" -ne 0 ] && [ "$UPD_RC" -ne 4 ]; then
  echo "new-project.sh: the project updater failed (exit $UPD_RC, see above)" >&2
  exit "$UPD_RC"
fi
echo

echo "✅ Project created: $PROJECT_DIR"
echo
echo "Next steps:"
echo "  1. Edit requirements/IMPLEMENTATION_GUIDELINES.md (or leave blank — /init will ask)"
echo "  2. Drop any specs, user stories, or pitch deck into requirements/"
echo "  3. cd $PROJECT_DIR"
echo "  4. Open Claude Code → /startup/init"
