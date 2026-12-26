#!/usr/bin/env python3
"""index-usage.py PROJECT [--compare OTHER] [--since ISO] [--agents] [--json]: was the project index used at every step,
what did each miss cost, and what does the index save? Read from the session logs, not from what agents say.

A MISS is one of:
  no brief    a phase agent started without the brief its role has            unread   it got one and didn't open it all
                                                                                       (or its output was cut off)
  re-read     it opened a whole document that its brief already quotes        whole    it opened a whole planning document
                                                                                       that no brief gave it (a gap in the brief)
  text        it searched the requirements, plan or spec documents by text    code     it searched the code for a name that the
                                                                                       index knows (use consumers / impact / flow)
Counted apart ("pattern"): a document search the index can't answer, for a pattern (^| TC-[0-9]+) or a count.
Not a miss: searching logs, configuration, framework files or by pattern (secrets, TODO); agents that write or compare whole
documents by design (NO_BRIEF in sdlc-graph.py); a document the agent wrote itself.
Cost: the tokens the miss brought in (characters / 4), and again for every later turn that sends them along ("carried").
Exit 1 when an agent didn't open its brief, or re-read more than 8 KB of documents that its brief already held."""
import argparse, collections, datetime, glob, importlib.util, json, os, re, sqlite3, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DOC = re.compile(r"(docs/BRD\.md|docs/IMPLEMENTATION_GUIDELINES\.md|docs/DECISIONS\.md|docs/PROJECT_FACTS\.md|docs/design/phases/\d+/[\w./-]+\.md)")
BRIEF = re.compile(r"agent_state/(?:graph/briefs/phase-(\d+)|phases/(\d+)/briefs)/\w+(?:-\d+)?\.md")
MISSES = ("no brief", "unread", "re-read", "whole", "text", "code")
STEPS = {
    "1 init": "brd_agent brd_analyzer brd_interviewer brd_writer impl_guidelines_agent requirements_brd_reconciler agent_factory codebase_mapper",
    "2 discuss": "phase_assumptions_analyzer decision_researcher",
    "3 plan": "project_planner spec_writer threat_model_agent spec_verifier brd_spec_reconciler plan_goal_verifier adr_agent",
    "4 design": "ux_designer wireframe_generator design_quality_reviewer",
    "5 build": "backend_audit_agent ui_audit_agent backend_developer api_developer ui_developer mobile_developer database_agent migration_agent solution_selector",
    "6 test": "unit_test_agent integration_test_agent ui_test_agent mobile_test_agent e2e_orchestrator mobile_e2e_orchestrator test_runner manual_test_agent acceptance_test_agent performance_agent system_test_agent",
}
STEP_OF = {a: s for s, v in STEPS.items() for a in v.split()}


def roles():
    for p in (os.path.join(HERE, "../.claude/hooks/sdlc-graph.py"), os.path.join(HERE, "../../hooks/startup/sdlc-graph.py")):
        if os.path.exists(p):
            sys.path.insert(0, os.path.dirname(p))
            spec = importlib.util.spec_from_file_location("sdlc_graph", p); m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            return set(m.BRIEF_PARTS), set(m.NO_BRIEF)
    return set(), set()


def symbols(root):
    """Names defined in the project's own (not test) code, from its index."""
    p = os.path.join(root, "agent_state/graph/graph.sqlite")
    try:
        q = sqlite3.connect(f"file:{p}?mode=ro", uri=True).execute("SELECT DISTINCT name, file FROM nodes WHERE kind IN ('symbol','type')")
        return {n for n, f in q if n and len(n) > 3 and not re.search(r"(^|/)(tests?|e2e|__tests__)/|\.(test|spec)\.|_test\.", f)}
    except sqlite3.Error:
        return set()


def text(r):
    return r if isinstance(r, str) else " ".join(x.get("text", "") for x in r or [] if isinstance(x, dict))


def parts_of(cmd, root):
    """[(command, folder relative to the project, reads a pipe)]"""
    base = ""
    for m in re.finditer(r"(\|\||&&|[;\n|]|^)((?:'[^']*'|\"[^\"]*\"|\\.|[^;\n|&'\"\\]|&(?!&))+)", re.sub(r"<<-?\s*['\"]?(\w+)['\"]?.*?\n\1\b", " <<X", cmd, flags=re.S)):
        p = m.group(2).strip()
        c = re.match(r"cd\s+[\"']?([^\s\"']+)", p)
        if c:
            base = os.path.relpath(c.group(1), root) if c.group(1).startswith("/") else os.path.join(base, c.group(1))
        yield p, base, m.group(1) == "|"


