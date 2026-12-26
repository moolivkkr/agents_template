# sdlc-graph: the project graph and TC gate

`.claude/hooks/sdlc-graph.py` builds a graph of each project from the files the pipeline already writes:

- the source documents in `requirements/` (`.md`, `.markdown`, `.txt`, `.rst`; PDF and DOCX are not read)
- the BRD, PHASE_PLAN, specs, wireframes and contracts
- migrations, source code and tests
- rosters, execution logs and reports
- DECISIONS.md and PROJECT_FACTS.md

The graph is built by scripts, never by an LLM. It is stored in **SQLite** at `agent_state/graph/graph.sqlite`, with
a deterministic `graph.jsonl` export and an **FTS5** full-text index. It uses only the Python 3.9+ standard
library. Agents use it to load only the spec sections and code spans their job needs. The phase gate uses it to
compute the TC inventory. Full command reference: `python3 .claude/hooks/sdlc-graph.py --help`.

## Requirements

- `python3` 3.9 or newer on `PATH`. The hooks run as `python3 .claude/hooks/…`. macOS `/usr/bin/python3` 3.9 works.
- The `sqlite3` module, plus `fcntl` (POSIX: macOS or Linux).
- FTS5 in that sqlite. This is recommended, not required: without it the graph still builds and every pipeline
  command works. Only the interactive `find` ranks with LIKE instead of bm25.

`scripts/graph-preflight.sh` checks all of this and prints one line, for example
`graph preflight: OK — python 3.9.6 (…), sqlite 3.54.0, FTS5 yes`.

## Install and update

| Situation | What to run | What happens |
|---|---|---|
| Framework install / update | `bash install.sh` | Runs the preflight, then prints the capability table (`scripts/capability-check.sh`: which tool each feature needs; informational). On a preflight FAIL it warns loudly and installs anyway. Stages the hooks and `.framework-manifest.json` in `~/.claude/hooks/startup/`, installs the project updater to `~/.claude/scripts/startup/`, and prints an `sdlc-graph:` summary line. |
| New project | `bash new-project.sh my-app ~/development` | Runs the preflight first and exits 3 (creating nothing) on a FAIL. Then scaffolds the project and runs the updater, which also builds the graph. |
| **Existing project** | `~/.claude/scripts/startup/startup-project-update.sh --project ~/development/my-app` | See below. `./install.sh --project <dir> [flags]` does a full install, then the same update. |
| During a run | nothing | `/autonomous` Step 0 runs the updater with `--no-build`. `/develop` Wave 0c runs it with `--hooks-only`. Stale hooks are refreshed, not only missing ones. |

Preview an update first:

```bash
~/.claude/scripts/startup/startup-project-update.sh --project ~/development/my-app --dry-run
```

The updater touches only the paths below, and prints the list of files it changed. It runs no git command that
changes the worktree, so uncommitted work is safe.

| Path | Change |
|---|---|
| `.claude/hooks/<framework file>` | A missing file is added and a stale one is refreshed. Files the project added are never touched or deleted. |
| `.claude/hooks/.framework-manifest.json` | Records the framework version/commit and the sha256 of each framework file as installed. Commit it with the hooks. |
| `.claude/settings.json` | Created if absent. Otherwise **merged**: missing framework hook commands (SessionStart facts injection and reorient, Stop verify-gate and autonomous-continue, PostToolUse manifest check, StopFailure) and missing `env` keys are added. User entries are never removed or changed. Re-running changes nothing. |
| `.gitignore` | `agent_state/graph/` is appended unless something already ignores it. The graph writes its own `agent_state/graph/.gitignore`, but that file does not cover the gate outputs (`tc-gate-phase-N.json`, `summary-phase-N.json`), so the root entry is still needed. |
| `agent_state/graph/` | The initial `sdlc-graph.py build`. The updater prints its timing and node, edge and file counts. |
| `agent_state/config/graph-policy.json` | Written only with `--graph-interactive on\|off`. |

**Locally modified hooks.** A framework hook is "locally modified" when its content matches neither:

