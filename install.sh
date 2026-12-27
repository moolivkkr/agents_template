#!/usr/bin/env bash
# startup-agents installer
# Installs commands, core agents, templates, skill packs, and docs to ~/.claude/
# After install, /startup:<command> is available in any project.

set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ./install.sh --rule-board <project-dir> : install only the rule board (its commands and specialists) into one project.
if [ "${1:-}" = "--rule-board" ]; then
  PROJECT="${2:?Usage: $0 --rule-board <project-dir>}"
  [ -d "$PROJECT" ] || { echo "No such project directory: $PROJECT" >&2; exit 1; }
  mkdir -p "$PROJECT/.claude/agents/rule_board"
  rsync -a --include='*/' --include='*.md' --exclude='*' "$REPO_DIR/.claude/agents/rule_board/" "$PROJECT/.claude/agents/rule_board/"
  mkdir -p "$PROJECT/.claude/commands"
  cp "$REPO_DIR/.claude/commands-rule-board/"*.md "$PROJECT/.claude/commands/"
  echo "✅ $(find "$PROJECT/.claude/agents/rule_board" -name '*.md' | wc -l | tr -d ' ') rule board agents installed → $PROJECT/.claude/agents/rule_board/"
  echo "✅ $(ls "$REPO_DIR/.claude/commands-rule-board/"*.md | wc -l | tr -d ' ') rule board commands installed → $PROJECT/.claude/commands/ (/rules-board, /rules-plugin, …)"
  exit 0
fi
# ./install.sh --guard : install only the user-level permission guard (docs/PERMISSIONS_GUIDE.md).
# Copies files; never writes the policy. With --settings it also merges ~/.claude/settings.json (human-run; see below).
if [ "${1:-}" = "--guard" ]; then
  HOOKS="$HOME/.claude/hooks"; SHIMS="$HOOKS/sdlc-guard-shims"
  mkdir -p "$SHIMS"
  install -m 755 "$REPO_DIR/.claude/guard/sdlc-guard.sh"     "$HOOKS/sdlc-guard.sh"
  install -m 755 "$REPO_DIR/.claude/guard/sdlc-guard-env.sh" "$HOOKS/sdlc-guard-env.sh"
  install -m 755 "$REPO_DIR/.claude/guard/make-policy.py"    "$HOOKS/sdlc-guard-make-policy.py"
  install -m 755 "$REPO_DIR/.claude/guard/vet-package.py"    "$HOOKS/vet-package.py"      # secure-coding §5: vet new dependencies
  install -m 755 "$REPO_DIR/.claude/guard/shims/kubectl"     "$SHIMS/kubectl"
  for t in helm limactl aws crane; do ln -sf kubectl "$SHIMS/$t"; done   # aws/crane: EKS + ECR are human/CI only
  echo "✅ sdlc-guard installed → $HOOKS/ (hook, env hook, policy generator, shims)"
  [ -f "$HOME/.config/sdlc-guard/policy.json" ] \
    && echo "   policy: $HOME/.config/sdlc-guard/policy.json" \
    || echo "   ⚠ no policy yet: cluster commands are denied until you run sdlc-guard-make-policy.py (see docs/PERMISSIONS_GUIDE.md)"
  # ./install.sh --guard --settings [github-owner] : also merge the permission model into ~/.claude/settings.json
  # (apply-user-settings.py; it backs the file up first). The owner defaults to the one in this repo's origin URL.
  if [ "${2:-}" = "--settings" ]; then
    OWNER="${3:-$(git -C "$REPO_DIR" remote get-url origin 2>/dev/null | sed -E 's#^.*github\.com[:/]([^/]+)/.*$#\1#')}"
    [ -n "$OWNER" ] || { echo "   ⚠ no GitHub owner: ./install.sh --guard --settings <owner>"; exit 1; }
    python3 "$REPO_DIR/.claude/guard/apply-user-settings.py" --github "$OWNER" || exit 1
    echo "   settings merged for github owner '$OWNER' — start a NEW Claude Code session (settings load at start)"
  fi
  exit 0
fi
# ./install.sh --project <dir> [updater flags] : the normal install below, then bring <dir> up to date from the
# freshly staged copy (hooks, settings merge, .gitignore, sdlc-graph build). Same as running
# ~/.claude/scripts/startup/startup-project-update.sh --project <dir> after an install. See docs/SDLC_GRAPH.md.
UPDATE_PROJECT=""; UPDATE_ARGS=()
if [ "${1:-}" = "--project" ]; then
  UPDATE_PROJECT="${2:?Usage: $0 --project <project-dir> [--dry-run] [--force] [--no-build] [--graph-interactive on|off]}"
  [ -d "$UPDATE_PROJECT" ] || { echo "No such project directory: $UPDATE_PROJECT" >&2; exit 1; }
  shift 2; UPDATE_ARGS=("$@")
