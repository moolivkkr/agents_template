# Graphify vs our index vs plain search: measured 2026-12-25

> The index defects found here were fixed the same day. Newer results: [the fixed code index](../code-index/README.md).

**Result: both tools save tokens on "how is this code connected" questions, by about the same amount. Graphify is not
better than the index we already have (`sdlc-graph`), so it is not adopted.** This replaces the earlier conclusion,
which rested on one user's report. That report said Graphify costs more tokens; our measurement does not agree.

## Tokens and accuracy (108 sessions)

12 questions about code structure, 3 arms, 3 runs each, on two of our own repos (about 880K lines, mostly Go; about
520K lines, mostly Python). Model `claude-opus-5-6`, Claude Code 2.1.358, Graphify 0.9.133, code-only build.

| | Plain search | Graphify | sdlc-graph |
|---|---|---|---|
| Fully correct answers | 36/36 | 36/36 | 36/36 |
| Median tokens per question | 75,224 | 48,263 | 40,677 |
| Average change in tokens (95% interval) | | -22% (-43% to -3%) | -22% (-36% to -6%) |
| Average change in cost | | -26% (-43% to -8%) | -17% (-31% to -1%) |
| Average change in time | | -4% (-21% to +15%) | -16% (-29% to -3%) |
| Questions with fewer tokens than plain search | | 9 of 12 | 8 of 12 |

"Average change" is the geometric mean over questions; intervals are bootstrapped over questions and runs. With
21.7K tokens of extra fixed context per step, as in our real sessions, the savings are 19% and 21%.

Savings are largest for callers and callers-of-callers (up to 77%), and near zero or negative where one text search
already answers the question.

## Is the graph itself right?

Checked against the Go compiler tools (`gopls references`) on 76 randomly chosen exported functions and methods:

| | Graphify's graph | sdlc-graph |
|---|---|---|
| Functions: callers found / returned callers that are real | 100% / 98% | 95% / 98% |
| Methods: callers found / returned callers that are real | 29% / 99% | 91% / 11% |

- **Graphify misses calls made through interfaces.** It prints a text search beside the graph to cover the gap. The
  two together find everything, but only 10% of the call lines for methods are real.
- **sdlc-graph matches methods by name,** so it finds most callers but lists many false ones.
- **Imports:** asked who imports one module called `store` (12 files), Graphify mixed in other modules of that name,
  and sdlc-graph found 1. `from package import module` is not resolved: a bug to fix in our index.

The model checked the output against the source, which is why the answers were still right.

Building the index took 28-47 s with Graphify and 11-12 s with sdlc-graph.

## Why October's test said the opposite about sdlc-graph

October measured `find`, mostly on questions about requirements, decisions and status: +31.6% tokens. This test
measured mainly `consumers` and `impact` on code structure. Both results stand: use the index for structure and not as
a general search.

## Limits

- Questions only. Nobody has measured whether either tool makes building a feature faster or cheaper.
- 12 questions, written by the person running the test (an AI agent), who also graded them. Answer keys came from
  gopls, search and reading, before the runs. Required facts were checked by script; wrong extras by reading a sample.
- The tool instructions told the model to use the tool first, using Graphify's own wording for its arm.
- The accuracy check used Go only. gopls does not load build-tagged test files, so precision is slightly understated.
- Graphify's optional model-written document graph was not tested; it would cost tokens to build.
- Two earlier rounds (18 sessions) were discarded: in the first, CLAUDE.md did not load in an untrusted folder, so the
  tools were never used; in the second, plain search was denied `git grep`.

Harness: `scripts/eval-question-tokens.py`, with `--append-claude-md` and repeatable `--allow-bash` added for this test.
Questions and raw answers are not stored here because they describe private code.
