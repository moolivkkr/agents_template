#!/usr/bin/env python3
"""plan-tasks.py — turn PHASE_PLAN.md's "Task graph" table into batches that are safe to run in parallel.

  plan-tasks.py --phase N [--json]      (or --file PATH)

The table (written by project_planner, one row per implementation task):

  | Task | Agent | Files | Depends on |
  | T1 | database_agent | docs/design/database.md | - |
  | T4 | ui_developer | web/src/** | T1 |

Two tasks share a batch only when neither depends on the other and no file or folder they own overlaps.
Batches run in order. Inside a batch, results are merged in table order with a build check after each merge.
Exit: 0 ok · 1 the table is invalid (cycle, unknown dependency, a task with no files) · 2 no table found.
"""
import argparse, json, re, sys


def parse(text):
    m = re.search(r"^#+\s*Task graph\b.*?$(.*?)(?=^#+\s|\Z)", text, re.M | re.S | re.I)
    if not m:
        return None
    rows = [[c.strip().strip("`") for c in l.strip().strip("|").split("|")]
            for l in m.group(1).splitlines() if l.strip().startswith("|")]
    if len(rows) < 2:
        return None
    head = [h.lower() for h in rows[0]]
    try:
        ix = [head.index(k) for k in ("task", "agent", "files", "depends on")]
    except ValueError:
        return None
    split = lambda s: [x.strip().strip("`") for x in re.split(r"[,;]|<br>", s) if x.strip(" `-—")]
    return [{"task": r[ix[0]], "agent": r[ix[1]], "files": split(r[ix[2]]), "deps": split(r[ix[3]])}
            for r in rows[1:] if len(r) > max(ix) and not set("".join(r)) <= set("-: ")]


def prefix(glob):
    """The fixed folder/file part of a path or glob, as path segments."""
    parts = []
    for seg in glob.lstrip("./").rstrip("/").split("/"):
        if any(c in seg for c in "*?[{"):
            break
        parts.append(seg)
    return parts


def overlap(a, b):
    for x in a["files"]:
        for y in b["files"]:
            p, q = prefix(x), prefix(y)
            n = min(len(p), len(q))
            if p[:n] == q[:n]:                         # same path, or one contains the other
                return f"{x} / {y}"
    return None


def plan(tasks):
    errors, ids = [], [t["task"] for t in tasks]
    for i in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"task {i} is listed twice")
    for t in tasks:
        errors += [f"{t['task']} depends on unknown task {d}" for d in t["deps"] if d not in ids]
        if not t["files"]:
            errors.append(f"{t['task']} lists no files: without them an overlap can't be ruled out")
    if errors:
        return [], [], errors
    batches, notes, done, left = [], [], set(), list(tasks)
    while left:
        ready = [t for t in left if set(t["deps"]) <= done]
        if not ready:
            return [], [], ["dependency cycle among " + ", ".join(t["task"] for t in left)]
        batch = []
        for t in ready:
            hit = next(((o, w) for o in batch for w in [overlap(o, t)] if w), None)
            if hit:
                notes.append(f"{t['task']} waits for {hit[0]['task']}: both own {hit[1]}")
            else:
                batch.append(t)
        batches.append(batch)
        done |= {t["task"] for t in batch}
        left = [t for t in left if t["task"] not in done]
    return batches, notes, []


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phase"); ap.add_argument("--file"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not (a.phase or a.file):
        ap.error("give --phase or --file")
    path = a.file or f"docs/design/phases/{a.phase}/PHASE_PLAN.md"
    try:
        tasks = parse(open(path).read())
    except OSError as e:
        print(f"plan-tasks: {e}", file=sys.stderr); return 2
    if not tasks:
        print(f"plan-tasks: no 'Task graph' table in {path}; run the implementation steps in order", file=sys.stderr)
        return 2
    batches, notes, errors = plan(tasks)
    if a.json:
        print(json.dumps({"batches": batches, "notes": notes, "errors": errors}, indent=1))
    else:
        for i, b in enumerate(batches, 1):
            print(f"batch {i}{' (parallel)' if len(b) > 1 else ''}: " + ", ".join(f"{t['task']} {t['agent']}" for t in b))
        for n in notes: print("note: " + n)
        for e in errors: print("ERROR: " + e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
