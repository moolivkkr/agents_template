#!/usr/bin/env bash
# run-all.sh — run every framework enforcement test. Wire into CI / pre-commit so a change that
# weakens the deterministic guarantees (verify-gate.sh, remember.sh, inject-project-facts.sh) fails
# the build instead of silently passing a bad gate. Exit 0 = all green.
# Suites are independent (each works in its own temp folder), so they run in parallel: JOBS=N (default: half
# the cores, 6 to 14; JOBS=1 = one at a time). Output is printed per suite, in name order.
set -uo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="$(mktemp -d "${TMPDIR:-/tmp}/run-all.XXXXXX")"; trap 'rm -rf "$OUT"' EXIT
export OUT
CORES="$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 12)"; HALF=$(( CORES / 2 )); HALF=$(( HALF < 6 ? 6 : HALF > 14 ? 14 : HALF ))
printf '%s\0' "$DIR"/*.test.sh | xargs -0 -n1 -P "${JOBS:-$HALF}" bash -c \
  'n="$(basename "$1")"; s=$SECONDS; bash "$1" > "$OUT/$n.log" 2>&1 < /dev/null; echo $? > "$OUT/$n.rc"; echo "$((SECONDS-s))s $n" >> "$OUT/times"' _
RC=0; FAILED=()
for t in "$DIR"/*.test.sh; do
  n="$(basename "$t")"
  echo "▶ $n"; cat "$OUT/$n.log" 2>/dev/null; echo ""
  [ "$(cat "$OUT/$n.rc" 2>/dev/null)" = "0" ] || { RC=1; FAILED+=("$n"); }     # no .rc file = it never finished
done
echo "slowest: $(sort -rn "$OUT/times" | head -4 | paste -sd, -)"
[ "$RC" -eq 0 ] && echo "ALL TESTS PASSED" || echo "SOME TESTS FAILED: ${FAILED[*]}"
exit "$RC"