fi
CLAUDE_DIR="$HOME/.claude"
DEST_COMMANDS="$CLAUDE_DIR/commands/startup"
DEST_AGENTS_CORE="$CLAUDE_DIR/agents"
DEST_AGENTS_DOCS="$CLAUDE_DIR/agents"
DEST_TEMPLATES="$CLAUDE_DIR/agents/templates"
DEST_SKILLS="$CLAUDE_DIR/skills"

echo "startup-agents installer"
echo "========================"
echo "Source: $REPO_DIR"
echo "Target: $CLAUDE_DIR"
echo

# ── Preflight: python3 + sqlite3 (+ FTS5) for the hooks and the sdlc-graph store ──
# Warn, don't stop: nothing install.sh copies needs python3, and a half-finished install is worse than a complete
# one with a loud warning. Without a usable python3 the graph commands report GRAPH UNAVAILABLE (agents fall back)
# and verify-gate.sh check (h) blocks phase gates, which says what to fix. Project setup (new-project.sh,
# startup-project-update.sh) stops on a FAIL instead.
PREFLIGHT_ERR="$(mktemp)"; GRAPH_OK=0
GRAPH_LINE="$(bash "$REPO_DIR/scripts/graph-preflight.sh" 2>"$PREFLIGHT_ERR")" || GRAPH_OK=$?
echo "$GRAPH_LINE"
if [ "$GRAPH_OK" -ne 0 ]; then
  cat "$PREFLIGHT_ERR" >&2
  echo "  ⚠⚠ WARNING: sdlc-graph is UNAVAILABLE and /develop phase gates will BLOCK until python3 is fixed (installing anyway)" >&2
elif grep -q '^graph preflight: WARN' <<<"$GRAPH_LINE"; then
  cat "$PREFLIGHT_ERR" >&2
fi
rm -f "$PREFLIGHT_ERR"
echo
# ── Capability check: which tool each feature needs (informational; never fails the install) ──
bash "$REPO_DIR/scripts/capability-check.sh" || true
echo

# ── Commands ─────────────────────────────────────────────────────────────────
echo "Installing commands → $DEST_COMMANDS/"
mkdir -p "$DEST_COMMANDS"
cp "$REPO_DIR/.claude/commands/"*.md "$DEST_COMMANDS/"
CMD_COUNT=$(ls "$REPO_DIR/.claude/commands/"*.md | wc -l | tr -d ' ')
echo "  ✅ $CMD_COUNT commands installed"
# Earlier versions installed the rule board commands here too. Now they go only to projects that ask (--rule-board).
# Remove a copy only when it is one this repository shipped; keep one that was edited.
for f in "$REPO_DIR/.claude/commands-rule-board/"*.md; do
  n="$(basename "$f")"; old="$DEST_COMMANDS/$n"; [ -f "$old" ] || continue
  h="$(git -C "$REPO_DIR" hash-object "$old" 2>/dev/null || true)"
  if cmp -s "$f" "$old" || { [ -n "$h" ] && git -C "$REPO_DIR" log --all --format= --raw --no-abbrev -- ".claude/commands/$n" 2>/dev/null | grep -q "$h"; }; then
    rm -f "$old"; echo "  removed $n (rule board commands are per project now)"
  else echo "  ⚠ kept $old: it was edited, so it still loads in every session"; fi
done

# ── Core agents ───────────────────────────────────────────────────────────────
echo "Installing core agents → $DEST_AGENTS_CORE/"
mkdir -p "$DEST_AGENTS_CORE"
cp "$REPO_DIR/.claude/agents/core/"*.md "$DEST_AGENTS_CORE/"
AGENT_COUNT=$(ls "$REPO_DIR/.claude/agents/core/"*.md | wc -l | tr -d ' ')
echo "  ✅ $AGENT_COUNT core agents installed"

# ── Agent documentation ───────────────────────────────────────────────────────
echo "Installing agent docs → $DEST_AGENTS_DOCS/"
if ls "$REPO_DIR/.claude/agents/"*.md &>/dev/null; then
  cp "$REPO_DIR/.claude/agents/"*.md "$DEST_AGENTS_DOCS/"
  DOC_COUNT=$(ls "$REPO_DIR/.claude/agents/"*.md | wc -l | tr -d ' ')
  echo "  ✅ $DOC_COUNT agent docs installed (AGENT_SCHEMA.md, INVENTORY.md)"
