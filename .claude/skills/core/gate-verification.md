---
skill: gate-verification
description: Evidence-based, graded, cross-checked phase gate — the checklist and proof requirements that let a phase pass
version: "1.0"
tags:
  - gate
  - verification
  - evidence
  - quality
  - core
---

# Gate Verification Protocol — Evidence-Based, Graded, Cross-Checked

Phase gates historically checked "does the report file exist and mention a non-zero test
count?" That is **binary and trusts the subagent's self-report**. A subagent can write
`unit_tests.md` claiming "42 passing" without the tests existing. This protocol replaces the
binary check with three hardening layers, adapted from Metaswarm (never trust subagent
self-reports; re-verify with file:line + a different model) and ruflo's graded truth-score.

Used by: develop-orchestrator Wave 6, `/accept`, `/review`.

---

## Layer 1 — Independent re-verification with file:line evidence

The **parent/orchestrator** (not the agent being verified) independently confirms each claimed
done-item against the actual repository. Every gate item must resolve to a **file:line citation
or a re-run command output** — never the subagent's word.

Reuse the Evidence Grading Protocol (`backend_audit_agent.md`):

| Grade | Accept for gate? | Requirement |
|-------|------------------|-------------|
| **Confirmed** | ✅ | Parent observed it directly: `grep`/`test`/re-ran the command with file:line |
| **Deduced** | ⚠️ only with a logged chain | Logical chain from confirmed evidence, chain written to the gate report |
| **Hypothesized** | ❌ | Not acceptable to pass a gate — must be upgraded to Confirmed first |

Concrete re-verifications the parent runs itself (do not delegate):
```bash
# Tests actually run — the project's own command, exit code kept (a bare `| tee` would report tee's 0).
# No test:unit row (or no file) is a failure: jq -r would print "null" or nothing, and `bash -c ""` exits 0.
CMD="$(jq -er '.commands["test:unit"] // empty' agent_state/config/verify-commands.json)" \
  || { echo "⛔ no test:unit row in agent_state/config/verify-commands.json"; exit 1; }
PHASE="${PHASE:?}" bash -o pipefail -c "$CMD" 2>&1 | tee /tmp/gate_unit.log; RC=${PIPESTATUS[0]}; echo "exit=$RC"
# TC coverage the deterministic way (names of tests that ran and passed; not grep): the one TC gate, the same
# command verify-gate.sh (h) runs. A missing base_sha stops here (the weakening check needs it).
BASE="$(cat "agent_state/phases/${PHASE}/base_sha" 2>/dev/null)"
[ -n "$BASE" ] || { echo "⛔ no base_sha for phase ${PHASE}"; exit 1; }
R="agent_state/phases/${PHASE}/reports"; RESULTS=()
for s in test_results e2e_results mobile_e2e_results acceptance_report performance_results system_test_results; do
  if [ -f "$R/$s.json" ]; then RESULTS+=("$R/$s.json"); fi
done
[ ${#RESULTS[@]} -gt 0 ] || { echo "⛔ no runner sidecars in $R (results mode is required here)"; exit 1; }
python3 .claude/hooks/sdlc-graph.py gate --phase "${PHASE}" --tc-only --results ${RESULTS[@]+"${RESULTS[@]}"} --diff-base "$BASE" \
  --out /tmp/gate_tc.json; RC=$?
# Exit 0 may carry WARNING: lines (D-002: malformed / range-defined IDs not yet enforced by
# agent_state/config/gate-policy.json): Confirmed, with the warnings listed — never dropped, never blocking.
# Exit 4 = graph unavailable only: tc-inventory.py has the same rules minus the range/malformed checks, so its
# PASS is not a gate PASS — record "graph unavailable" and let verify-gate.sh (h) decide.
[ "$RC" -eq 4 ] && python3 .claude/hooks/tc-inventory.py --phase "${PHASE}" --results ${RESULTS[@]+"${RESULTS[@]}"} \
  --diff-base "$BASE" --out /tmp/gate_tc.json
# No suppression added to force a pass (tc-inventory's weakening list covers skip/only/removed asserts)
git diff -U0 "$BASE"..HEAD | grep -E '^\+.*(//[[:space:]]*nolint|@ts-ignore|eslint-disable)' && echo "⚠ suppression added"
```

If a claimed item cannot be Confirmed by the parent's own command, the gate **blocks** — the
subagent's report is treated as unproven.

---

## Layer 2 — Graded quality score (replaces binary pass/fail)

Compute a numeric `gate_score ∈ [0,1]` instead of a single boolean. The gate passes only at or
above threshold. This surfaces "technically passing but weak" phases that a binary gate hides.

Default weighted rubric (tune per project in `sdlc-config.json`):

| Dimension | Weight | Scored from |
|-----------|--------|-------------|
| Tests present & green (all tiers, real re-run) | 0.30 | Layer 1 re-run exit codes |
| TC-* coverage (implemented / specified, HIGH+MED) | 0.20 | spec_test_reconciler |
| Coverage % vs target | 0.15 | coverage tool output |
| Review findings resolved (no open HIGH) | 0.15 | code_review + security_review |
| Acceptance use cases passed | 0.15 | acceptance_report.md |
| No suppression/stub/TODO introduced | 0.05 | code_quality_verifier |