def docs_in(s, base):
    return DOC.findall(s) or [d for a in s.split() for d in DOC.findall(os.path.normpath(os.path.join(base, a.strip("\"'"))))]


def calls(tool, inp, root, known):
    """What one tool call did: [(kind, what)], kind = whole | text | code | index."""
    if tool == "Read":
        return [] if inp.get("limit") or inp.get("offset") else [("whole", d) for d in DOC.findall(inp.get("file_path", ""))]
    if tool == "Grep":
        cmd = f"grep '{inp.get('pattern', '')}' {inp.get('path') or 'src'}"
    else:
        cmd = inp.get("command", "") if tool == "Bash" else ""
    out = []
    for p, base, piped in parts_of(cmd, root):
        if re.match(r"(cat|less|more)\s", p) and "<<" not in p and ">" not in p.replace("2>", ""):
            out += [("whole", d) for d in docs_in(p, base)]
        m = re.search(r"sdlc-graph\.py[\"']?\s+(?:--\S+\s+)*([a-z][a-z-]+)([^>]*)", p)
        if m and m.group(1) not in ("build", "hooks", "init"):
            out.append(("index", m.group(1) + m.group(2).rstrip()))
        g = re.match(r"(?:git\s+)?(?:grep|rg|egrep)\s+(.*)", p, re.S)
        if not g or piped:
            continue
        pat = re.search(r"'([^']*)'|\"([^\"]*)\"|(?<=\s)([^-\s]\S*)", " " + g.group(1))
        pat = next((x for x in pat.groups() if x), "") if pat else ""
        rest = g.group(1).replace(pat, " ", 1)
        if ".claude/" in rest or "node_modules" in rest:
            continue
        names = [re.sub(r"\\b|[()^$\\]", "", x) for x in re.split(r"\\?\|", pat)]
        if docs_in(rest, base) or re.search(r"docs/(design/phases|BRD)", rest):
            # \\b, | and escapes are plain words; anything else, or -c / -L / -v, lists or counts by pattern
            plain = re.sub(r"\\.|[|()\[\]$]", "", pat) if re.search(r"\[[^\]]*-[^\]]*\]", pat) is None else "^"
            by_pat = bool(re.search(r"[\^+*{}]|\.\*", plain)) or bool(re.match(r"(?:\S*\s+)*?-\w*[cLv]\w*\s", g.group(1)))
            out.append(("pattern" if by_pat else "text", f"{pat[:60]} in {' '.join(dict.fromkeys(docs_in(rest, base))) or 'docs/'}"))
        elif all(re.fullmatch(r"\w+", x) for x in names) and set(names) & known and not re.search(r"\.(log|txt|json|xml|md|out)\b", rest):
            out.append(("code", ", ".join(sorted(set(names) & known))))
    return out


