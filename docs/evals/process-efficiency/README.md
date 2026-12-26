# How efficient is the full process? Measured 2026-12-26

**Result: with rules tested during planning, the third build of the same product cost $42.53 and took 82 minutes. The second cost
$78.02 and took 105.** It needed no debate, and reviewers found no wrong calculation. It still cost more than the first build (about
$31), which used fewer agents. About 13 of its 82 minutes were wasted waiting, which didn't happen again in the fourth build. The fourth cut planning cost by 32% but cost only 8% less in total, and its final check didn't pass. Each build ran once.

The first part of this report compares the first two builds and explains why the second was so expensive. The third and fourth builds follow.

## What was compared

Two builds of phase 1 of the same calculator (a web app, four operations, keyboard, accessibility), each with every step
of the process: tests on all levels, separate reviewers, acceptance, reconciliation in both directions, and the gate.
"First" ran before the rework. "Second" ran with the reworked index, briefs and schedule. Each ran **once**, from its own plan.

| | First | Second |
|---|---|---|
| Approved plan to passed gate | 98 min | 105 min |
| Cost of the build | about $31 (estimated) | $78.02 |
| First round of tests and reviews finished after | 54 min | **27 min** |
| Look-ups that could use the index and did | 16% (34 of 212) | **49%** (90 of 182) |
| Input tokens spent on look-ups that missed it | 6.8% | **1.9%** |
| 38 fixed checks of the finished app | 38 pass | 38 pass |
| Lines of app code | 625 | 562 |

The estimate uses token counts. For the second build, the same method gave $79.7 against $78.0 charged.

## Where the second build's money went

| Stage | First | Second |
|---|---|---|
| Main session | $5.3 | $12.2 |
| Checks before coding | $0 | $3.5 |
| Code | $2.8 | $4.6 |
| Writing and running tests | $5.6 | $9.0 |
| First reviews | $8.9 | $12.5 |
| **One rounding decision, debated three times** | $0 | **$12.4** |
| **Fixes, re-reviews, re-runs, gate** | $8.5 | **$25.5** |

These are estimates, and the split between reviews and fixes is approximate. The schedule change worked: the first
round of tests and reviews finished in half the time. The 27 minutes gained were then lost:

- **Three debates on one rule: 33 minutes.** Each round compared its options on different examples, so each new example
  reopened the question.
- **Late findings: the last 20 minutes.** Two skipped browser tests had no recorded reason, and the claim "our list of known
  limits is complete" was refuted twice. Each time, new commits made every level of tests run again.
- **A reviewer that first ran after the fixes.** It found a real bug (a key pressed during loading was lost), which cost another round.

## Why better look-ups didn't lower the total

- **More agent runs: 22 became 49.** This explains most of the difference. Of the 27 extra runs, 11 were the debate, 7 were fixes and
  re-checks, and 9 were spread over the other stages. An average run cost $1.38 instead of $1.17.
- **Bigger starting packs.** Each agent now gets a brief with its specifications, facts and decisions quoted in full. Counted
  with the documents opened besides it, that is about 25,000 tokens per agent, against 11,000 in the first build. The specifications were also 64%
  longer. The look-up figures above don't show this, because they count only look-ups that missed the index.
- **Context paid for twice.** An agent that waits more than five minutes for a command or an answer pays to load its context
  again. That was about 1.6 million tokens (roughly $7), against 0.3 million in the first build.

**The wrong decision started in the plan.** The first plan carried an error bound with every number. The second rounded each sum to 15 digits. That passed its
random checks on decimals, but it fails on sums of fractions such as 1 - 1/3 - 1/3 - 1/3, which nobody had tried. A reviewer found it after the
code was written, and three debates later the second build had arrived at the first one's idea, a bound on the error.

## Is the code of the second build better?

About equal. Each build's calculation examples were run on the other's engine.

- The second build's 180 examples on the first engine: 138 agree. Of the 42 others, 29 are choices the requirements leave
  open, 12 are rounding limits the second build had recorded (the first is exact in 11 of them), and one is a tiny underflow.
