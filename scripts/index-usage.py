#!/usr/bin/env python3
"""index-usage.py PROJECT [--since ISO] [--json]: did the agents use the project index? Read from their session logs.

Per agent: the brief it was given and whether it read it, whole planning documents it read although the brief holds them,
index queries, text searches, and how much it read through tools. Exit 1 when an agent got a brief and didn't read it, or
re-read more than 8 KB of documents that its brief already held."""
import argparse, glob, json, os, re, sys

DOC = re.compile(r"(docs/BRD\.md|docs/IMPLEMENTATION_GUIDELINES\.md|docs/DECISIONS\.md|docs/PROJECT_FACTS\.md|docs/design/phases/\d+/[\w./-]+\.md)")


def text(r):
    return r if isinstance(r, str) else " ".join(x.get("text", "") for x in r or [] if isinstance(x, dict))


def whole(tool, inp, root):
    """Documents a call reads in full, as project paths."""
    if tool == "Read":
        return [] if inp.get("limit") or inp.get("offset") else DOC.findall(inp.get("file_path", ""))
    out = []
    cmd, base = inp.get("command", ""), ""
    for part in re.split(r"&&|\|\||[;\n|]", cmd):
        part = part.strip()
        m = re.match(r"cd\s+(\S+)", part)
        if m:
            base = os.path.relpath(m.group(1), root) if m.group(1).startswith("/") else m.group(1)
        if re.match(r"(cat|less|more)\s", part) and "<<" not in part:
            for a in part.split()[1:]:
                out += DOC.findall(a) or DOC.findall(os.path.normpath(os.path.join(base, a)))
    return out


def scan(f, root):
    d = {"brief": [], "read_brief": False, "again": {}, "docs": {}, "index": 0, "search": 0, "kb": 0.0, "turns": set(), "in": {}}
    uses, brief_docs, start = {}, {}, None
    for l in open(f, errors="replace"):
        for m in re.findall(r"agent_state/(?:graph/briefs/phase-\d+|phases/\d+/briefs)/\w+(?:-\d+)?\.md", l) if "BRIEF " in l else []:
            if m not in d["brief"] and not d["read_brief"]:
                d["brief"].append(m)
        try:
            e = json.loads(l)
        except ValueError:
            continue
        start = start or e.get("timestamp")
        g = e.get("message") or {}
        if g.get("usage") and g.get("id"):
            u = g["usage"]
            d["in"][g["id"]] = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        for b in g.get("content") if isinstance(g.get("content"), list) else []:
            if b.get("type") == "tool_use":
                uses[b["id"]] = (b["name"], b.get("input") or {})
            if b.get("type") != "tool_result" or b.get("tool_use_id") not in uses:
                continue
            n, i = uses[b["tool_use_id"]]
            t = text(b.get("content")); d["kb"] += len(t) / 1000
            s = i.get("command", "") + i.get("file_path", "")
            if re.search(r"briefs/(?:phase-\d+/)?\w+(?:-\d+)?\.md", s):
                d["read_brief"] = True
                for m in re.finditer(r"## (docs/\S+\.md)( \(lines)?", t):
                    if not m.group(2):
                        brief_docs[m.group(1)] = 1
            d["index"] += len(re.findall(r"sdlc-graph\.py", s))
            d["search"] += bool(re.search(r"(^|[;&|\n]\s*)(grep|rg|git grep)\b", s))
            for doc in whole(n, i, root):
                p = os.path.join(root, doc)
                kb = os.path.getsize(p) / 1000 if os.path.exists(p) else 0
                (d["again"] if doc in brief_docs else d["docs"])[doc] = round(kb, 1)
    d["start"], d["turns"], d["input_k"] = start, len(d["in"]), round(sum(d["in"].values()) / 1000)
    del d["in"]
    return d


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project"); ap.add_argument("--since", default=""); ap.add_argument("--json", action="store_true")
    ap.add_argument("--logs", help="session log folder (default: this project's folder in ~/.claude/projects)")
    a = ap.parse_args()
    root = os.path.abspath(a.project)
    logs = a.logs or os.path.expanduser("~/.claude/projects/") + re.sub(r"[^A-Za-z0-9]", "-", root)
    rows = []
    for f in glob.glob(logs + "/*/subagents/**/agent-*.jsonl", recursive=True):
        try:
            j = json.load(open(f[:-6] + ".meta.json"))
        except (OSError, ValueError):
            j = {}
        d = scan(f, root)
        if d["turns"] and (d["start"] or "") >= a.since:
            rows.append({"agent": j.get("agentType", "?"), "task": j.get("description", ""), **d})
    rows.sort(key=lambda r: r["start"] or "")
    if not rows:
        print("no agent logs in " + logs); return 2
    bad = [r for r in rows if (r["brief"] and not r["read_brief"]) or sum(r["again"].values()) > 8]
    if a.json:
        print(json.dumps({"agents": rows, "problems": len(bad)}, indent=1)); return int(bool(bad))
    print(f"{'agent':28}{'task':30}{'brief':>7}{'re-read KB':>11}{'other docs KB':>14}{'index':>6}{'search':>7}{'read KB':>8}{'turns':>6}{'input k':>8}")
    for r in rows:
        b = "read" if r["brief"] and r["read_brief"] else "UNREAD" if r["brief"] else "-"
        print(f"{r['agent'][:27]:28}{r['task'][:29]:30}{b:>7}{sum(r['again'].values()):11.0f}{sum(r['docs'].values()):14.0f}{r['index']:6}{r['search']:7}{r['kb']:8.0f}{r['turns']:6}{r['input_k']:8}")
    n = len(rows)
    print(f"\n{sum(bool(r['brief']) for r in rows)} of {n} agents got a brief, {sum(r['read_brief'] for r in rows)} read it; "
          f"average per agent: {sum(r['kb'] for r in rows) / n:.0f} KB read, {sum(r['turns'] for r in rows) / n:.1f} turns, {sum(r['input_k'] for r in rows) / n:.0f}k input tokens")
    for r in bad:
        print(f"PROBLEM {r['agent']} ({r['task']}): " + ("brief not read" if r["brief"] and not r["read_brief"] else "re-read " + ", ".join(r["again"])))
    return int(bool(bad))


sys.exit(main())
