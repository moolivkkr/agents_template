# The fixed code index: measured 2026-12-25

**Result: the index now answers "how is this code connected" questions with about a third fewer tokens and a quarter
less time than plain search. It did not make building features faster.** It follows the
[Graphify comparison](../graphify/README.md), which found the defects fixed here.

## What was wrong and what changed

| Defect | Fix |
|---|---|
| Method calls matched by name, so most listed callers were false | Calls are resolved through imports, types, fields, return types and Go interfaces. Unclear ones are listed apart |
| `from package import module` was not resolved | Python, TypeScript and Go imports resolve, including nested `go.mod` files |
| Nested chi routes lost their path prefix | Full paths, and a new `flow` command from route to tables |
| The first query after an edit took 1.9 s on a large repo | About 0.3 s |
| Only some agents were told to use it | All agents, built-in agents and main sessions are told, with a test that keeps it so |

## Accuracy

Go, against `gopls references`. "After" is a fresh random sample of 72 symbols, not used while fixing.

| | Before (76 symbols) | After (72 symbols) |
|---|---|---|
| Functions: callers found / listed callers that are real | 95% / 98% | 99% / 100% |
| Methods: callers found / listed callers that are real | 91% / 11% | 96% / 100% |

The "after" check leaves out build-tagged files, which gopls does not load; the "before" check counted them as errors.
On the "before" sample, counted the old way, the fixed index scores 95% / 91% for methods.

TypeScript and Python were checked only against a word search: 95-96% found and 95-97% real for TypeScript. For Python
the score was 78% / 92%, and the differences inspected were mostly other functions with the same name.

## Questions about code (72 sessions)

The same 12 questions as the Graphify test, 3 runs each, `claude-opus-5-6`. All 72 answers contained every required fact,
checked by script.

| Change against plain search (95% interval) | Old index | Fixed index |
|---|---|---|
| Tokens | -22% (-36% to -6%) | **-34% (-50% to -13%)** |
| Cost | -17% (-32% to 0%) | **-27% (-44% to -6%)** |
| Time | -16% (-28% to -4%) | **-26% (-39% to -9%)** |

The two versions ran in separate batches, each with its own plain-search runs, and the intervals overlap. Two open-ended
questions cost more with the index (+16% and +36%): the sessions had the answer, then went on to read deployment files
and scripts.

## Building features (16 sessions)

Two changes to a large Go repo, each built 4 times per arm in a fresh clone, 4 sessions at a time. Every run passed
hidden tests, the related existing tests, and compilation of all packages with and without integration tests.

| Average per run (range) | Plain search | Fixed index |
|---|---|---|
| Dry-run option, handler to SQL: tokens | 938K (792K-1,133K) | 703K (583K-833K) |
| cost | $1.56 | $1.28 |
| time | 267 s | 271 s |
| Replace one shared function: tokens | 523K (406K-650K) | 601K (512K-686K) |
| cost | $0.89 | $0.94 |
| time | 347 s | 354 s |

Tokens fell 25% on the change that crosses layers and rose 15% on the one a single text search answers. Time did not
change. Each session used the index once.

## Limits

- Four runs per cell show a direction, not a precise figure. Both changes were small, in one Go repo, with one agent.
- The full `/develop` pipeline was not timed, before or after.
- The questions, tasks and checks were written by the AI agent that made the fix.
- Reflection, calls by string, pytest fixtures and TypeScript object-literal methods are not resolved. Java, Kotlin and
  Rust still match by name.
- Questions, tasks and answers are not stored here because they describe private code.