- The first build's 188 examples on the second engine: 163 agree. All 25 others are open choices.
- On 120,000 random sums, both gave no wrong answer. On one hard pattern (a fraction minus its own rounded value), the first
  is wrong in 51% of cases and the second in 30%.

**Test totals mislead.** The first build reports 787 passing tests and the second 233. The first counts every example, and
repeats 71 calculations in three browsers. The second groups examples under one planned test case. Both cover all their planned cases.

## What was changed

No step was removed.

| Cause | New rule | Checked by |
|---|---|---|
| A decision reopened again and again | At most two rounds per topic. All options that can be run are measured on one shared set of cases, including today's behaviour and one method of a different kind. Afterwards, leftovers that break no requirement are recorded as known limits | `debate-status.py` counts rounds and reports a third; tests |
| Missing reasons on changed or skipped tests found at the end | A check that takes seconds runs before the full test run | the script, run in tests |
| "Our list of limits is complete" | Final claims are stated as requirements. A counterexample that breaks a requirement still blocks | wording only |
| A reviewer that ran after the fixes | No fix round until every first review has reported | wording only |
| Test totals that can't be compared | Each example is its own named case. Browser tests repeat only a few. Reports lead with planned cases covered | wording only |

### Catching the wrong decision during planning

Four more changes followed. Two were tested by running single agents on the calculator's saved state, with the old and the
new rules. The other two weren't tested this way.

**1. Rules that can be run are tested before they are accepted** (`decision-check.md`): on combinations of operations, against exact
answers, with at least two different kinds of option.

| | Old rules | New rules |
|---|---|---|
| Discussion step: method recommended (3 runs each) | three different rounding rules | exact fractions, 3 of 3 |
| Does it survive sums of fractions? | 1 of 3 does. The other two were wrong in about 40% of 20,000 sums built to be hard | the agents' own tests found no wrong answer; not re-run separately |
| Discussion step: average cost and time | $1.50, 5.4 min | $1.49, 6.0 min |
| Spec writer handed the wrong rule: noticed it (2 runs each) | **0 of 2**, both returned "complete" | **2 of 2**, both stopped and asked for a decision |
| Spec writer: average cost and time | $1.87, 6.1 min | $1.82, 6.1 min |

One old-rule spec writer had checked 200,000 random sums. They were all sums of decimals, so `1 - 1/3 - 1/3 - 1/3` was never
tried. More cases of the same kind don't help; cases of a different kind do.

**2. One house style** (`house-style.md`) for new projects. The guidelines agent ran twice with it. Both runs planned the same nine
source files for phase 1, the same reducer names and the same formatting. The two builds above had different files, and their guidelines set
neither formatting nor reducer names. File names for phase 3 still differed slightly. The guidelines agent wasn't run with the old
rules, and no code was written, so this shows that the plans agree, not that the code will.

**3. Reversed decisions are one line in the briefs**, about 2,800 tokens less per brief. No active text was cut.

**4. An agent that finished more than five minutes ago isn't messaged again.** A new, small one is started. Only a full build can show the effect.

### Tried and dropped: shorter re-reviews

Re-reviews cost as much as first reviews, so a version was tried that opened only the parts of the documents touched by the
change. The same re-review ran three times each way, on code with four planted bugs.

| | Whole brief | Only the parts needed |
|---|---|---|
| Planted bugs found | 4 of 4, every run | 4 of 4, every run |
| Average cost | $1.30 | $1.32 |
| Average time | 4.0 min | 5.0 min |

It saved nothing: choosing the parts takes extra steps, and most of the cost is proving findings. It was removed. The change
under review was large here, so a small one could behave differently.

## The third build: did the new rules help?

Built from the same product brief, this time from the start, so that planning used the new rules too.

