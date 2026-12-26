---
command: direct
description: "Build a small, low-risk phase the short way: number the requirements, write one page, one agent builds and tests, one independent test run and one combined review, then the phase gate. Refuses sign-in, customer data, payments, database and infrastructure work, which use /plan and /develop."
arguments:
  - name: phase
    required: false
    description: "Phase number (default: the first phase without a passed gate)"
  - name: auto
    required: false
    default: false
    description: "Never wait for the user, except at the checkpoint before phase 1 and for security findings"
---

# /direct: one small phase, start to finish

**Only when the owner asks for it by name.** This path merges the reviews into one and leaves out the two-way requirement ↔ spec ↔ code reconciliation and the separate acceptance agent. `/autonomous` never chooses it.

**Each fact is written once.** The brief in `requirements/` stays the requirement; documents here number it, decide what it leaves open, and point to it. Don't restate it.

```
Frame (you) → [checkpoint] → phase_builder → independent test run + phase_reviewer, together → fixes → gate
```

## 1. Choose the track

Read everything in `requirements/`, plus `docs/PROJECT_FACTS.md` and `docs/DECISIONS.md` where they exist. Answer for this phase, true or false:
```bash
python3 .claude/hooks/direct-track.py start --phase $PHASE --why "<one sentence>" --answers \
 '{"sign_in":false,"secrets":false,"customer_data":false,"payments":false,"database":false,"infrastructure":false,"public_contract":false,"unclear_scope":false}'
```
Answer true when unsure. Exit 2 means the phase needs the full track: say why and continue with `/plan --phase=$PHASE`, then `/develop --phase=$PHASE`. Commit the starting point first; work on branch `phase-$PHASE-implementation`.

## 2. Frame the phase (you, no agents)

Write these in one go, then commit:

- **`docs/BRD.md`** (first phase: every phase's requirements; later: only corrections). One row per testable requirement, about ten words each, then a short list of decisions on what the brief leaves open:
  ```
  | ID | Phase | Check | Requirement | Source |
  |---|---|---|---|---|
  | FR-101 | 1 | test | Normal precedence: 2 + 3 × 4 = 14 | PRODUCT_BRIEF.md, Phase 1 |
  ```
  `Check` is `test`, or `manual` only for what no tool here can prove. Quality targets are `NFR-…` rows.
- **`docs/IMPLEMENTATION_GUIDELINES.md`** (first phase only): the owner's guidelines as given, plus exact versions and the "Commands and versions" tables of `~/.claude/skills/core/commands-and-versions.md`, including lint rules that enforce the constraints. Then `python3 .claude/hooks/commands-table.py docs/IMPLEMENTATION_GUIDELINES.md --out agent_state/config/verify-commands.json`.
- **`docs/phases/phase-$PHASE.md`**, at most 600 words: the first working feature; decisions; the interfaces between parts; edge cases the brief implies but doesn't say. No test list, no copied requirements.

**Checkpoint, before phase 1 only.** Show the owner the decisions that change what they get, what stays unproven, and the track with its one combined review. Wait for the answer. In a supervised run, set `run.json` to `awaiting_human` with `next_step: "build"`. "Go" approves this plan. It approves no failed check and no security finding.

## 3. Build

Spawn `phase_builder` with the phase number and `BUDGET: tool_calls=120 minutes=45`. For a UI, add: "the app must match the look the brief asks for in light and dark". Act on its first line as `~/.claude/skills/core/child-returns.md` says. `BLOCKED` because of risk: go to step 6.

## 4. Check, two things at once

In one message:
- `python3 .claude/hooks/direct-track.py verify --phase $PHASE`, in the background. It re-runs every command, checks that each requirement has a passing test named with it, and scans for secrets (gitleaks), insecure code (semgrep) and vulnerable packages.
- `phase_reviewer`, with `BUDGET: tool_calls=80 minutes=30`.

**Fixes.** Send all BLOCKING findings and failures, plus the warnings worth fixing now, to the same `phase_builder` in one message. Then repeat both checks; the reviewer looks only at what changed. At most three rounds, then pause and tell the owner what still fails. Log the other warnings in the manifest's `known_issues`.

A BLOCKING finding in the `security` area that remains after the fixes goes to the owner, finding by finding, as in `/autonomous` Step 4. Never accept or force one yourself.

## 5. Gate

Commit, then:
```bash
bash .claude/hooks/verify-gate.sh $PHASE
```
It checks both reports against the current code and scans the phase's changes for work that doesn't belong here. When it exits 0: write `agent_state/phases/$PHASE/gate.passed`, commit, tag `phase-$PHASE-complete`, merge to main. If it fails, fix the cause; never edit `track.json`, a report or a test to get past it.

Tell the owner in a few lines: what works and how to open it, tests passed, findings fixed, decisions made, what to check by hand.

## 6. When the work outgrows this track

The builder, the reviewer or the gate found risk: keep the code. Re-run step 1 with the honest answers, which records the full track, then run `/plan --phase=$PHASE --as-built` and `/develop --phase=$PHASE`. The full set of reviewers then checks what exists.
