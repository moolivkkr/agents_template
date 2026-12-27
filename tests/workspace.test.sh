#!/usr/bin/env bash
# workspace.test.sh: scripts/workspace-setup.py (decides what each folder of a workspace needs) and scripts/workspace.py (one session in a
# main folder; each project's own hooks run). Throwaway folders with invented names; no model, no network.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"; T="$(cd "$(mktemp -d)" && pwd -P)"; trap 'rm -rf "${T:?}"' EXIT
python3 "$REPO/tests/lib/workspace_cases.py" "$REPO" "$T"