| | First | Second | Third |
|---|---|---|---|
| Approved plan to passed gate | 98 min | 105 min | **82 min** |
| Cost of the build | about $31 (estimated) | $78.02 | **$42.53** |
| Agent runs | 22 | 49 | 32 |
| Average cost of an agent run (estimated) | $1.17 | $1.38 | $1.07 |
| Debates about the number rule | 0 | 3 | **0** |
| Look-ups that could use the index and did | 16% | 49% | 51% |
| 38 fixed checks of the finished app | 38 pass | 38 pass | 38 pass |
| Lines of app code | 625 | 562 | 581 |

Planning, from the brief to a plan ready for approval, cost $22.13 and took 36 minutes. An earlier full planning run with the old rules
cost $21.05 and took 28.5 minutes. About 3 of the 36 minutes repeat work lost to a refused command.

| Stage (estimated) | Second | Third |
|---|---|---|
| Main session | $12.2 | $6.5 |
| Checks before coding | $3.5 | $1.4 |
| Code | $4.6 | $3.5 |
| Writing and running tests | $9.0 | $5.4 |
| First reviews | $12.5 | $9.6 |
| Debates | $12.4 | $0 |
| Fixes, re-reviews, re-runs, gate | $25.5 | $14.3 |

- **The number rule was right the first time.** The plan compared five methods on 62,039 calculations and chose exact fractions. A
  reviewer then compared the finished code with its own model 567,347 times and found no difference.
- **The specifications are half as long** (about 8,800 words against 17,500), with 97 test cases against 176, and all 13 features are covered.
- **The code follows the house style:** the names, folders and formatting that the guidelines set.

**What still went wrong**

- **13 minutes of waiting.** A safety check refused a delete command in the test runner's own script, and the runner stopped after 25
  seconds. The agent started beside it kept checking for the missing results for 12 minutes. Now an agent leaves out a refused step it
  doesn't need, and no agent is started to wait for another's file.
- **A 6-minute run** that proved the browser tests can fail, one fault after another. These now run at the same time.
- **A last check that found one more layout fault,** a minus sign cut off in extreme results on a very narrow screen. It was a real fault, but
  that check, the second fix round and the second check took the last 28 minutes and about $12.
- **Planning stopped once** because an agent tried to stop its server by name, which isn't allowed. Agents now stop only the servers they started.

**What this doesn't prove.** The third build had its own plan, so part of the drop can be luck. The debates and most of the fix rounds they
caused are the part that can be traced to the new rules.

### Narrower briefs for three agents

An agent sends everything it has read again on every turn, so text it doesn't need is paid for many times. Three agents were getting more than their job needed. The browser test run now gets only the specification sections that hold its test cases, the dependency scan only the dependency rules, and the security re-check only what changed since the first security review. Whatever is left out is listed with its line ranges, so the agent can still open it.

Each agent was run alone on a copy of the third build with faults planted in it, with the old brief and with the new (averages where there were two runs):

| Agent | Runs, old / new | Brief, tokens | Input tokens per run | Cost per run | Planted faults found |
|---|---|---|---|---|---|
| Browser test run | 1 / 2 | 27,300 → 13,300 | 1,190,000 → 636,000 (−47%) | $0.55 → $0.41 | 5 of 5 in every run |
| Dependency scan | 1 / 2 | 16,300 → 10,600 | 437,000 → 323,000 (−26%) | $0.64 → $0.55 | 4 of 4 in every run |
| Security re-check | 2 / 2 | 19,500 → 8,600 | 678,000 → 507,000 (−25%) | $1.04 → $0.93 | 4 of 4 in every run |

Together this saves about $0.35 in a build with one run of each. The runs cost $7. They vary: the security re-check used 38% less in one pair and 11% less in the other. The project is small, and the first security review's brief is unchanged.

## The fourth build: is it cheaper now?

Same brief again, from the start, with the narrower briefs, without the list of installed skills, and with the fixes made after the third build. Costs here include planning, which the third build's $42.53 leaves out.