fi

# ── Contract sync script (keeps reference-packs + operating-contract blocks current) ──
cp "$REPO_DIR/.claude/agents/_sync-contract.sh" "$DEST_AGENTS_CORE/_sync-contract.sh"
chmod +x "$DEST_AGENTS_CORE/_sync-contract.sh"
echo "  ✅ _sync-contract.sh installed"
for h in _sync-deps.py _add-packs.py; do
  cp "$REPO_DIR/.claude/agents/$h" "$DEST_AGENTS_CORE/$h" && chmod +x "$DEST_AGENTS_CORE/$h"
done
echo "  ✅ _sync-deps.py + _add-packs.py installed (dependency-graph maintenance)"
# ── Hooks (copied into each project by new-project.sh / /autonomous Step 0; settings reference $CLAUDE_PROJECT_DIR/.claude/hooks) ──
mkdir -p "$CLAUDE_DIR/hooks/startup"
cp "$REPO_DIR/.claude/hooks/"*.sh "$REPO_DIR/.claude/hooks/"*.py "$REPO_DIR/.claude/hooks/"*.mjs "$CLAUDE_DIR/hooks/startup/" && chmod +x "$CLAUDE_DIR/hooks/startup/"*.sh "$CLAUDE_DIR/hooks/startup/"*.py
install -m 755 "$REPO_DIR/.claude/guard/vet-package.py" "$CLAUDE_DIR/hooks/vet-package.py"   # agents call ~/.claude/hooks/vet-package.py
cp "$REPO_DIR/.claude/settings.json" "$CLAUDE_DIR/hooks/startup/project-settings.json"
# The manifest of framework-owned hooks (sha256 now + every version git history shipped) lets the project updater
# refresh a stale copy and refuse to overwrite one that was edited in the project.
rm -f "$CLAUDE_DIR/hooks/startup/.framework-manifest.json"
if [ "$GRAPH_OK" -eq 0 ]; then
  python3 "$REPO_DIR/scripts/startup-project-update.py" manifest --hooks-dir "$REPO_DIR/.claude/hooks" --repo "$REPO_DIR" \
    --out "$CLAUDE_DIR/hooks/startup/.framework-manifest.json" | sed 's/^/  ✅ hooks /' \
    || echo "  ⚠ hook manifest not written: the project updater will treat only the current hooks as known versions"
fi
echo "  ✅ hooks staged in $CLAUDE_DIR/hooks/startup/ (project copies made by new-project.sh / /autonomous / startup-project-update.sh)"
# ── Scripts run from a project directory (one shared copy; they act on $PWD or --project) ──
mkdir -p "$CLAUDE_DIR/scripts/startup"
install -m 755 "$REPO_DIR/scripts/startup-autonomous-run.sh" "$CLAUDE_DIR/scripts/startup/startup-autonomous-run.sh"
echo "  ✅ unattended /autonomous supervisor → $CLAUDE_DIR/scripts/startup/startup-autonomous-run.sh (docs/AUTONOMOUS_GUIDE.md §10)"
for f in startup-project-update.sh startup-project-update.py graph-preflight.sh capability-check.sh index-usage.py workspace.py workspace-setup.py; do
  install -m 755 "$REPO_DIR/scripts/$f" "$CLAUDE_DIR/scripts/startup/$f"
done
echo "  ✅ project updater → $CLAUDE_DIR/scripts/startup/startup-project-update.sh --project <dir> [--dry-run] (docs/SDLC_GRAPH.md)"

# ── Agent templates (for agent_factory to generate project-specific agents) ──
echo "Installing agent templates → $DEST_TEMPLATES/"
mkdir -p "$DEST_TEMPLATES"
# Install from both generated/ and templates/ directories
# Templates use .tmpl (not .md) so Claude Code never loads an unfilled template as a live agent.
# Remove copies left by older installs under the old .tmpl.md name.
rm -f "$DEST_TEMPLATES/"*.tmpl.md
cp "$REPO_DIR/.claude/agents/templates/"*.tmpl "$DEST_TEMPLATES/" 2>/dev/null || true
TMPL_COUNT=$(ls "$DEST_TEMPLATES/"*.tmpl 2>/dev/null | wc -l | tr -d ' ')
echo "  ✅ $TMPL_COUNT agent templates installed"

