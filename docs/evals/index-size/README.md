# Is a small project better off without the index? Measured 2026-12-26

**Result: no. On a small calculator (750 lines of code, about 40,000 tokens of documents) the index neither saved nor cost money
that this test could detect.** `auto` therefore uses the index at every size, and `off` is there for a project that wants it.

Three agents, three runs each with the index on and off (`SDLC_INDEX`), 18 runs, `claude-opus-5-6` for the agents, framework `f3abce5`.
Off means no look-ups, no briefs and no instructions to use them.

| Agent | Task | Cost on → off | Time on → off | Input tokens | Quality on | Quality off |
|---|---|---|---|---|---|---|
| Developer | Build the engine from its specification | $1.08 → $1.09 | 163 → 189 s | +25% | 112 of 113 hidden tests, each run | 113 of 113, each run |
| Reviewer | Review code with 14 planted bugs | $1.19 → $1.21 | 151 → 205 s | +33% | 14 of 14, each run | 14 of 14, each run |
| Unit tester | Test code with 9 planted bugs it could reach | $1.70 → $1.54 | 370 → 391 s | −13% | 9 of 9, each run | 9 of 9, each run |
| **All 18 runs** | | **$11.93 → $11.52 (−3%)** | 2,053 → 2,357 s of agent time (+15%) | | | |

"Input tokens" is off compared with on, and includes tokens read again from the cache, which are cheap. That is why more input didn't cost more.

- **The time difference is not solid.** One reviewer run without the index took 307 s against 142 and 167 s for the other two. It accounts for about
  half of the total difference.
- **One quality difference is unexplained.** All three developers with the index failed the same hidden test (10^308 + 10^308 must be an
  overflow, not 0); none without it did. The rule was in their brief word for word, so nothing was left out. The keys can't
  produce such a number. With three runs a side this can be chance; look for it again in the next developer test.

## Limits

- Three runs a side: a difference of about 10% in cost would not be visible.
- The bugs were too easy to separate the two: every run found all of them.
- Three agents of one phase, not a whole build, and no saving in the main session was measured.
- Not tested on a large project in this form. There, the [code index test](../code-index/README.md) found 34% fewer tokens on questions about code.