|  | Third | Fourth | Change |
|---|---|---|---|
| Planning: cost | $22.13 | $15.00 | −32% |
| Planning: time | 36 min | 27 min | −26% |
| Brief to start of the final check | 93.5 min | 70.8 min | −24% |
| First final check | 14.5 min | 19.1 min | +32% |
| Final checks on Fable, total | $9.95 | $12.79 | +29% |
| Total cost | $64.66 | $59.33 | −8% |
| Total running time | 118 min | 104 min | −12% |
| Gate | passed | not passed | — |
| Agent look-ups that missed the index | 60 | 42 | −30% |
| Input tokens spent on those misses | 1.8% | 1.0% | — |

- **Planning got clearly cheaper and faster.** Part of the gain is that nothing had to be repeated after a blocked command.
- **The three narrower briefs saved input tokens in a full build too:** browser test run 45%, dependency scan 44%, security re-check 25%.
- **No time was lost waiting for another agent's missing file.** That cost the third build about 12 minutes.
- **Coding, acceptance tests and accessibility checks used more** (34%, 175% and 50% more input tokens). This build has more tests (457 against 272) and its reviews listed a few more product faults.
- **The final check is now the most expensive step,** 22% of the total. It failed the build twice over one claim, "no rounding noise", because very long calculations can show wrong digits. The requirement never said how far it holds. After the owner accepted the fault and the wording was narrowed, the second check found a shorter example (44 repeated equals instead of 278) that the new wording still covered.
- **What changed because of it:** a claim copies its limits word for word from the requirement, and planning flags a "never" or "always" about results, sizes or times that doesn't say where it holds. Security, privacy, isolation and data-loss rules stay absolute. The planning rule hasn't been tried in a build.

One build each, so differences of a few dollars mean nothing, and the fourth didn't pass its gate, so the totals don't cover the same work. The 38 fixed checks of the finished app weren't run on it. In the third build the last checker tried at most about 170 key presses in a row, so that build may hide a similar fault.

## Where the third and fourth builds waited

From the ledgers, which hooks write. Coding to gate took about 75 minutes in the third build and 71 in the fourth (without the time the
owner took to answer).

| | Third | Fourth |
|---|---|---|
| Final check of the claims | 14.5 + 6.4 min | **19.1 + 9.8 min** |
| Agent that waited for another's file | 12 min | 0 |
| Agents held up by the slowest of their batch | about 2 min | about 2 min |
| Required agents that never ran | 0 | 0 |

- **The final check was the longest wait.** One agent took five unrelated claims one after another, and commands were only 1 minute of the 19.
  It ran last, so in both builds what it found cost another round.
- **Missed steps show up as late steps.** The roster check left no agent out. In the second build, though, the first fix round began while four checks
  had not reported yet, and in the third an agent started beside the one it depends on.

**Changed:** each claim gets its own agent, all at the same time, started with the first reviews. At the end only the claims whose code changed are
checked again. A script (`phase-order.py`) refuses an agent that starts before its inputs exist. Replayed over the ledgers of four builds, it refuses both
cases above and nothing in the fourth build.

**The split check, measured once.** The same five claims on the same code as the fourth build's final check, on the same model, with one agent per claim:

| | One agent, five claims | Five agents, one claim each |
|---|---|---|
| Time | 19.1 min | **8.9 min**, stopped by the spending cap as the last agent wrote its report |
| Cost | $8.91 | **$12.78** (43% more), and slightly more had it finished |
| Rounding fault (FR-009.1) | found | found, same line of code |
| Limit of 10^100 (FR-010.2) | stands | **refuted: a fault the single agent missed** |
| Input never run as code (NFR-SEC-001) | stands, with unused library code as a known limit | refuted, for that same library code |
| Other two claims | stand | stand |

- Both faults were replayed by hand in the running build and compared with exact arithmetic. Both are real.
- The split check costs more because every agent reads the same rules and code again. It buys time and a closer look, not tokens.
- Neither check found everything: the single agent also reported a second cause of the rounding fault, which the split check missed.
- The verdict file of the rounding claim was never written, because the cap cut the agent off; its finding comes from the session record. Verifiers now write
  the verdict as soon as one counterexample is confirmed, and replay their steps as written (that report counted one key press too many).