```text
gate_score = Σ (dimension_score × weight)
PASS if gate_score ≥ 0.90 AND no dimension with weight ≥ 0.15 scored 0
       AND no hard failure (below)
```

The second clause prevents a high aggregate from masking a fully failed critical dimension, for
example zero acceptance tests.

**Hard failures cap the score at 0, whatever the weights say.** Before the board review, one failing
acceptance case out of eight still scored 0.98 and passed (TEST-05). The weights grade *quality among
passing phases*. They never trade a failure for points elsewhere. The hard failures are:
- any failed or flaky test in any tier;
- any HIGH/MEDIUM acceptance case that is FAIL, BLOCKED or UNTESTED;
- any HIGH/MEDIUM TC ID missing or failing in `tc-inventory`;
- any open BLOCKING review finding;
- a deploy that isn't HEALTHY;
- stale evidence.

`verify-gate.sh` enforces the same list deterministically, so Layer 2 can only ever be *stricter*. Write `gate_score` + the per-dimension breakdown into
`agent_state/phases/${PHASE}/reports/gate_score.md`.

---

## Layer 3 — Adversarial cross-model verification (high-stakes items)

For the highest-risk claims (security-critical code, tenant isolation, "the bug is fixed"),
run the verification on a **different model** than the one that produced the work — a model
verifying its own output shares its blind spots. Product code is written on Opus, so `claim_verifier` runs on Fable
(see `model-routing.md`), in a fresh context that did not produce the work. It is prompted to **refute**:

```text
"Try to prove this claim is FALSE. Find one counterexample, one uncovered path, or one file:line
that contradicts it. Default to REFUTED if you cannot positively confirm."
```

**State each claim as a requirement the product must meet** ("a user of tenant A can't read tenant B's orders, FR-012"),
never as "our list of known limits is complete". A list like that can always be refuted with one more example, and in a
measured build it was, twice, for 20 minutes of new commits and full re-runs.

**Copy the claim's limits word for word from the requirement or decision it cites**: sizes, ranges, browsers, amounts,
roles. Open the source line and quote it with its ID; don't write limits from memory or round them. In a measured build the
requirement said 360 px and the claim said 320 px, so a fault outside the requirement cost a second fix round (about $12).
If the source gives no limit, say so in the claim instead of inventing one. Sort each counterexample:
- **It breaks a requirement, a security property or a settled decision's rule** → REFUTED. It blocks, as before.
- **It breaks none of them** → the claim stands. Collect these and record them once, as known limits, after the gate
  passes. They change no code, so they re-run nothing. If you can't say which it is, treat it as REFUTED.

**One verifier per claim, all at the same time, and early.** In two measured builds one verifier worked through five unrelated
claims in a row, last of all: 15 and 19 minutes, of which 1 was commands. What it found then cost a second fix round.
1. **Write the claims** when batch 1 is about to start, in `agent_state/phases/${PHASE}/claims.json`:
   `{"claims": [{"id": "C1", "claim": "<word for word>", "source": "docs/BRD.md:101", "files": ["src/engine/"], "security": false}]}`.
   `files` names every folder or file the claim depends on, including what those files import; leave it out if you aren't sure.
   Security, privacy and tenant-isolation claims get `"security": true`. Split a claim that covers two unrelated things.
2. **First check, with batch 1:** one `claim_verifier` per claim in the same message. A refuted claim goes into the one fix round.
   A fix that needs a decision goes to a debate then, not at the gate.
3. **Final check, with Wave 5v:** `python3 .claude/hooks/phase-order.py claims --phase ${PHASE}` lists what must be checked again:
   every refuted claim, every claim whose text changed, and every claim with a changed file it depends on (for a security claim: any
   product file). Start those verifiers in one message, after the last fix is committed and deployed. A claim that is listed as CURRENT was checked on the
   same code, so its verdict holds.
4. A claim about a fix ("the bug is fixed") is added when the fix is made, and is checked in step 3.

`verify-gate.sh` (i) blocks while any claim is open or refuted. Never edit a verdict file yourself.

Majority-refute → the item fails regardless of the gate_score. Reserve Layer 3 for items where
a false pass is expensive; running it on everything is wasteful.

---

## Output

Write `agent_state/phases/${PHASE}/reports/gate_score.md`:
```markdown
# Gate Verification — Phase ${PHASE}
- gate_score: 0.93  (threshold 0.90) → PASS
- Layer 1 (evidence): 12/12 items Confirmed by parent re-run
- Layer 2 (graded): [per-dimension table]
- Layer 3 (cross-model): 4 claims, each checked by its own claim_verifier (Fable), none refuted; C2 checked again after the fix round
- Blocking issues: none
```
A gate may write `gate.passed` ONLY when Layer 1 has zero unproven items, `gate_score ≥ threshold`,
and no Layer 3 item was refuted.

> Config blocks checked 2026-09-30 (`bash tests/archetype-compile/config-packs/run.sh --live`): 1 bash block: bash -n (macOS bash 3.2.57) + shellcheck 0.11.0; 1 run in fixture scenarios on macOS bash 3.2.57.