def ts(s):
    try:
        return datetime.datetime.fromisoformat((s or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def scan(f, root, agent, known, due, exempt, main=False):
    """Rows of one log: one per agent, or one per command for the main session."""
    rows, cur, uses, done, sent = [], None, {}, set(), {}

    def new(step):
        r = {"agent": agent, "step": step, "phase": None, "start": None, "brief": [], "due_tok": 0, "read_brief": False, "brief_tok": 0, "quoted_tok": 0, "held": {}, "miss": [],
             "by_design": 0, "pattern": 0, "index": [], "tok": 0, "turns": [], "in": {}, "wrote": ""}
        rows.append(r); return r
    cur = new("main: start" if main else STEP_OF.get(agent, "7 review" if agent in due else "8 other"))
    for l in open(f, errors="replace"):
        if "BRIEF " in l and not cur["read_brief"] and not main and "Several agents with your role" not in l:
            for m in BRIEF.finditer(l):
                size = re.search(r"\(~([\d,]+) tokens\)", l[m.end():m.end() + 400])
                cur["due_tok"] = int(size.group(1).replace(",", "")) if size else 0
                if m.group(0) not in cur["brief"]:
                    cur["brief"].append(m.group(0)); cur["phase"] = int(m.group(1) or m.group(2))
        try:
            e = json.loads(l)
        except ValueError:
            continue
        cur["start"] = cur["start"] or e.get("timestamp")
        g = e.get("message") or {}
        if e.get("type") == "assistant" and g.get("id"):
            sent[g["id"]] = ts(e.get("timestamp"))              # calls run once the whole message is written, a long Write included
        if g.get("usage") and g.get("id"):
            if g["id"] not in cur["in"]:
                cur["turns"].append(g["id"])
            cur["in"][g["id"]] = sum(g["usage"].get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        for b in g.get("content") if isinstance(g.get("content"), list) else []:
            if b.get("type") == "tool_use" and b["id"] not in uses:
                uses[b["id"]] = (b["name"], b.get("input") or {}, g.get("id"))
                if main and b["name"] == "Skill":
                    s = (b["input"].get("skill") or "").split(":")[-1]; ph = re.search(r"--phase[= ](\d+)", b["input"].get("args") or "")
                    cur = new("main: " + s); cur["phase"] = int(ph.group(1)) if ph else None; cur["start"] = e.get("timestamp")
            if b.get("type") != "tool_result" or b.get("tool_use_id") not in uses or b["tool_use_id"] in done:
                continue                                        # the log repeats some results: count each once
            done.add(b["tool_use_id"])
            n, i, mid = uses[b["tool_use_id"]]; t0 = sent.get(mid, 0)
            t = text(b.get("content")); tok = len(t) // 4; cur["tok"] += tok
            s = str(i.get("command", "")) + str(i.get("file_path", ""))
            if BRIEF.search(s) or re.search(r"\bbriefs/(?:phase-\d+/)?\w+(?:-\d+)?\.md", s):
                cur["read_brief"] = True; cur["brief_tok"] += tok
                if not cur["brief"] and BRIEF.search(s):       # one of several offered, one per component
                    cur["brief"].append(BRIEF.search(s).group(0))
                for m in re.finditer(r"## (docs/\S+\.md|agent_state/\S+\.md)( \(lines)?", t):
                    cur["held"][m.group(1)] = "part" if m.group(2) else "whole"
                secs = re.split(r"(?m)^(?:\s*\d+[\t→])?## (?=docs/|agent_state/|Your )", t)[1:]
                cur["quoted_tok"] += sum(len(re.sub(r"(?m)^\s*(\d+[\t→])?(\d+\| ?)?", "", x)) for x in secs if not x.startswith("Your ")) // 4
            acts = calls(n, i, root, known)
            for kind, what in acts:
                if kind == "index":
                    cur["index"].append({"cmd": what, "tok": tok // max(1, len(acts)), "sec": round(max(0, ts(e.get("timestamp")) - t0), 1) if len(acts) == 1 else None,
                                         "failed": bool(b.get("is_error")) or bool(re.match(r"\s*(sdlc-graph: |usage:|Traceback)", t))})
                    continue
                cost = tok if len(acts) == 1 else tok // len(acts)
                if kind == "pattern":
                    cur["pattern"] += 1; continue
                if kind == "whole":
                    p = os.path.join(root, what)
                    cost = min(os.path.getsize(p) // 4 if os.path.exists(p) else tok, tok)
                    must = what in ("docs/PROJECT_FACTS.md", "docs/DECISIONS.md") and what not in cur["held"]      # ground truth: always read in full
                    if must or agent in exempt or os.path.basename(what) in cur["wrote"]:
                        cur["by_design"] += 1; continue
                    kind = "re-read" if what in cur["held"] else "whole"
                elif agent in exempt or (kind == "text" and all(os.path.basename(d) in cur["wrote"] for d in DOC.findall(what)) and DOC.search(what)):
                    cur["by_design"] += 1; continue
                cur["miss"].append({"kind": kind, "what": what, "tok": cost, "turn": len(cur["turns"])})
            if n in ("Write", "Edit") or re.search(r">\s*\S*\.md|write_text|open\([^)]*['\"]w", s):
                cur["wrote"] += " " + s
    for r in rows:
        for m in r["miss"]:
            m["carried"] = m["tok"] * max(0, len(r["turns"]) - m.pop("turn"))
        if agent in due and not main:
            if not r["brief"]:
                r["miss"].insert(0, {"kind": "no brief", "what": "", "tok": 0, "carried": 0})
            elif not r["read_brief"]:
                r["miss"].insert(0, {"kind": "unread", "what": r["brief"][0], "tok": 0, "carried": 0})
        if r["read_brief"] and r["brief_tok"] < 0.35 * r["due_tok"]:      # brief_tok counts 4 characters a token, the brief's own label 2: less than 70% came back
            r["read_brief"] = False
            r["miss"] = [m for m in r["miss"] if m["kind"] != "no brief"] + [{"kind": "unread", "what": f"{2 * r['brief_tok']} of {r['due_tok']} tokens came back", "tok": 0, "carried": 0}]
        r["turns"], r["input"] = len(r["turns"]), sum(r["in"].values())
        r["full_tok"] = sum(os.path.getsize(os.path.join(root, d)) // 4 for d in r["held"] if os.path.exists(os.path.join(root, d)))
        # an index answer that wasn't enough: the same name searched by text in the same run
        asked = " ".join(q["cmd"] for q in r["index"])
        r["followed_up"] = sum(m["kind"] == "code" and any(re.search(rf"\b{re.escape(x)}\b", asked) for x in m["what"].split(", ")) for m in r["miss"])
        del r["in"], r["wrote"]
    return [r for r in rows if r["turns"]]


def load(project, logs=None, since=""):
    root = os.path.abspath(project)
    logs = logs or os.path.expanduser("~/.claude/projects/") + re.sub(r"[^A-Za-z0-9]", "-", root)
    due, exempt = roles(); known = symbols(root); rows = []
    for f in glob.glob(logs + "/*/subagents/**/agent-*.jsonl", recursive=True):
        try:
            j = json.load(open(f[:-6] + ".meta.json"))
        except (OSError, ValueError):
            j = {}
        for r in scan(f, root, j.get("agentType", "?").split(":")[-1], known, due, exempt):
            r["task"] = j.get("description", "")
            if re.match(r"re-?(check|verif|review|run|audit)", r["task"], re.I):   # a second look reads its own report and the diff, not the brief
                r["miss"] = [m for m in r["miss"] if m["kind"] != "unread"]
            m = re.search(r"phase (\d+)", r["task"], re.I)
            r["phase"] = r["phase"] or (int(m.group(1)) if m else None); rows.append(r)
    for f in glob.glob(logs + "/*.jsonl"):
        for r in scan(f, root, "main session", known, due, exempt, main=True):
            r["task"] = r["step"][6:]; rows.append(r)
    rows = sorted((r for r in rows if (r["start"] or "") >= since), key=lambda r: r["start"] or "")
    ph = 0
    for r in rows:                                          # a step with no phase in its name belongs to the phase under way
        ph = max(ph, r["phase"] or 0)
        r["phase"] = 0 if r["step"] in ("1 init", "main: init") else r["phase"] or (ph if r["step"] in ("main: start", "main: autonomous") else ph or 1)
    return rows


def group(rows):
    g = collections.OrderedDict()
    for r in sorted(rows, key=lambda r: (r["phase"], r["step"].startswith("main"), r["step"])):
        g.setdefault((r["phase"], r["step"]), []).append(r)
    return g


def sums(rs):
    c = collections.Counter(m["kind"] for r in rs for m in r["miss"])
    return {"runs": len(rs), "misses": {k: c[k] for k in MISSES}, "missed": sum(c.values()),
            "used": sum(r["read_brief"] + len(r["index"]) for r in rs), "pattern": sum(r["pattern"] for r in rs), "miss_tok": sum(m["tok"] for r in rs for m in r["miss"]),
            "carried": sum(m["carried"] for r in rs for m in r["miss"]), "read_tok": sum(r["tok"] for r in rs), "input": sum(r["input"] for r in rs)}


def efficiency(rows):
    b = [r for r in rows if r["read_brief"]]; q = [x for r in rows for x in r["index"]]; s = sorted(x["sec"] for x in q if x["sec"] is not None)
    return {"briefs_read": len(b), "brief_tok": sum(r["brief_tok"] for r in b), "quoted_tok": sum(r["quoted_tok"] for r in b), "source_docs_tok": sum(r["full_tok"] for r in b), "queries": len(q),
            "query_tok": sum(x["tok"] for x in q), "query_failed": sum(x["failed"] for x in q), "query_median_s": s[len(s) // 2] if s else None,
            "followed_up": sum(r["followed_up"] for r in rows)}


def report(rows):
    print(f"{'phase and step':24}{'runs':>5}{'used':>6}{'missed':>7}  " + "".join(f"{k:>9}" for k in MISSES) + f"{'cost k':>8}{'carried k':>10}{'read k':>8}{'input k':>9}")
    line = lambda name, x: print(f"{name:24}{x['runs']:5}{x['used']:6}{x['missed']:7}  " + "".join(f"{x['misses'][k] or '-':>9}" for k in MISSES)
                                 + f"{x['miss_tok'] / 1000:8.1f}{x['carried'] / 1000:10.0f}{x['read_tok'] / 1000:8.0f}{x['input'] / 1000:9.0f}")
    for (p, s), rs in group(rows).items():
        line(f"{p or '-'}  {s}", sums(rs))
    t = sums(rows); line("TOTAL", t)
    e = efficiency(rows)
    print(f"\nused the index {t['used']} of {t['used'] + t['missed']} times it could ({100 * t['used'] // max(1, t['used'] + t['missed'])}%); "
          f"misses are {100 * (t['miss_tok'] + t['carried']) / max(1, t['input']):.1f}% of all input tokens; "
          f"{t['pattern']} more document searches were pattern checks or counts, which only a text search can do")
    if e["briefs_read"]:
        k = lambda x: f"{e[x] / e['briefs_read'] / 1000:.1f}k"
        print(f"briefs: {e['briefs_read']} read, {k('brief_tok')} tokens each: {k('quoted_tok')} quoted from documents that are {k('source_docs_tok')} in full "
              f"({100 - 100 * e['quoted_tok'] / max(1, e['source_docs_tok']):.0f}% left out), the rest is the index's work list and line numbers")
    if e["queries"]:
        print(f"index queries: {e['queries']}, {e['query_tok'] / e['queries'] / 1000:.1f}k tokens and {e['query_median_s'] or 0} s each (median), "
              f"{e['query_failed']} failed, {e['followed_up']} followed by a text search for the same name")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project"); ap.add_argument("--compare", help="another project, for example the same work on an older framework")
    ap.add_argument("--since", default=""); ap.add_argument("--json", action="store_true"); ap.add_argument("--agents", action="store_true", help="also list every miss")
    ap.add_argument("--logs", help="session log folder (default: this project's folder in ~/.claude/projects)")
    a = ap.parse_args()
    rows = load(a.project, a.logs, a.since)
    if not rows:
        print("no session logs for " + a.project); return 2
    bad = [(r, [m for m in r["miss"] if m["kind"] == "unread"], [m for m in r["miss"] if m["kind"] == "re-read"]) for r in rows]
    bad = [x for x in bad if x[1] or sum(m["tok"] for m in x[2]) > 2000]
    if a.json:
        print(json.dumps({"runs": rows, "steps": [{"phase": p, "step": s, **sums(rs)} for (p, s), rs in group(rows).items()],
                          "total": sums(rows), "efficiency": efficiency(rows), "problems": len(bad)}, indent=1)); return int(bool(bad))
    report(rows)
    if a.agents:
        print()
        for r in rows:
            for m in sorted(r["miss"], key=lambda m: -m["tok"]):
                print(f"{r['phase']} {r['step']:18}{r['agent'][:27]:28}{m['kind']:9}{m['tok']:6} tok  {m['what'][:110]}")
    if a.compare:
        o = load(a.compare); print(f"\n{'per agent run, by step':24}{'missed':>15}{'read k tokens':>22}{'input k tokens':>22}{'turns':>16}")
        A, B = ({k: rs for k, rs in group(x).items()} for x in (o, rows))
        avg = lambda rs, f: sum(map(f, rs)) / len(rs)
        for k in [k for k in A if k in B]:
            print(f"{k[0] or '-'}  {k[1]:21}" + "".join(f"{avg(A[k], f):{w}.1f} → {avg(B[k], f):<6.1f}" for f, w in (
                (lambda r: len(r["miss"]), 7), (lambda r: r["tok"] / 1000, 13), (lambda r: r["input"] / 1000, 13), (lambda r: r["turns"], 7))))
    for r, un, again in bad:
        print(f"PROBLEM {r['agent']} ({r['task']}): " + ("brief not read" if un else "re-read " + ", ".join(m["what"] for m in again)))
    return int(bool(bad))


if __name__ == "__main__":
    sys.exit(main())