- Not measured: a second run, those two changes, and the saving at the end of a phase, where only the claims whose code changed are checked again.

## The index, agent by agent

141 separate runs of single agents and commands ($307) found and fixed places where the index wasn't used. For the agents and
commands that ran more than once, input tokens spent on missed look-ups fell from **11.6% to 4.4%**. In the table, "first" and "last" are that share in the first and
last run. A single run has no "first". The large project is a private one with several services.

On the large project, reviewers' briefs filled the context before the review was finished. Above a size limit, a brief now
holds the requirements and decisions in full and the specification as line ranges. The reviewer found 10 of 11 planted bugs for $3.69 in 6.6 minutes. Reviewers still run out of room there, as they did before briefs existed.

| Agent or command | Project | First | Last | Missed look-ups, last | Runs | Cost, last | Minutes, last |
|---|---|---|---|---|---|---|---|
| acceptance_test_agent | calculator | — | 0% | 0 | 1 | $0.58 | 2.3 |
| accessibility_auditor | calculator | — | 6% | 2 | 1 | $1.38 | 3.9 |
| adr_agent | calculator | 0% | 0% | 0 | 2 | $0.93 | 1.0 |
| api_developer | large | 8% | 8% | 5 | 4 | $3.89 | 7.8 |
| architecture_orchestrator | calculator | 21% | 4% | 4 | 3 | $4.78 | 3.1 |
| backend_audit_agent | calculator | 11% | 5% | 2 | 3 | $0.90 | 1.7 |
| backend_audit_agent | large | — | 2% | 1 | 1 | $3.21 | 4.5 |
| backend_developer | calculator | 24% | 23% | 2 | 2 | $1.26 | 4.0 |
| brd_spec_reconciler | calculator | — | 0% | 0 | 1 | $1.64 | 3.6 |
| breaking_change_reviewer | calculator | — | 9% | 1 | 1 | $0.69 | 1.2 |
| c4_diagram_agent | calculator | 11% | 0% | 0 | 2 | $0.67 | 2.1 |
| ci_cd_agent | calculator | — | 0% | 0 | 1 | $1.08 | 7.0 |
| code_optimizer | calculator | — | 0% | 0 | 1 | $0.43 | 1.0 |
| code_quality_verifier | calculator | — | 4% | 1 | 1 | $1.20 | 2.1 |
| code_reviewer_I | calculator | — | 0% | 0 | 1 | $1.42 | 2.6 |
| code_reviewer_I | large | 9% | 3% | 5 | 4 | $3.40 | 5.2 |
| code_reviewer_II | calculator | 23% | 2% | 1 | 2 | $1.29 | 2.8 |
| code_reviewer_II | large | 15% | 4% | 1 | 2 | $2.84 | 3.5 |
| codebase_mapper | calculator | — | 0% | 0 | 1 | $0.88 | 2.3 |
| database_agent | large | — | 2% | 2 | 1 | $3.87 | 10.2 |
| debate_moderator (second topic) | calculator | — | 0% | 0 | 1 | $10.34 | 15.2 |
| debate_moderator | calculator | 0% | 0% | 0 | 2 | $4.85 | 7.2 |
| decision_researcher | calculator | — | 0% | 0 | 1 | $0.66 | 1.6 |
| demo_documenter | calculator | — | 0% | 0 | 1 | $0.40 | 1.4 |
| demo_executor | calculator | — | 0% | 0 | 1 | $0.18 | 0.6 |
| demo_validator | calculator | — | 0% | 0 | 1 | $0.36 | 1.1 |
| dependency_scanner | calculator | — | 10% | 2 | 1 | $0.66 | 2.2 |
| deployment_agent | calculator | — | 0% | 0 | 1 | $0.55 | 1.0 |
| design_quality_reviewer | calculator | — | 0% | 0 | 1 | $1.53 | 3.8 |
| documentation_agent | calculator | — | 0% | 0 | 1 | $0.36 | 1.4 |
| e2e_orchestrator | calculator | — | 0% | 0 | 1 | $0.37 | 2.2 |
| impl_guidelines_agent | calculator | — | 0% | 0 | 1 | $1.09 | 2.7 |
| integration_test_agent | large | — | 4% | 4 | 1 | $3.12 | 4.6 |
| manual_test_agent | calculator | — | 0% | 0 | 1 | $0.47 | 1.8 |
| migration_agent | large | — | 5% | 1 | 1 | $4.40 | 10.9 |
| migration_safety_reviewer | large | — | 3% | 3 | 1 | $3.11 | 6.3 |
| mobile_developer | calculator | — | 0% | 0 | 1 | $1.93 | 6.5 |
| mobile_e2e_orchestrator | calculator | — | 2% | 1 | 1 | $0.38 | 1.3 |
| mobile_platform_auditor | calculator | — | 2% | 1 | 1 | $1.18 | 3.7 |
| mobile_test_agent | calculator | — | 0% | 0 | 1 | $0.73 | 1.6 |
| observability_agent | calculator | 12% | 0% | 0 | 2 | $0.67 | 1.1 |
| performance_agent | calculator | — | 0% | 0 | 1 | $0.31 | 0.8 |
| phase_assumptions_analyzer | calculator | — | 0% | 0 | 1 | $1.54 | 4.5 |
| phase_reviewer | calculator | — | 0% | 0 | 1 | $1.67 | 4.2 |
| pipeline_completeness_agent | calculator | — | 0% | 0 | 1 | $2.42 | 5.6 |
| plan_goal_verifier | calculator | — | 0% | 0 | 1 | $1.75 | 4.0 |
| product_manager | calculator | — | 0% | 0 | 1 | $0.84 | 1.7 |
| project_planner | calculator | — | 0% | 0 | 1 | $1.14 | 2.7 |
| reliability_agent | calculator | — | 5% | 2 | 1 | $0.93 | 1.8 |
| requirements_brd_reconciler | calculator | — | 0% | 0 | 1 | $0.84 | 2.0 |
| security_reviewer | calculator | 12% | 3% | 1 | 2 | $1.08 | 2.4 |
| security_reviewer | large | 5% | 0% | 1 | 2 | $3.23 | 5.2 |
| sequence_diagram_agent | calculator | — | 0% | 0 | 1 | $1.05 | 3.7 |
| spec_impl_reconciler | calculator | 5% | 5% | 1 | 3 | $2.44 | 9.6 |
| spec_impl_reconciler | large | 2% | 6% | 9 | 4 | $5.24 | 10.0 |
| spec_test_reconciler | calculator | 20% | 0% | 0 | 2 | $1.08 | 3.7 |
| spec_test_reconciler | large | 0% | 0% | 2 | 2 | $1.89 | 5.5 |
| spec_verifier | calculator | — | 1% | 2 | 1 | $1.48 | 3.2 |
| spec_verifier | large | 13% | 7% | 12 | 2 | $3.16 | 4.9 |
| spec_writer | calculator | — | 0% | 0 | 1 | $1.61 | 4.9 |
| system_test_agent | calculator | — | 0% | 0 | 1 | $0.48 | 2.0 |
| tenant_isolation_verifier | large | — | 5% | 3 | 1 | $3.01 | 4.2 |
| test_runner | calculator | — | 0% | 0 | 1 | $0.32 | 3.5 |
| threat_model_agent | calculator | 8% | 1% | 2 | 3 | $1.76 | 5.5 |
| ui_audit_agent | calculator | — | 7% | 1 | 1 | $1.00 | 1.9 |
| ui_code_optimizer | calculator | — | 0% | 0 | 1 | $0.48 | 1.2 |
| ui_developer | calculator | — | 0% | 0 | 1 | $1.27 | 3.7 |
| ui_standards_auditor | calculator | — | 5% | 3 | 1 | $1.25 | 3.1 |
| ui_test_agent | calculator | — | 0% | 0 | 1 | $1.30 | 7.3 |
| unit_test_agent | calculator | — | 0% | 0 | 1 | $1.46 | 5.6 |
| ux_designer | calculator | — | 5% | 1 | 1 | $1.68 | 4.8 |
| wireframe_generator | calculator | — | 0% | 0 | 1 | $0.49 | 0.9 |
| backend and API developers in parallel copies | large | — | 0% | 2 | 1 | $6.93 | 9.6 |
| /accept | calculator | — | 1% | 2 | 1 | $4.31 | 10.3 |
| /benchmark | calculator | 17% | 28% | 2 | 2 | $0.77 | 5.1 |
| /consolidate | calculator | 14% | 0% | 0 | 2 | $0.78 | 1.0 |
| /converge | calculator | 57% | 1% | 1 | 2 | $2.21 | 4.2 |
| /demo | calculator | — | 0% | 0 | 1 | $1.55 | 4.4 |
| /design | calculator | — | 10% | 6 | 1 | $2.82 | 4.5 |
| /diagnose | calculator | 10% | 15% | 3 | 3 | $0.74 | 1.3 |
| /direct | calculator | — | 6% | 3 | 1 | $3.84 | 11.8 |
| /discuss | calculator | 11% | 4% | 3 | 2 | $5.26 | 13.1 |
| /test --e2e | calculator | — | 15% | 3 | 1 | $1.10 | 3.3 |
| /forensics | calculator | 19% | 0% | 0 | 2 | $1.00 | 1.7 |
| /health | calculator | — | 3% | 2 | 1 | $1.15 | 3.9 |
| /hotfix | calculator | — | 21% | 9 | 1 | $2.59 | 6.1 |
| /init | calculator | — | 4% | 2 | 1 | $6.53 | 10.2 |
| /map | calculator | — | 0% | 0 | 1 | $6.77 | 4.0 |
| /optimize | calculator | — | 1% | 1 | 1 | $4.01 | 14.6 |
| /pause | calculator | — | 32% | 3 | 1 | $0.86 | 1.2 |
| /recon | calculator | 14% | 3% | 5 | 3 | $6.11 | 5.3 |
| /reconcile | calculator | 20% | 10% | 24 | 2 | $7.68 | 9.3 |
| /reset-phase | calculator | — | 0% | 0 | 1 | $0.42 | 0.4 |
| /resume | calculator | — | 19% | 1 | 1 | $0.50 | 0.4 |
| /review | calculator | 10% | 3% | 6 | 2 | $4.76 | 5.7 |
| /rollback | calculator | — | 9% | 1 | 1 | $0.91 | 29.9 |
| /status | calculator | — | 0% | 0 | 1 | $0.73 | 1.1 |
| /test --traceability | calculator | — | 0% | 0 | 1 | $1.09 | 2.1 |
| /ui-audit | calculator | — | 11% | 4 | 1 | $2.28 | 5.5 |
| /worklog | calculator | — | 0% | 0 | 1 | $0.47 | 2.8 |
| /workstream | calculator | — | 59% | 3 | 1 | $0.53 | 0.5 |

Never run: `brd_analyzer`, `brd_interviewer`, `brd_writer` (these run only inside `brd_agent`), `solution_selector`,
`capability_flow_mapper`, `workflow_synthesizer` and the three `product_*_researcher` agents.

## Limits

- One build each, from different plans, so differences of a few minutes or dollars mean nothing. The large gaps in cost come from
  causes that can be named, but another build could avoid them by luck.
- A calculator has no server, database, sign-in or tenants. Those steps were tried on the large project one agent at a time, not in a full build.
- The planning rules were tried in two builds and in single-agent runs. The rule about requirements without a range is covered only by a test of its wording.
- Phases 2 and 3 of the calculator weren't rebuilt.

To measure the saving exactly, one approved plan would have to be built with the old and the new rules side by side.
