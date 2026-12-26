# Framework review for Claude Opus 5.6: findings and plan

Author: Kishore Mooli. Date: 2026-12-25. Status: Step 1 and part of Steps 2 to 5 implemented on branch `lab-tailnet`; no real phase has run on it yet.

Six parallel review tracks covered the agent prompts, the pipeline, measured token use, the Claude platform,
GitHub frameworks and published evidence, and missing capabilities. This replaces the ranked plan in
[FRAMEWORK_LANDSCAPE_2026-10.md](FRAMEWORK_LANDSCAPE_2026-10.md): of its 16 items, 1 is partly shipped and 15
have not started. The detailed track reports stay outside this repo because they name private projects.

Labels: **[M]** measured or confirmed in code, **[E]** estimate, **[V]** vendor or paper claim.

## Bottom line

1. **Cost is the number of turns times the context each turn re-reads.** Prompt and document text matter less.
   97-99% of input is cached re-reads; the parent session is 46% of cost, general-purpose agents 48%, and named
   framework agents about 5% [M]. 90% of subagent requests carry one tool call [M].
2. **Unattended runs are probably not on Opus 5.6.** The supervisor calls `claude` from PATH, which is 2.1.277.
   Opus 5.6 needs 2.1.354 [M]. An environment override was not ruled out.
3. **The framework cannot measure itself.** The eval suite has never been scored and there is no CI [M].
4. **No reviewer is assigned ordinary correctness:** logic errors, races, edge cases [M].
5. **Diagrams are not the document problem.** They are already off by default. Recent projects write about 400-660K
   tokens of design markdown per phase, mostly specs [M].

Sample limits: 8,783 transcripts, 2026-09-29 to 2026-12-25, about 73% of cost from one workspace. It holds no complete
named-agent `/develop` phase, so savings in that phase are not measured.

## Why runs are long and working software comes late

Shell time in 8,864 transcripts, summed across parallel agents and including permission waits. Categories come from
matching command text, so treat them as approximate [M].

| Category | Hours | Share |
|---|---|---|
| Sleeping, polling, waiting | 536 | 32.5% |
| Searching and reading | 328 | 19.9% |
| Git | 327 | 19.8% |
| Tests | 316 | 19.1% |
| Build and deploy | 101 | 6.1% |
| Install, gate, project graph | 20 | 1.3% |

Three causes, each now addressed in the framework:

1. **Waiting.** The budget hook refuses a foreground sleep over 2 minutes in a subagent.
2. **Nothing ran until every layer was finished.** `/develop` now builds, deploys and drives one thin workflow first
   (the "First working slice" in PHASE_PLAN.md) before the rest of the phase.
3. **"Done" did not mean "works".** An agent that ends with code edits after its last passing build or test is
   flagged `UNTESTED`, and its contract calls that result `PARTIAL`.

## The SQLite index and Graphify

**Our index (`sdlc-graph`, SQLite + FTS5) works as a gate and is barely used to save reading.** It appears in 397 of
8,864 transcripts: 871 `tc` calls and 244 `gate` calls, against 64 `context` and 22 `diff-context` [M]. The likely
reason is that most work ran on `general-purpose` agents, which are never told to ask it for a work list. The
orchestrator and supervision rules now require named roles. Its free-text search stays off: in the October A/B test it
used 31.6% more tokens (84 runs, accuracy 0.96 to 0.99) [M].

**Graphify: measured, and not better than our own index.** In 108 sessions on two of our repos, asking how code is
connected, both tools cut tokens by about 22% on average against plain search, and every answer was correct in all
three arms [M]. Graphify's "70x" figure compares with loading every raw file [V]. Details:
[evals/graphify](evals/graphify/README.md).

**Our index is now fixed and used in every workflow.** Callers are resolved by type instead of by name, and every agent
and session is told to ask it before searching text. Against plain search it now saves 34% of tokens and 26% of time on
questions about code [M]. In 16 feature builds it did not save time: tokens fell 25% on a change across layers and rose
15% on a simple replacement [M]. Faster delivery has to come from the workflow changes above, which are not yet timed.
Details: [evals/code-index](evals/code-index/README.md).

## Step 1: fix defects (done)

| Defect | Where | Checked |
|---|---|---|
| `/resume` reads checkpoint `wave-3.5` as 3 and skips browser tests and the independent test run | `resume.md:136` | code |
| `/resume` leads into `/develop`, which archives finished waves' reports | `develop.md:361` | code |
| The budget hook can block an agent from handing in its report | `agent-budget.py`, `is_wrapup` | seen in this review |
| After compaction only the first 5,000 tokens of the ~27K-token orchestrator remain, and nothing says to re-read it | `develop-orchestrator.md:119` | code + docs |
| The orchestrator never runs Step 0, so the readiness and breaking-change blocks do not fire | `develop-orchestrator.md` | code |
| Reading a passed phase's manifest through Bash can run the full gate | `manifest-write-check.sh` | code |
| `/workstream` stashes uncommitted work and hides errors | `workstream.md:171` | code |
| `trivy-action@master`, plus other third-party actions not pinned to a SHA | `dockerfile-go.md:451` | code |
| Traceability regex misses `NFR-PERF-001` | `pipeline_completeness_agent.md:175` | reproduced |
| 55 agents are told to edit the guarded DECISIONS.md | `core/*.md` | code |
| Spec checker reports valid TC IDs as duplicates | `spec_verifier.md:84` | track report |
| Planner says database/migration and backend/API run in parallel; they must not | `project_planner.md:98` | code |
| `/rules-board-edr` points to a folder that is not in this repo | `rules-board-edr.md:20` | code |