- the hash recorded at the last update, nor
- any version the framework ever shipped (the staged manifest lists every version from the repo's git history).

The updater keeps such a hook, prints its diff against the framework version, and exits 1. Re-run with `--force`
to overwrite it. Projects whose hooks were copied before the manifest existed are handled by the same
shipped-versions check.

**Flags:**

- `--dry-run`: report what would change and write nothing.
- `--force`: overwrite locally modified hooks.
- `--hooks-only`: hooks and manifest only.
- `--no-build`: skip the graph build.
- `--graph-interactive on|off`: write the interactive switch.
- `--source DIR` / `--settings FILE`: use a different framework copy.
- `--quiet`: print less.

**Exit codes:**

| Code | Meaning |
|---|---|
| 0 | OK |
| 1 | A locally modified hook was kept |
| 2 | Usage error, unreadable `settings.json`, or nothing staged |
| 3 | Preflight FAIL; nothing was changed |
| 4 | The graph build failed; the files were still updated |

## requirements/ → BRD links

Each `requirements/` file is a `requirement_doc` node, and its text is in the full-text index. An FR is linked to
its source (`derived_from`) when the BRD names the file in the FR table's **Source** column
(`| FR-001 | … | Must | requirements/brief.md §2 |`) or on a `Source:` line under a heading- or bullet-style FR.
A bare file name means `requirements/<name>`. A source like "user interview" has no file, so it gets no link.

- `trace FR-001` lists the FR's `sources`, each with `exists` (false = the BRD cites a file that isn't there).
- `orphans` reports `requirement_docs_no_fr_cites`, `frs_without_source` and `sources_cited_but_missing`. The
  first two stay empty until the BRD cites at least one source, so a BRD without a Source column isn't flooded.

Editing a requirements file re-indexes it on the next query, like every other file. Nothing marks the FRs
derived from it as stale; `/recon` and `/accept` do that.

## Pipeline commands and who uses them

| Command | Used by |
|---|---|
| `build [--incremental]` | `/develop` Wave 0c, `/accept`, `/map`. Every query also refreshes the graph incrementally first. |
| `context --agent ROLE --phase N` | Developers, test writers, `code_quality_verifier`, `tenant_isolation_verifier`, `migration_safety_reviewer`, `accessibility_auditor`, `ui_standards_auditor`, `spec_impl_reconciler`: their TC rows and the only spec sections to read |
| `brief --phase N --agents A,B` | **Every phase agent, whatever command starts it:** the `agent-brief.py` hook (SubagentStart) writes its reading into `agent_state/graph/briefs/phase-N/<agent>.md` and points it there. `BRIEF_PARTS` and `NO_BRIEF` in the script list every agent. `scripts/index-usage.py <project> [--agents] [--compare OTHER]` counts, per step of a real run, how often the index was used and missed, what each miss cost, and how much of the documents the briefs left out; each phase saves it in `reports/index_usage.txt`. `scripts/replay-agent.sh --project DIR --commit SHA --agent NAME --prompt TEXT` (or `--command "/recon …"`) runs one agent or command from a saved commit in a throwaway copy and prints its time, cost and misses, so a change can be tested without a whole phase |
| `brief … --focus "TASK TEXT"` | The hook passes the agent's prompt: spec files and requirement IDs named there are quoted in full, the rest of the phase becomes a map of sections with line ranges. Text is never cut |
| Briefs that quote only a part | `dependency_scanner`: the guideline sections about packages, versions and licences. `e2e_orchestrator`: the sections with its test rows. `security_reviewer` on a re-review: the changes since the first review. A map with line ranges lists everything else, so each can still open any section |
| `split --phase N` | `/plan` checks and Wave 4 reviews: groups of specs (80,000 tokens for the checks, 40,000 for the reviews) that one reader can take in full, or one group when all fit; one instance per group plus one for what lies between them |
| `diff-context [--base SHA]` | `code_reviewer_I`/`II`, `security_reviewer`: changed symbols and the endpoints, tables, TCs and FRs they touch |
| `consumers` / `impact` / `flow` | **Every agent and every session, before a text search** (see below) |
| `consumers --changed-since` / `trace` / `orphans` | `breaking_change_reviewer`, `spec_impl_reconciler`; `requirements_brd_reconciler` (`trace` / `orphans` for requirements/ ↔ BRD) |
| `tc --phase N` | `spec_writer`, `e2e_orchestrator`, Wave 0c (`--spec-only` TC priorities for the results converters) |
| `unlocked --phase N` | `e2e_orchestrator`: the e2e scope |
| `gate --phase N [--tc-only]` | `verify-gate.sh` check (h), `spec_test_reconciler`, Wave 6: the one deterministic TC gate |

