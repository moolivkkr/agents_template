---
skill: decision-check
description: Test a decision that can be run (an algorithm, number format, query, parser, limit) before it goes into the plan — what the case set must cover, how to compare options, what to record
version: "1.0"
tags:
  - decisions
  - planning
  - evidence
  - core
---

# Test a decision before the plan depends on it

A wrong decision in the plan costs far more than a missing one: every agent builds it faithfully, and it is found after the
code, the tests and the reviews are done. In a measured build, a rounding rule had passed 1.6 million random cases while the spec was
written. All of them were sums only, or products only. The first review tried `1 - 1/3 - 1/3 - 1/3`, which mixes them,
and the rule was wrong. Three debates, 16% of the build's cost, and a round of fixes followed.

## When it applies

The decision can be run in a few lines, **and** a wrong choice would show in results users see or in stored data: how
numbers, money, dates or time zones are calculated; matching, ranking, parsing or merging rules; a query or lock pattern;
a limit or timeout. Choices of library, layout or naming don't need it.

## The case set

Write it before you pick an option, from what the requirements let a user do, not from what your option is good at:

1. **Every example in the requirements,** and what naturally follows each (use the result again, undo, repeat).
2. **Every kind of input,** and the kinds that have no exact form: thirds as well as decimals, daylight-saving days, combining characters.
3. **Combinations.** Take every pair of operations or features that can meet in one input, and chains of three or more. Testing each one
   alone is the usual mistake.
4. **The limits:** zero, negative, smallest, largest, just inside and just outside, and values that cancel out.
5. **Random cases that mix all of the above,** checked against an independent exact answer (BigInt fractions, a naive slow version, another
   tool), not against the same method. State which inputs the generator can't produce: that is where the rule is untested.

## Comparing options

- Run at least two options that work differently, and the simplest one that could do, on the same set.
- If your option fails a case, look for another option before adding a correction to it. A second correction is a sign that the method is wrong.
- A failure that no option avoids is a known limit. Write it down with one example.

## What to record

In the spec, next to the rule: the options tried, the case set by kind with the number of cases and failures per option, the known limits, and
what wasn't tested. The decision's rationale in `docs/DECISIONS.md` says the same in one line. "Passed every random check" without the
kinds of input isn't evidence. Turn the cases that separated the options into test cases (TC-*).