All 13 are fixed. The hook, SHA-pin, regex, `/workstream` and resume fixes have regression tests in
`tests/workflow-fixes.test.sh` and `tests/agent-budget.test.sh`. The rest are instruction changes, checked by reading.
`trivy-action` is pinned to 0.35.0, which the March 2026 advisory (GHSA-69fq-xp46-6x23) lists as not affected.

## Step 2: upgrade, then record a baseline

- Upgrade the PATH CLI to 2.1.354 or later.
- Done: CI workflow (`.github/workflows/tests.yml`; not run on GitHub yet) and suites run in parallel.
- Record tokens and confirmed findings per agent in the ledger.
- Score three eval tasks, three runs each, including the 12 core agents and 2 templates moved to Sonnet in October.
- Run Anthropic's `/doctor prompt-audit` as a cross-check.

## Step 3: cut cost

Savings are shares of the whole sample unless noted. They overlap, so they do not add up.

| Change | Saving [E] |
|---|---|
| Send independent tool calls in one message | ~10% |
| Keep the parent session at 200-300K context, not 1M; restart from checkpoints between phases | 5-7% |
| Cap context on long-running agents | 2-6% |
| Size budgets for specs and research notes | ~4% of a large planning phase |
| Load BRD, guidelines and specs by section | 2-3% of a planning phase |
| Drop the skill listing from agents that do not use it | ~5% of a named-agent run |

A large planning phase would fall about 12-15%.

## Step 4: slim the prompts, with an eval after each group

- Done: shared contract shortened from 724 to 436 words. It stays in each agent: moving it to a hook saves no tokens.
- Cut about 125 ritual checklist items ("the count is real"). Keep the 244 job-specific completion checks.
- Core agents: 202K words, now 181K [M]; the target is about 110-125K [E].
- Collapse three descriptions of `/develop` (33K words) into one of about 9K [E], with bookkeeping in a script.
- Done: `code_reviewer_I` is a correctness reviewer; style is left to linters. In one trial each on a small Go
  file with 14 planted bugs, the old and new prompts found all 14 (13 BLOCKING, 1 WARNING). So the rewrite is shorter with no
  loss seen, but it did not find more on this easy sample.
- Reviewers lose Edit, but keep Write for their reports.
- Merge: BRD agents 4 to 1, diagram agents 5 to 1, demo setup and check 2 to 1, `/recon` + `/reconcile` + `/converge`
  to 1, and the eight rules commands to 1 optional pack.
- Skills are rarely opened: 4 of 358 security reviewer runs read any [M]. Put the few rules that matter in the prompts.
- Documents: one wireframe format, one threat model file, `PHASE_SUMMARY` and `WORKLOG` off by default, raw test output
  not committed.

Evidence: Claude Code removed over 80% of its system prompt "with no measurable loss on coding evaluations" for models
like Opus 5 and Fable 5 [V]. The Opus 5.6 guide itself says to keep 5.5 prompts unless a problem shows, so test each cut.

## Step 5: parallelism

| Change | Effect [E] |
|---|---|
| Write tests before the deploy; tie deploy evidence to runtime code only | Removes a second deploy and full test run per clean phase |
| Build UI and black-box tests in worktrees from `data-contracts.md`, beside the backend | With the row above, ~19 serial steps to ~10 |
| Settle contracts first in `/plan`, then specs, UI and threat model together | ~11 serial steps to 6 |
| Cache the gate's own test result by commit | Unit suite 6 runs to 3 |

Done: the planner writes a task graph (task, files, dependencies). `plan-tasks.py` turns it into batches in which no two
tasks depend on each other or share a file. Batches run in worktrees and merge in table order, with a build after each.
The idea comes from GSD and Kiro.

Within one component, database, migration, backend and API stay in order. Parallel work saves time, not tokens.

## Step 6: new capabilities, in order

1. `/change`: one path for small features and fixes that ends in a pull request. Replaces `/hotfix`.
2. Check serious review findings with a second model before fixing them.
3. `/release`, one backlog, and incidents turned into work through `/diagnose`.
4. A learning loop that works, or its removal: 63 passed gates produced no lessons index or promoted rule.
5. No Bash for agents that read the web; then trial the OS sandbox.
6. Saved Workflows for Waves 3-5, once we confirm they can launch our named agents.

## Decision needed: lighter review for low-risk changes

The documented "small phase" path cannot pass the gate today, so small changes pay for nearly the full process.
Proposal: the gate computes the tier from the diff.

- **Light:** implementer, one tester, independent test run, correctness reviewer, security reviewer, and acceptance
  when a requirement is touched.
- **Full, always:** login and permissions, tenant data, money, database schema, configuration, dependencies, public APIs.

This lowers today's minimum review, so it needs the owner's approval.

## Keep as is

The gate's freshness and roster checks, the independent test runner, separate security and tenant reviewers, the debate
team, `phase_context.md`, PROJECT_FACTS and DECISIONS, dev-to-qa image promotion, and human-only production.

## Not verified

- Speed or token savings from these changes. The first real `/develop` phase should be compared with an earlier one.
- The quality effect of the prompt cuts, beyond that small reviewer trial.
- Whether removing the Skill tool removes its listing.
- Whether compaction has harmed one of our own runs.
- Whether the sandbox works with Docker and Lima here.

## Main external sources

- https://claude.dev/blog/unhobbling-agent-harnesses (2026-12-08)
- Claude Code docs and changelog, and the Claude Opus 5.6 prompting guide, fetched 2026-12-25
- arXiv 2611.33893 and 2610.10263 on subagent cost and quality (abstracts and extracts only)