## The code index: who uses it, what it reaches, how it flows

| Question | Command |
|---|---|
| Who calls, imports or reads this? | `consumers <symbol \| file \| "METHOD /path" \| table:NAME>` |
| What does a change reach? | `impact <symbol \| file>`: callers hop by hop, endpoints, tests to run |
| How does a request get to the database? | `flow <symbol \| "METHOD /path">`: route → handler → service → repository → tables |

A name can be qualified: `certpolicy.Enforce`, `certRepo.Revoke`, `path/file.py#Class.method`. An interface or one of its
methods works too.

**How calls resolve.** Indexing stores each call site with how its receiver is reached. A query follows that through
imports, declared types, fields, return types and, in Go, interface method sets. So `s.certs.Revoke()` finds the right
`Revoke`, and every caller comes with the line of the call. When the text doesn't show the receiver's type, the call goes
under `possible_callers`, never mixed in with the resolved ones. This covers Go (nested `go.mod` files included), Python and
TypeScript/JavaScript. Java, Kotlin and Rust calls still match by name.

**Not covered:** calls made through reflection, strings or `getattr`, pytest fixtures passed as parameters, and
object-literal methods in TypeScript (`const api = { list() {} }`).

**How sessions are told.** Framework agents: the operating contract. Built-in agents (`general-purpose`, `Explore`,
`Plan`): the SubagentStart card. The main session: the SessionStart hook and `CLAUDE.md`. `/diagnose`, `/hotfix` and
`/review` name the command to run. `tests/code-index-guidance.test.sh` keeps all of these in place. Measurements:
[docs/evals/code-index/README.md](evals/code-index/README.md).

## The TC gate and D-002 (warn first)

`gate` applies `tc-inventory.py`'s rules (it imports that file's parser, so the two must be the same version), plus
four stricter checks:

- `range_ids`: range-defined IDs
- `malformed_ids`: malformed ID cells
- `results_required`: results mode required
- `base_sha_required`: a diff base required

Per [D-002](DECISIONS.md), these four are **warnings** until the project enforces them:

```bash
python3 .claude/hooks/sdlc-graph.py warnings --phase N              # what would block under strict, per phase
python3 .claude/hooks/sdlc-graph.py policy                           # show agent_state/config/gate-policy.json
python3 .claude/hooks/sdlc-graph.py policy --strict                  # enforce all four
python3 .claude/hooks/sdlc-graph.py policy --strict-check range_ids  # enforce one
SDLC_TC_GATE=strict python3 .claude/hooks/sdlc-graph.py gate --phase N --summary   # one run
```

To move a project to strict mode: run `warnings --phase N` for every phase that has
`docs/design/phases/N/`, fix the spec rows it lists (or accept them), then `policy --strict`. `spec_writer`
writes new rows that never produce these warnings. Only existing specs are graded in warn mode.

## TC table format (one shared parser)

`tc-inventory.py` owns the table parser (`table_rows()`, `priority_tier()`, `split_row()`), and `sdlc-graph.py`
(spec tables and the BRD) and `acceptance-map.py` (the BRD) call it, so the three tools can't read a table
differently. The rules:

- The header is the row directly above a `|---|` line. Every row below it reads Priority and Tier **by header
  name**.
- A range row (`| TC-X-020..030 | … |`), a malformed-ID row or a `| **Section** | | |` divider is not a header,
  so the rows after it keep their Priority and Tier. Before this fix (2026-10-01) those rows fell back to
  MEDIUM with no tier.