# ── Rule board specialists (EDR/SIEM/CSPM/DSPM/KSPM/NSPM/AI-security) ─────────
# The rule board is project-specific (security-rule reviews). Its /rules-* commands (.claude/commands-rule-board/)
# read .claude/agents/rule_board/ project-relative, so both are installed into a project
# with `./install.sh --rule-board <project-dir>`, never into ~/.claude - installing them globally
# would load 49 unrelated agents into every session.
echo "Rule board commands and specialists: not installed globally (project-specific)."
echo "  To add them to a project: ./install.sh --rule-board <project-dir>"

# ── Project templates (CLAUDE.md template for /init) ─────────────────────────
echo "Installing project templates → $CLAUDE_DIR/templates/"
mkdir -p "$CLAUDE_DIR/templates"
if ls "$REPO_DIR/.claude/templates/"*.template &>/dev/null; then
  cp "$REPO_DIR/.claude/templates/"*.template "$CLAUDE_DIR/templates/"
  # k8s lab cluster + per-project deploy layer (deployment_agent runs templates/k8s/app/instantiate.sh)
  rsync -a --delete --exclude '__pycache__' "$REPO_DIR/.claude/templates/k8s/" "$CLAUDE_DIR/templates/k8s/"
  PROJ_TMPL_COUNT=$(ls "$REPO_DIR/.claude/templates/"*.template | wc -l | tr -d ' ')
  echo "  ✅ $PROJ_TMPL_COUNT project templates installed"
fi

# ── Skill packs (recursive — preserves subdirectory structure) ────────────────
echo "Installing skill packs → $DEST_SKILLS/"
mkdir -p "$DEST_SKILLS"
# Use rsync if available for clean recursive copy, otherwise cp -r
if command -v rsync &>/dev/null; then
  rsync -a --include='*/' --include='*.md' --exclude='*' "$REPO_DIR/.claude/skills/" "$DEST_SKILLS/"
else
  cp -r "$REPO_DIR/.claude/skills/"* "$DEST_SKILLS/"
fi
SKILL_COUNT=$(find "$REPO_DIR/.claude/skills" -name "*.md" | wc -l | tr -d ' ')
echo "  ✅ $SKILL_COUNT skill packs installed"