- `\|` inside a cell is a literal pipe, code spans included. Write in-cell pipes as `\|`.
- Pipe lines with no `|---|` line have no header: MEDIUM, no tier. A table with no Priority column is MEDIUM.

When the fix landed, a read-only run over four real projects changed 559 rows in three of them (the fourth had none): 393 moved from MEDIUM to HIGH or
LOW, and the rest changed tier only. No ID was added or removed. `spec_writer` keeps the `|---|` line and escapes
in-cell pipes.

## Switching the index on or off for a project

```bash
python3 .claude/hooks/sdlc-graph.py index            # show the setting
python3 .claude/hooks/sdlc-graph.py index off        # on | off | auto, kept in agent_state/config/graph-policy.json
SDLC_INDEX=off claude                                # one session only
```

| Setting | Look-ups, briefs and the instructions to use them | Traceability (`tc`, `trace`, `orphans`), `split`, the gate |
|---|---|---|
| `on` | used | always work |
| `auto` (default) | used, at every project size: see the measurement below | always work |
| `off` | off: agents read the documents and search the code directly | always work |

There is no size limit in `auto`, because none was found: on a small calculator, 18 runs cost $11.93 with the index and $11.52 without
it, a difference too small to tell from chance, and the same planted bugs were found. Details: [docs/evals/index-size/README.md](evals/index-size/README.md).

## `find` is on, `status` is off by default

`find <question>` (alias `ask`) and `status` answer questions about the project.
`find` is **on**: agents use it to look things up in the requirements, plan, specs and decisions (`find "a; b; c"` runs several
searches in one call). In a measured planning run, half of the index misses were text searches in those documents, made
because this was switched off and no instruction named it. `interactive off` switches both off.

`status` ships **OFF**, and the main session isn't told to use `find` for one-off questions, because of this measurement:
We measured them on bigapp with 21 questions × 2 arms × 2 runs (84 runs) before deciding:

- The pre-set bar was a ≥20% drop in median tokens per question with no loss of accuracy.
- Median tokens rose **31.6%** instead (124,589 → 163,994).
- Accuracy was about the same (0.96 → 0.99).

Details: [docs/evals/graph-find/README.md](evals/graph-find/README.md). A command that is switched off prints
one line and exits 5. The pipeline commands are never affected.

To turn both on for one project, use any one of these:

```bash
startup-project-update.sh --project DIR --graph-interactive on
python3 .claude/hooks/sdlc-graph.py interactive on      # writes agent_state/config/graph-policy.json
SDLC_GRAPH_INTERACTIVE=1                                # env var: one run only
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `sdlc-graph: GRAPH UNAVAILABLE (…)` (exit 4) | sqlite could not open or write `agent_state/graph/graph.sqlite`: a read-only directory, a full disk, or a corrupt file. Agents fall back to reading specs whole and must say so. To rebuild, delete the generated files (`rm agent_state/graph/graph.sqlite*`), then run `python3 .claude/hooks/sdlc-graph.py build`. |
| `tc-inventory.py must sit beside sdlc-graph.py`, or an import/attribute error | A stale or missing `tc-inventory.py`. Run `startup-project-update.sh --project .`. |
| `graph preflight: FAIL` | `python3` is missing, older than 3.9, or has no sqlite3. On macOS run `xcode-select --install` or `brew install python`. On Linux, install the distro's `python3` package (pyenv builds need the sqlite dev headers). Until it is fixed, `verify-gate.sh` check (h) blocks phase gates. |
| `graph preflight: WARN … FTS5 no` | Only `find` ranking degrades. Use a Python whose sqlite has FTS5 (Homebrew, python.org, the distro's python3). |
| Graph looks stale | `python3 .claude/hooks/sdlc-graph.py build` does a full rebuild. The gate always rebuilds in full anyway. |
| Updater exits 1 | A hook was edited in the project. Read the printed diff, then either keep it, or re-run with `--force`. If the edit is a fix, upstream it to the framework. |