# ── Breakdown by category ────────────────────────────────────────────────────
echo "     Skill pack breakdown:"
for dir in "$REPO_DIR/.claude/skills"/*/; do
  if [ -d "$dir" ]; then
    category=$(basename "$dir")
    count=$(find "$dir" -name "*.md" | wc -l | tr -d ' ')
    echo "       $category: $count"
  fi
done

# ── settings.json (merge, don't overwrite) ────────────────────────────────────
SETTINGS_SRC="$REPO_DIR/.claude/settings.json"
SETTINGS_DEST="$CLAUDE_DIR/settings.json"
if [ ! -f "$SETTINGS_DEST" ]; then
  cp "$SETTINGS_SRC" "$SETTINGS_DEST"
  echo "  ✅ settings.json created"
else
  cp "$SETTINGS_DEST" "$SETTINGS_DEST.bak"
  echo "  ⚠  settings.json already exists — backed up to settings.json.bak"
  if command -v diff &>/dev/null; then
    DIFF_OUTPUT=$(diff "$SETTINGS_DEST" "$SETTINGS_SRC" 2>/dev/null || true)
    if [ -n "$DIFF_OUTPUT" ]; then
      echo "     Changes in new version:"
      echo "$DIFF_OUTPUT" | head -20
      echo "     Full diff: diff $SETTINGS_DEST $SETTINGS_SRC"
      echo "     To accept new version: cp $SETTINGS_SRC $SETTINGS_DEST"
    else
      echo "     No differences found — already up to date"
    fi
  else
    echo "     Compare: $SETTINGS_SRC vs $SETTINGS_DEST"
  fi
fi

# ── Verify critical files ─────────────────────────────────────────────────────
echo "Verifying critical test enforcement files..."
CRITICAL_FILES=(
  "$DEST_SKILLS/testing/test-case-traceability.md"
  "$DEST_SKILLS/testing/test-case-generation.md"
  "$DEST_AGENTS_CORE/spec_test_reconciler.md"
  "$DEST_AGENTS_CORE/acceptance_test_agent.md"
  "$DEST_AGENTS_CORE/pipeline_completeness_agent.md"
  "$DEST_AGENTS_CORE/e2e_orchestrator.md"
  "$DEST_COMMANDS/develop-orchestrator.md"
)
MISSING=0
for f in "${CRITICAL_FILES[@]}"; do
  if [ ! -f "$f" ]; then
    echo "  ⚠ MISSING: $f"
    MISSING=$((MISSING + 1))
  fi
done
if [ "$MISSING" -eq 0 ]; then
  echo "  ✅ All critical test enforcement files present"
else
  echo "  ⚠ $MISSING critical file(s) missing — test enforcement may not work correctly"
fi

echo
echo "════════════════════════════════════════════════════════════"
echo "✅ Installation complete"
echo
echo "  $CMD_COUNT commands | $AGENT_COUNT agents | $TMPL_COUNT templates | $SKILL_COUNT skill packs"
if [ "$GRAPH_OK" -eq 0 ]; then
  echo "  sdlc-graph: enabled (${GRAPH_LINE#graph preflight: })"
else
  echo "  sdlc-graph: ⚠ UNAVAILABLE (${GRAPH_LINE#graph preflight: }) — see docs/SDLC_GRAPH.md § Troubleshooting"
fi
echo "  Existing projects: ~/.claude/scripts/startup/startup-project-update.sh --project <dir>   (add --dry-run to preview)"
echo "  Several folders:   ~/.claude/scripts/startup/workspace-setup.py <x.code-workspace | folder>   (shows what each folder needs; docs/WORKSPACES.md)"
echo "  Tools per feature: ~/.claude/scripts/startup/capability-check.sh   (printed above; README § Prerequisites)"
echo
echo "════════════════════════════════════════════════════════════"
echo
echo "Getting started:"
echo "  1. cd <your-new-project>"
echo "  2. mkdir requirements"
echo "  3. Copy your specs, user stories, or pitch deck into requirements/"
echo "  4. Optionally add requirements/IMPLEMENTATION_GUIDELINES.md"
echo "  5. Open Claude Code and run: /startup:init   (or /startup:autonomous for the full pipeline)"
echo
echo "Commands (/startup:<command>):"
echo "  ┌─────────────────┬────────────────────────────────────────────────┐"
echo "  │ Pipeline         │                                                │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ product-workflows│ Product workflow intelligence (docs+video+API) │"
echo "  │ research         │ Deep market & product research                 │"
echo "  │ init             │ Create BRD + IMPL_GUIDELINES, generate agents  │"
echo "  │ map              │ Codebase knowledge base (4 focus areas)        │"
echo "  │ discuss          │ Surface assumptions + decisions before /plan   │"
echo "  │ plan             │ Generate phase specs + goal verification       │"
echo "  │ design           │ UI/mobile design contract + design gate        │"
echo "  │ direct           │ Small low-risk phase: build + one review       │"
echo "  │ develop          │ Implement + test + review + gate               │"
echo "  │ deploy           │ local | dev/qa (lab k8s) | staging/prod (EKS)  │"
echo "  │ autonomous       │ Full pipeline end-to-end (one checkpoint)      │"
echo "  │ accept           │ Global acceptance + release notes              │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ Session/Workflow │                                                │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ pause            │ Save session state for later resumption        │"
echo "  │ resume           │ Restore paused session and continue            │"
echo "  │ workstream       │ Manage parallel workstreams (create/merge)     │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ Standalone       │                                                │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ test             │ Run tests standalone                           │"
echo "  │ review           │ Code review on current changes                 │"
echo "  │ optimize         │ Dead code removal + performance                │"
echo "  │ benchmark        │ Performance tracking + regression detection    │"
echo "  │ status           │ Show phase progress                            │"
echo "  │ recon            │ Reconcile requirements↔BRD↔specs↔code↔tests    │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ Design & Demo    │                                                │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ stitch           │ Google Stitch: import/request/sync-back/...    │"
echo "  │ ui-audit         │ Built pages vs design standards + Stitch       │"
echo "  │ demo             │ Write + rehearse a stakeholder demo            │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ Issue Resolution │                                                │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ hotfix           │ Fast-track bug fix (scoped test + review)      │"
echo "  │ diagnose         │ Trace symptom to root cause                    │"
echo "  │ rollback         │ Roll back deployment to previous state         │"
echo "  │ reset-phase      │ Reset a phase for re-development               │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ Diagnostics      │                                                │"
echo "  ├─────────────────┼────────────────────────────────────────────────┤"
echo "  │ health           │ Pipeline state diagnosis + auto-repair         │"
echo "  │ forensics        │ Post-mortem for failed pipeline runs           │"
echo "  └─────────────────┴────────────────────────────────────────────────┘"
echo

if [ -n "$UPDATE_PROJECT" ]; then
  echo "Updating project $UPDATE_PROJECT"
  RC=0; bash "$CLAUDE_DIR/scripts/startup/startup-project-update.sh" --project "$UPDATE_PROJECT" ${UPDATE_ARGS[@]+"${UPDATE_ARGS[@]}"} || RC=$?
  exit "$RC"
fi
