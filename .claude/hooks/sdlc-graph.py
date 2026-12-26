#!/usr/bin/env python3
"""sdlc-graph.py — the project's artifact + traceability graph, and the deterministic TC gate.

Built by scripts, never by an LLM, from files the pipeline already writes: the requirements/ source documents
(.md/.markdown/.txt/.rst; FR → source edges from the BRD's Source column or `Source:` lines), docs/BRD.md, PHASE_PLAN.md and
every spec / wireframe / contract under docs/design/phases/N/, docs/design/stitch.json, migrations, source and
test code, agent_state/phases/N/{roster.json,execution.jsonl,reports/*}, reconciliation reports,
docs/DECISIONS.md and docs/PROJECT_FACTS.md. Stored in agent_state/graph/graph.sqlite with a deterministic
JSONL export (graph.jsonl). Python 3.9+ standard library only.

Usage: sdlc-graph.py [--root DIR] [--graph-dir DIR] [--json] [--max-tokens N] [--limit N] [--full]
                     [--no-refresh] <command> ...

  build [--incremental]                  full rebuild (default) or re-index only changed files (per-file
                                         sha256, candidates from git diff + status + stat changes)
  stats                                  node / edge counts by kind
  tc --phase N [--tier T] [--status S] [--priority HIGH,MEDIUM] [--results F ...] [--source]
     [--diff-base SHA] [--out F] [--spec-only]
                                         the phase's TC inventory: ID, priority, tier, spec file:line,
                                         section, covering tests, result. S = todo|done|missing|failing|all.
                                         --out F writes the whole inventory (tc-inventory.py's JSON shape plus
                                         the graph checks; exit 1 unless PASS); --spec-only --out F writes
                                         {id: priority} incl. range-defined IDs (the results converters' input)
  context --agent ROLE --phase N         an agent's work list: its TC rows (todo/done), the ONLY spec
                                         sections to read (file:start-end), endpoints, tables, screens,
                                         code targets with spans. Use instead of reading specs/ whole.
                                         Test roles get their tier's rows; developers, verifiers, auditors and
                                         spec_impl_reconciler get a role profile (PROFILE_ROLES): the spec
                                         sections their job needs + every skipped span, and role inventories
  brief --agents A,B --phase N           writes one file per agent (agent_state/graph/briefs/phase-N/<agent>.md) with the TEXT it
                                         needs: facts, decisions, this phase's requirements, its spec sections,
                                         its work list or changes. Run it just before you start the agents
  diff-context [--base SHA] [--phase N]  changed symbols (spans) since SHA (default: the phase's base_sha),
                                         and the endpoints, tables, TCs, FRs and spec sections they touch
  impact <file|symbol>                   reverse closure: callers/importers → endpoints → screens →
                                         tests → TC IDs → FRs
  consumers <symbol|"METHOD /path"|table:NAME> [--changed-since SHA]
                                         who uses it (callers, importers, frontend callers, screen bindings,
                                         readers/writers); with --changed-since, every changed definition's
                                         consumers OUTSIDE the change (breaking-change candidates)
  trace <FR-id|TC-id>                    FR → phases → spec sections → TC rows → tests → results → endpoints
  orphans [--phase N]                    declared endpoints with no handler, handlers with no contract,
                                         FRs with no spec/TC, screens with no route/baseline, tests naming
                                         TC IDs no spec defines, TC IDs mentioned in a phase but never listed
  unlocked --phase N                     E2E workflows unlocked by phases <= N (PHASE_PLAN §E2E Workflows
                                         Unlocked) + the phase's TC-E2E rows: the e2e scope (fixes C3)
  gate --phase N [--summary] [--tc-only] [--results F ...] [--diff-base SHA] [--out F]
                                         the deterministic TC gate (a superset of tc-inventory.py, see
                                         below) + roster/execution/evidence summary. Exit 0 = PASS, 1 = FAIL.
  flow <symbol | "METHOD /path">         downward: route → handler → calls → tables read/written, each file:start-end; an
                                         interface call continues in its implementations
  repomap [--focus PATH,...]             deterministic personalized PageRank over import/call edges
  warnings [--phase N]                   D-002 alignment tracker: per phase, the warn-mode findings (by check)
                                         that would block under strict, and ready_for_strict
  policy [--strict | --warn] [--strict-check C] [--warn-check C]
                                         show / set agent_state/config/gate-policy.json (which of the four
                                         stricter checks below block; the rest warn)

SEARCH AND STATUS (`find` is on, `status` is off by default — see docs/evals/graph-find/; switch both with
agent_state/config/graph-policy.json {"interactive": true|false} or env SDLC_GRAPH_INTERACTIVE=1|0; disabled → one line on
stdout, exit 5; pipeline commands above are never affected). `find "a; b; c"` runs several searches at once:
  find <question...>   (alias ask)       IDs in the question resolved exactly first (FR/NFR/OBJ, TC, D-NNN/D35,
                                         F-NNN, AD/ADR-N, "METHOD /path", file, `symbol`, table, "phase N"), then
                                         FTS5 bm25 hits over spec/BRD/ledger/doc sections, reports, manifests, code
                                         symbols, routes, tests and tables: file:start-end + a one-line deterministic
                                         summary + graph neighbours. Open only those spans. [--kind K,...] [--top N]
  status [--phase N]                     where the project is: per phase gate state, roster completion, TC coverage,
                                         D-002 warnings, blocking findings; last deploy record
  index [on|off|auto]                    show / set the project's index setting; off = no look-ups and no briefs, gate unchanged
  interactive [on|off]                   show / set the switch (agent_state/config/graph-policy.json)

Output is capped (--max-tokens, default 2000 ≈ 8 KB; --limit rows per list); --full lifts the caps.
Every query first refreshes the graph incrementally (seconds) unless --no-refresh.

TC GATE. `gate` computes the same inventory tc-inventory.py does — it imports tc-inventory.py's spec-table parser
(table_rows/priority_tier), test-name parsers and test-weakening check, so a row and a test read the same way in
both — and is stricter in four ways:
  1. A range written as a DEFINITION is expanded into required IDs: a table row whose ID cell is a range
     ("| TC-VAL-001 – TC-VAL-004 | … | MEDIUM | unit |") or a line that starts with a range and carries a
     priority ("TC-VAL-001 – TC-VAL-004 — validation cases (MEDIUM, unit)"). tc-inventory.py drops the middle
     IDs. Allocation/reference ranges ("range owned by this spec", headings) are listed, not expanded.
  2. A table cell shaped like an ID but malformed ("TC-SEC-REG-001", "tc-api-001") is a finding: such a row
     silently drops out of tc-inventory.py's inventory.
  3. It always runs in results mode (every sdlc.test-results/v1 sidecar in agent_state/phases/N/reports/, or
     --results) and BLOCKs when there are none: coverage nobody ran is not coverage.
  4. It always runs the test-weakening check (base: --diff-base, else agent_state/phases/N/base_sha) and
     BLOCKs when there is no base to diff against.
Cross-phase duplicate detection also covers expanded range IDs. Everything else is tc-inventory.py's rule.

WARNING-FIRST (D-002). Those four stricter checks — malformed_ids (2), range_ids (1, incl. range-only
cross-phase duplicates), results_required (3), base_sha_required (4) — are WARNINGS until the project enforces
them in agent_state/config/gate-policy.json ({"tc_gate": {"strict": true}} or "strict_checks": [...]; set with
`policy`; env SDLC_TC_GATE=strict|warn|<checks> for one run). A warning is reported (sidecar warnings[] +
warning_count, a WARNING: line per check with the count, first examples and the fix) and never fails the gate.
In warn mode the gate runs in source mode when there are no sidecars and skips the weakening check when there is
no base. What tc-inventory.py blocks on ALWAYS blocks, and so does a range-defined ID whose test RAN and FAILED,
a phase whose only rows are ranges (BLOCKED), and an unreadable policy file or unknown check name.

Code layer = rung 1 (regex per stack: Go, TS/JS, Python, Java/Kotlin, Rust; routes for gin/echo/chi/
net-http/express/Nest/Next/FastAPI/Flask/Django/Spring/axum/actix). Symbols are qualified by receiver/class
where the regex can see it. Go, Python and TS/JS call sites are resolved at query time through imports, declared
types, struct/class fields, return types and interface method sets; a method call whose receiver type the text does
not show is reported apart (possible_callers), never mixed in. Java, Kotlin and Rust calls still match by name.
Rung 2 plugs in through CODE_EXTRACTORS (go list + gopls, the TypeScript compiler API, Python ast,
tree-sitter): same node/edge schema, higher confidence.
"""
import argparse, bisect, datetime, fcntl, hashlib, importlib.util, json, os, re, sqlite3, subprocess, sys, time

sys.dont_write_bytecode = True          # importing tc-inventory.py must not leave __pycache__ in .claude/hooks
HERE = os.path.dirname(os.path.abspath(__file__))
_tci_path = os.path.join(HERE, "tc-inventory.py")
if not os.path.exists(_tci_path):
    sys.exit("sdlc-graph: tc-inventory.py must sit beside sdlc-graph.py (copy both from ~/.claude/hooks/startup/)")
_spec = importlib.util.spec_from_file_location("tc_inventory", _tci_path)
tci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tci)

SCHEMA_VERSION = "2"   # 2: docs/docids/fts (the find index)
# A graph built by different extractor code is rebuilt in full, so an upgrade never leaves stale rows behind.
EXTRACTOR_SIG = hashlib.sha256(open(os.path.abspath(__file__), "rb").read() + open(_tci_path, "rb").read()).hexdigest()[:16]
SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes(id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT, phase INTEGER, file TEXT NOT NULL,
                                 line INTEGER, end_line INTEGER, attrs TEXT);
CREATE TABLE IF NOT EXISTS edges(src TEXT NOT NULL, rel TEXT NOT NULL, dst TEXT NOT NULL, file TEXT NOT NULL,
                                 line INTEGER, attrs TEXT);
CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, kind TEXT, sha TEXT, size INTEGER, mtime INTEGER);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, file TEXT NOT NULL, kind TEXT, phase INTEGER, start INTEGER,
                                end_ INTEGER, title TEXT, summary TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS docids(doc INTEGER NOT NULL, ref TEXT NOT NULL, def INTEGER, file TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS d_file ON docs(file);
CREATE INDEX IF NOT EXISTS di_ref ON docids(ref, def);
CREATE INDEX IF NOT EXISTS di_file ON docids(file);
CREATE INDEX IF NOT EXISTS n_id ON nodes(id);
CREATE INDEX IF NOT EXISTS n_kind ON nodes(kind, phase);
CREATE INDEX IF NOT EXISTS n_file ON nodes(file);
CREATE INDEX IF NOT EXISTS n_name ON nodes(name);
CREATE INDEX IF NOT EXISTS e_src ON edges(src, rel);
CREATE INDEX IF NOT EXISTS e_dst ON edges(dst, rel);
CREATE INDEX IF NOT EXISTS e_file ON edges(file);
"""

# ─── shared patterns ─────────────────────────────────────────────────────────────────────────────
TC_ID_RE = re.compile(r"(?<![A-Za-z0-9])TC-([A-Z0-9]+)-(\d+)(?![0-9])")                 # spec side: hyphen form
TC_CELL_RE = re.compile(r"TC-[A-Z0-9]+-\d+")                                             # what tc-inventory reads
MALFORMED_CELL_RE = re.compile(r"(?i)TC[-_][A-Z0-9][A-Z0-9_-]*")                         # ID-shaped but not valid
SPEC_RANGE_RE = re.compile(r"\bTC-([A-Z0-9]+)-(\d+)\**\s*(?:to|through|thru|–|—|\.\.|-)\s*\**TC-\1-(\d+)\b")
RANGE_CELL_RE = re.compile(r"TC-([A-Z0-9]+)-(\d+)\s*(?:to|through|thru|–|—|\.\.|-)\s*TC-\1-(\d+)")
ALLOCATION_RE = re.compile(r"\b(owned|own|allocat\w*|reserved|belong\w*|listed|block|range)\b", re.I)
PRIO_WORD_RE = re.compile(r"\b(HIGH|MEDIUM|LOW)\b")
TIER_WORD_RE = re.compile(r"\b(unit|integration|component|e2e|acceptance|performance|mobile|device|system|manual)\b", re.I)
REQ_RE = re.compile(r"(?<![A-Za-z0-9-])((?:FR|NFR|OBJ)(?:-[A-Z]+)*-\d+[a-z]?)(?![A-Za-z0-9])")
EP_RE = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+`?(/[A-Za-z0-9_{}:./\-$<>\[\]*]*)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
INVENTORY_SEC_RE = re.compile(r"test (case|coverage)|inventory|\btc\b", re.I)
DEFERRED_SEC_RE = re.compile(r"deferred|out[- ]of[- ]scope|future phase", re.I)
SKIP_BRD_SEC_RE = re.compile(r"traceab|out[- ]of[- ]scope|open question|change ?log|amendment|revision|history", re.I)
MOSCOW = {"must": "HIGH", "should": "MEDIUM", "could": "LOW", "wont": None}
MOBILE_RE = re.compile(r"(?i)(?<![a-z])(mobile|rn|react[ -]native|expo|ios|android)(?![a-z])")
CONTRACT_RE = re.compile(r"(data|api)-contracts?\.md$")
SIG_RES = {   # a section's own lines → what it talks about (role profiles: schema, ownership, accessibility)
    "sql": re.compile(r"(?i)\bCREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX)\b|\bALTER\s+TABLE\b|\b(?:primary|foreign)\s+key\b|\bNOT\s+NULL\b|\bcolumns?\b|\bmigrations?\b"),
    "owner": re.compile(r"(?i)created_by|owner_id|\bowner(?:ship)?\b|assignee|\btheir own\b|only the (?:author|owner|creator)|\btenant"),
    "a11y": re.compile(r"(?i)aria-|\bwcag\b|contrast|\bfocus|keyboard|screen ?reader|\balt=|accessib|\ba11y\b|tab order"),
}

# The walk prunes exactly what tc-inventory.py's test walk prunes (so both see the same test files), except
# docs/ and agent_state/, which hold the artifacts; .maestro is always walked.
WALK_PRUNE = (set(tci.SKIP_DIRS) | {".git"}) - {"docs", "agent_state", ".maestro"}
CODE_EXT = {".go": "go", ".ts": "ts", ".tsx": "ts", ".js": "js", ".jsx": "js", ".mjs": "js", ".cjs": "js",
            ".py": "py", ".java": "java", ".kt": "kt", ".rs": "rs"}
MAX_FILE_BYTES = 2_000_000
REQ_DOC_EXT = {".md", ".markdown", ".txt", ".rst"}   # requirements/ files the graph can read (PDF/DOCX: not indexed)
SRC_REF_RE = re.compile(r"(?<![\w/.-])((?:\.{1,2}/)*[\w][\w./-]*\.(?:md|markdown|txt|rst))(?:\s*(§\s*[\w.]+))?", re.I)
SRC_LINE_RE = re.compile(r"^\W*sources?\**\s*:\s*(.+)$", re.I)
TIER_SIDECAR_EXCLUDE = {"tc-inventory"}

ROLE_TIERS = {
    "unit_test_agent": ["unit"], "integration_test_agent": ["integration"],
    "ui_test_agent": ["component", "e2e"], "e2e_orchestrator": ["e2e"],
    "mobile_test_agent": ["mobile", "device"], "mobile_e2e_orchestrator": ["device"],
    "acceptance_test_agent": ["acceptance"], "performance_agent": ["performance"],
    "system_test_agent": ["system"], "manual_test_agent": ["manual"],
}
DEV_ROLES = {"backend_developer", "api_developer", "ui_developer", "mobile_developer", "database_agent",
             "migration_agent", "backend_audit_agent", "ui_audit_agent"}


# ─── TC gate policy (D-002: warning-first rollout of the four stricter checks) ───────────────────
# Everything tc-inventory.py blocks on ALWAYS blocks. The four checks below are the graph gate's additions;
# a project gets them as WARNINGS until it opts into enforcement in agent_state/config/gate-policy.json:
#   { "tc_gate": { "strict": true } }                                   all four block
#   { "tc_gate": { "strict": false, "strict_checks": ["malformed_ids"] } }  tighten one at a time
# Resolution: env SDLC_TC_GATE (one run: "strict" | "warn" | comma list of checks) > the project file >
# warn. A file that exists but can't be read, or names an unknown check, BLOCKS (someone meant to tighten).
GATE_POLICY_FILE = os.path.join("agent_state", "config", "gate-policy.json")
TC_GATE_CHECKS = {   # check: (what it finds, the one fix)
    "malformed_ids": ("malformed TC ID cell(s) in an inventory table (the row is invisible to the inventory)",
                      "renumber each cell to an unused TC-<CAT>-<digits> ID (TC-SEC-012a → the next free TC-SEC-NNN, "
                      "TC-E2E-ING-001 → TC-E2EING-001) and rename the tests that carry it; list them with "
                      "`sdlc-graph.py warnings --phase N --full`"),
    "range_ids": ("range-defined TC ID(s) uncovered (or defined by another phase too)",
                  "write one inventory row per ID instead of a range, or name a test with every ID in the range"),
    "results_required": ("no runner results: the TC inventory ran in SOURCE mode (a named test, not one that ran and passed)",
                         "run the tiers through test_runner (Wave 3v) so sdlc.test-results/v1 sidecars land in "
                         "agent_state/phases/N/reports/, or pass --results"),
    "base_sha_required": ("no base commit: the test-weakening check did not run",
                          "write the commit the phase started from: git rev-parse <sha> > agent_state/phases/N/base_sha "
                          "(Wave 0c does this), or pass --diff-base"),
}
WARN_EXAMPLES = 5


def load_gate_policy(root):
    """{"strict": set of enforced checks, "source": where that came from, "error": str|None}."""
    env = (os.environ.get("SDLC_TC_GATE") or "").strip()
    if env:
        if env.lower() == "strict":
            return {"strict": set(TC_GATE_CHECKS), "source": "env SDLC_TC_GATE=strict", "error": None}
        if env.lower() == "warn":
            return {"strict": set(), "source": "env SDLC_TC_GATE=warn", "error": None}
        names = {x.strip() for x in env.split(",") if x.strip()}
        bad = sorted(names - set(TC_GATE_CHECKS))
        return {"strict": names & set(TC_GATE_CHECKS), "source": f"env SDLC_TC_GATE={env}",
                "error": f"SDLC_TC_GATE names unknown check(s) {', '.join(bad)} (known: {', '.join(TC_GATE_CHECKS)})" if bad else None}
    path = os.path.join(root, GATE_POLICY_FILE)
    if not os.path.exists(path):
        return {"strict": set(), "source": "default (warn: no agent_state/config/gate-policy.json)", "error": None}
    try:
        with open(path) as f:
            tc = (json.load(f) or {}).get("tc_gate") or {}
        if not isinstance(tc, dict):
            raise ValueError("tc_gate must be an object")
        checks = tc.get("strict_checks") or []
        if not isinstance(checks, list):
            raise ValueError("tc_gate.strict_checks must be a list")
    except (OSError, ValueError, AttributeError) as e:
        return {"strict": set(TC_GATE_CHECKS), "source": GATE_POLICY_FILE,
                "error": f"{GATE_POLICY_FILE} is unreadable ({e}) — fix it; until then every check is enforced"}
    if tc.get("strict") is True:
        return {"strict": set(TC_GATE_CHECKS), "source": f"{GATE_POLICY_FILE} (strict: true)", "error": None}
    bad = sorted(set(map(str, checks)) - set(TC_GATE_CHECKS))
    return {"strict": set(checks) & set(TC_GATE_CHECKS), "source": GATE_POLICY_FILE,
            "error": f"{GATE_POLICY_FILE} names unknown check(s) {', '.join(bad)} (known: {', '.join(TC_GATE_CHECKS)})" if bad else None}


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm_path(p):
    """/tasks/:id/complete == /tasks/{id}/complete == /tasks/${id}/complete == /tasks/<int:id>/complete"""
    p = p.split("?")[0].split("#")[0]
    p = re.sub(r"^\$\{[^}]*\}", "", p)                      # `${API_BASE}/tasks`
    p = re.sub(r"\$\{[^}]+\}|\{[^}]*\}|:[A-Za-z_]\w*|<[^>]+>|\[[^\]]+\]", "{}", p)
    p = re.sub(r"/+", "/", p)
    return (p.rstrip("/") or "/") if p.startswith("/") else "/" + p.rstrip("/")


def ep_id(method, path):
    return f"ep:{method.upper()} {norm_path(path)}"


def jdump(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":"))


def read_text(path):
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            return ""
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def git(root, *args):
    try:
        p = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
        return p.stdout if p.returncode == 0 else None
    except (OSError, FileNotFoundError):
        return None


def strip_md(s):
    return s.strip().strip("`*_ ")


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# Extraction: every extractor is a pure function of ONE file's content → (nodes, edges). Cross-file
# resolution (endpoint ↔ handler, test ↔ TC, import ↔ file) happens at query time, so an incremental
# re-index of a changed file gives exactly the graph a full rebuild gives.
# ═══════════════════════════════════════════════════════════════════════════════════════════════
class Out:
    def __init__(self, rel):
        self.rel, self.nodes, self.edges, self._seen = rel, [], [], set()
        self.docs = []                      # find index rows: (kind, phase, start, end, title, summary, body, {ref: def})

    def doc(self, kind, phase, start, end, title, summary, body, refs=None):
        self.docs.append((kind, phase, start, end, (title or "")[:200], (summary or "")[:240], body or "", refs or {}))

    def node(self, id, kind, name=None, phase=None, line=None, end_line=None, **attrs):
        a = {k: v for k, v in attrs.items() if v not in (None, "", [], {})}
        key = (id, kind, line)
        if key in self._seen:
            return
        self._seen.add(key)
        self.nodes.append((id, kind, name if name is not None else id, phase, self.rel, line, end_line, jdump(a)))

    def edge(self, src, rel, dst, line=None, **attrs):
        a = {k: v for k, v in attrs.items() if v not in (None, "", [], {})}
        key = (src, rel, dst, line)
        if key in self._seen:
            return
        self._seen.add(key)
        self.edges.append((src, rel, dst, self.rel, line, jdump(a)))


def classify(rel):
    """(kind, phase) for a repo-relative posix path, or (None, None) when the graph ignores it."""
    parts = rel.split("/")
    m = re.match(r"docs/design/phases/(\d+)/", rel)
    if m and rel.endswith(".md"):
        return "phasedoc", int(m.group(1))
    if rel == "docs/BRD.md":
        return "brd", None
    if rel in ("docs/DECISIONS.md", "docs/PROJECT_FACTS.md"):
        return "ledger", None
    if rel == "docs/design/stitch.json":
        return "stitch", None
    m = re.match(r"agent_state/phases/(\d+)/(.*)$", rel)
    if m:
        ph, sub = int(m.group(1)), m.group(2)
        if sub == "roster.json":
            return "roster", ph
        if sub == "execution.jsonl":
            return "exec", ph
        if sub in ("base_sha", "wave4_sha"):
            return "phase_sha", ph
        if sub == "manifest.json":
            return "manifest", ph
        if sub == "gate.passed":
            return "phase_gate", ph
        if re.fullmatch(r"[^/]+\.md", sub):
            return "phase_note", ph          # decision-log, lessons, PHASE_SUMMARY, audit_report: find index only
        if re.fullmatch(r"reports/[^/]+\.json", sub):
            return "report_json", ph
        if re.fullmatch(r"reports/[^/]+\.md", sub):
            return "report_md", ph
        return None, None
    m = re.match(r"agent_state/reconciliation/phase-(\d+)/([^/]+)$", rel)
    if m:
        ph = int(m.group(1))
        if rel.endswith(".json"):
            return "report_json", ph
        if rel.endswith(".md"):
            return "report_md", ph
        return None, None
    if parts[0] == "requirements" and os.path.splitext(rel)[1].lower() in REQ_DOC_EXT:
        return "requirement", None           # the BRD's source documents: a node per file + the find index
    if parts[0] == "docs" and rel.endswith(".md"):
        return "doc", None                   # any other doc: find index only, no graph nodes
    if parts[0] in ("docs", "agent_state", ".claude"):
        return None, None
    if is_test_path(rel) and not rel.endswith(".rs"):
        return "test", None
    if rel.endswith(".sql"):
        return "migration", None
    if rel.endswith(".prisma"):
        return "prisma", None
    if os.path.splitext(rel)[1] in CODE_EXT:
        return "code", None
    return None, None


def is_test_path(rel):
    """Exactly tc-inventory.py's notion of a test file, including the directories its walk prunes."""
    parts = rel.split("/")
    if any(p in tci.SKIP_DIRS and p != ".maestro" for p in parts[:-1]):
        return False
    return tci.is_test_file(rel.replace("/", os.sep))


# ─── markdown: BRD ───────────────────────────────────────────────────────────────────────────────
def moscow_of(text):
    t = text.strip().lower().replace("’", "'").replace("won't", "wont")
    for k in ("must", "should", "could", "wont"):
        if t.startswith(k):
            return k
    m = re.search(r"(?:priority|moscow)\s*[:=]\s*\**\s*(must|should|could|won'?t)", text, re.I) \
        or re.search(r"\((MUST|SHOULD|COULD|WON'?T)\)", text)
    return m.group(1).lower().replace("'", "") if m else None


def source_refs(cell):
    """[(requirements/<path>, '§x' | None)] named in a BRD Source cell or `Source:` line ('user interview' → none)."""
    out = []
    for m in SRC_REF_RE.finditer(cell):
        p = re.sub(r"^(?:\.{1,2}/)+", "", m.group(1))
        if p.startswith("docs/"):
            continue
        out.append((p if p.startswith("requirements/") else f"requirements/{p}",
                    re.sub(r"\s+", "", m.group(2)) if m.group(2) else None))
    return out


def derived_from(o, rid, cell, line):
    for p, sec in source_refs(cell):
        o.edge(rid, "derived_from", f"rdoc:{p}", line=line, section=sec)


def ex_requirement(o, text):
    first = next((strip_md(h.group(2)) for h in map(HEADING_RE.match, text.split("\n")) if h), None)
    o.node(f"rdoc:{o.rel}", "requirement_doc", o.rel, line=1, title=(first or os.path.basename(o.rel))[:160])


def ex_brd(o, text):
    skip_level, lines, last = None, text.split("\n"), None
    trows = tci.table_rows(lines)           # tc-inventory.py's table parser: header = the row above a |---| line
    for i, line in enumerate(lines, 1):
        s = line.strip()
        h = HEADING_RE.match(s)
        if h:
            level = len(h.group(1))
            if skip_level is not None and level <= skip_level:
                skip_level = None
            if skip_level is None and SKIP_BRD_SEC_RE.search(h.group(2)):
                skip_level = level
        if skip_level is not None:
            continue
        if h:
            title = strip_md(h.group(2))
            m = REQ_RE.match(title)
            last = f"req:{m.group(1)}" if m else None
            if m:
                o.node(last, "req", m.group(1), line=i, text=title[:200],
                       category=m.group(1).rsplit("-", 1)[0], moscow=moscow_of(title))
            continue
        if s.startswith("|"):
            row = trows.get(i - 1)
            if row is None:                 # a |---| delimiter row
                continue
            cells = row["raw"]
            first = strip_md(cells[0]) if cells else ""
            m = REQ_RE.fullmatch(first)
            if not m:
                continue
            pj = next((j for j, c in enumerate(row["header"] or []) if re.search(r"priority|moscow", c)), None)
            mo = moscow_of(cells[pj]) if pj is not None and pj < len(cells) else moscow_of(s)
            last = f"req:{first}"
            o.node(last, "req", first, line=i, text=" | ".join(cells[1:])[:200],
                   category=first.rsplit("-", 1)[0], moscow=mo)
            sj = next((j for j, c in enumerate(row["header"] or []) if re.search(r"source", c)), None)
            if sj is not None and sj < len(cells):
                derived_from(o, last, cells[sj], i)
            continue
        m = re.match(r"^[-*+]?\s*\**((?:FR|NFR|OBJ)(?:-[A-Z]+)*-\d+[a-z]?)\**\s*[:—–-]", s)
        if m:
            last = f"req:{m.group(1)}"
            o.node(last, "req", m.group(1), line=i, text=s[:200],
                   category=m.group(1).rsplit("-", 1)[0], moscow=moscow_of(s))
            continue
        m = SRC_LINE_RE.match(s)
        if m and last:                      # `- Source: requirements/brief.md §2` under a heading/bullet-style FR
            derived_from(o, last, m.group(1), i)


def ex_ledger(o, text):
    found = []
    for i, line in enumerate(text.split("\n"), 1):
        m = re.match(r"^###\s+((?:D|F)-\d+)\s*[—–-]\s*(.*)", line)
        if m:
            found.append([m.group(1), i, m.group(2)[:160], None])
            continue
        m = re.match(r"^-\s*status:\s*(\S+)", line)
        if m and found and found[-1][3] is None:
            found[-1][3] = m.group(1)
    for (did, i, title, status) in found:
        o.node(did, "decision" if did.startswith("D") else "fact", did, line=i, title=title, status=status)


# ─── markdown: phase docs (specs, wireframes, contracts, PHASE_PLAN, phase_context) ─────────────
def sections_of(lines):
    """[(start, end, level, title)] for every heading; end = line before the next heading of <= level."""
    heads = []
    in_code = False
    for i, l in enumerate(lines, 1):
        if l.strip().startswith("```"):
            in_code = not in_code
        if in_code:
            continue
        h = HEADING_RE.match(l.strip()) if l.startswith("#") else None
        if h:
            heads.append((i, len(h.group(1)), strip_md(h.group(2))))
    out = []
    for k, (i, lv, t) in enumerate(heads):
        end = len(lines)
        for j, lv2, _ in heads[k + 1:]:
            if lv2 <= lv:
                end = j - 1
                break
        out.append((i, end, lv, t))
    return out


def ex_phasedoc(o, text, phase):
    rel = o.rel
    lines = text.split("\n")
    base = os.path.basename(rel)
    is_screen = bool(re.search(r"\.(wireframe|ui-spec)\.md$", base))
    is_contract = bool(re.search(r"(data|api)-contracts?\.md$", base))
    dkind = "screen_spec" if is_screen else ("spec" if "/specs/" in rel else "phasedoc")
    doc = f"doc:{rel}"
    secs = sections_of(lines)
    title1 = next((t for (s, e, lv, t) in secs), "")
    platform = ("mobile" if MOBILE_RE.search(base) or MOBILE_RE.search(title1) else "web") if is_screen else None
    o.node(doc, dkind, base, phase=phase, line=1, end_line=len(lines), tokens=len(text) // 4, platform=platform)

    innermost = [None] * (len(lines) + 2)       # line → innermost section (s, e, lv, t)
    deferred = [False] * (len(lines) + 2)
    for sec in secs:                             # headings are in line order: later (deeper) ones overwrite
        s0, e0, lv0, t0 = sec
        for k in range(s0, e0 + 1):
            innermost[k] = sec
            if DEFERRED_SEC_RE.search(t0):
                deferred[k] = True
    # content signals per section, from its OWN lines (children carry their own): what role profiles key on
    sigs = {}
    for i, l in enumerate(lines, 1):
        b = innermost[i]
        if b is None:
            continue
        for name, rx in SIG_RES.items():
            if rx.search(l):
                sigs.setdefault(b[0], set()).add(name)
    for (s, e, lv, t) in secs:
        o.node(f"sec:{rel}#L{s}", "section", t[:120], phase=phase, line=s, end_line=e, level=lv,
               tokens=sum(len(x) + 1 for x in lines[s - 1:e]) // 4, sig=sorted(sigs.get(s, ())))

    def sec_id(i):
        b = innermost[i]
        return f"sec:{rel}#L{b[0]}" if b else doc

    def sec_title(i):
        b = innermost[i]
        return b[3] if b else ""

    def in_deferred(i):
        return deferred[i]

    screen = None
    if is_screen:
        screen = "screen:" + re.sub(r"\.(wireframe|ui-spec)\.md$", "", base)
        m = re.search(r"(?im)^\s*[-*]?\s*\**route\**\s*[:|]\s*`?(/[^\s`|*]*)", text) or re.search(r"route:\s*`?(/[^\s`]*)", text)
        o.node(screen, "screen", screen[7:], phase=phase, line=1, route=m.group(1) if m else None)
        o.edge(screen, "specified_by", doc, line=1)
    if base == "PHASE_PLAN.md":
        title = next((t for (s, e, lv, t) in secs if lv == 1), f"phase {phase}")
        o.node(f"phase:{phase}", "phase", title[:120], phase=phase, line=1)

    in_code = False
    plan_sec, wf_blocks = None, []
    trows = tci.table_rows(lines)           # tc-inventory.py's table parser: one header rule for both tools
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
        sid = sec_id(i)
        # PHASE_PLAN: scope + e2e workflows
        if base == "PHASE_PLAN.md":
            h = HEADING_RE.match(s) if s.startswith("#") else None
            if h:
                t = h.group(2).lower()
                plan_sec = ("workflows" if re.search(r"e2e workflows?|workflows? unlocked", t) else
                            "scope" if re.search(r"scope|requirements", t) and not DEFERRED_SEC_RE.search(t) else
                            "other")
            elif plan_sec == "scope":
                for r in set(REQ_RE.findall(s)):
                    o.edge(f"req:{r}", "assigned_to", f"phase:{phase}", line=i)
            elif plan_sec == "workflows":
                if re.match(r"^\s{0,1}[-*+]\s+\S", line) or (s.startswith("|") and not re.fullmatch(r"[\s|:-]+", s)):
                    wf_blocks.append([i, [s]])          # a top-level bullet (or table row) starts an entry
                elif wf_blocks and s and not s.startswith("|"):
                    wf_blocks[-1][1].append(s)
        # requirement mentions, per section
        for r in set(REQ_RE.findall(s)):
            o.edge(sid, "mentions_req", f"req:{r}", line=i)
            if dkind in ("spec", "screen_spec"):
                o.edge(doc, "covers", f"req:{r}", line=i)
        # endpoints
        if is_contract or s.startswith("#") or s.startswith("//"):
            m = re.match(r"^(?:#+|//)\s*`?(GET|POST|PUT|PATCH|DELETE)\s+`?(/\S*?)`?\s*(?:$|[—–(|])", s)
            if m:
                e = ep_id(m.group(1), m.group(2))
                o.node(e, "endpoint", e[3:], phase=phase, line=i, declared_in=rel)
                o.edge(doc, "declares", e, line=i)
        for m in EP_RE.finditer(s):
            o.edge(sid, "mentions_ep", ep_id(m.group(1), m.group(2)), line=i)
        # contract types
        if is_contract or in_code:
            t = re.match(r"^\s*(?:export\s+)?(?:interface|type)\s+([A-Z]\w*)", line)
            if t:
                o.node(f"type:{t.group(1)}", "type", t.group(1), phase=phase, line=i, declared_in=rel)
        # TC mentions outside inventory rows (EARS tables, prose), range endpoints excluded
        bare = SPEC_RANGE_RE.sub(" ", s)
        mention_ids = {f"TC-{a}-{n}" for a, n in TC_ID_RE.findall(bare)}
        # spec ranges (any line): definition-shaped ones are expanded below / in the table branch
        if not s.startswith("|"):
            stripped = re.sub(r"^[-*+]\s*", "", s).lstrip("*_` ")
            line_def = (stripped.startswith("TC-") and SPEC_RANGE_RE.match(stripped) is not None
                        and PRIO_WORD_RE.search(s) and not ALLOCATION_RE.search(s) and not s.startswith("#")
                        and not in_deferred(i))
            for k, m in enumerate(SPEC_RANGE_RE.finditer(s)):
                is_def = line_def and k == 0
                expand_range(o, m, phase, i, sid, sec_title(i), s, bool(is_def),
                             PRIO_WORD_RE.search(s).group(1) if PRIO_WORD_RE.search(s) else None,
                             TIER_WORD_RE.search(s).group(1).lower() if TIER_WORD_RE.search(s) else "",
                             None if is_def else ("heading" if s.startswith("#") else
                                                  "deferred section" if in_deferred(i) else
                                                  "allocation/reference wording" if ALLOCATION_RE.search(s) else
                                                  "no priority on the line" if not PRIO_WORD_RE.search(s) else
                                                  "range is not the line's subject" if k == 0 or not line_def else
                                                  "only the line's first range is a definition"))
        # tables — the TC inventory, through tc-inventory.py's own table_rows()/priority_tier()
        row = trows.get(i - 1)
        if row is None:                     # not a table row (or a |---| delimiter row)
            if not s.startswith("|"):
                for tid in mention_ids:
                    o.edge(sid, "mentions_tc", f"tcid:{tid}", line=i, deferred=in_deferred(i) or None)
            continue
        cells = row["cells"]
        idc = None if row["is_header"] else next((c for c in cells if tci.TC_CELL.fullmatch(c)), None)
        if screen:
            b = re.match(r"^\|\s*`?([\w.]+)`?\s*\|\s*`?(GET|POST|PUT|PATCH|DELETE)\s+(\S+?)`?\s*\|\s*([^|]*)\|\s*(ARRAY|OBJECT)?", s)
            if b:
                o.edge(screen, "binds", ep_id(b.group(2), b.group(3)), line=i, component=b.group(1),
                       field=b.group(4).strip(), shape=b.group(5))
        if idc is None:
            rc = None if row["is_header"] else next((c for c in cells if RANGE_CELL_RE.fullmatch(c)), None)
            if rc:
                pr, tier, _inv = tci.priority_tier(row)
                expand_range(o, RANGE_CELL_RE.fullmatch(rc), phase, i, sid, sec_title(i), s, True, pr, tier, None)
            elif not row["is_header"]:
                for c in cells:
                    if MALFORMED_CELL_RE.fullmatch(c) and not tci.TC_CELL.fullmatch(c) \
                            and not RANGE_CELL_RE.fullmatch(c) and re.search(r"\d", c):
                        o.node(f"tcbad:{phase}/{c}", "tc_malformed", c, phase=phase, line=i, section=sec_title(i),
                               text=s[:160])
            for tid in mention_ids:
                o.edge(sid, "mentions_tc", f"tcid:{tid}", line=i, deferred=in_deferred(i) or None)
            continue
        pr, tier, inventory = tci.priority_tier(row)
        desc = next((c for c in cells if c != idc and len(c) > 12), "")
        reqs = sorted(set(REQ_RE.findall(s)))
        o.node(f"tc:{phase}/{idc}", "tc", idc, phase=phase, line=i, priority=pr, tier=tier,
               inventory=inventory, desc=desc[:140], section=sec_title(i), sec=sid,
               category=idc.split("-")[1], reqs=reqs, deferred=in_deferred(i) or None)
        o.edge(doc, "defines_tc", f"tc:{phase}/{idc}", line=i)
        for r in reqs:
            o.edge(f"tc:{phase}/{idc}", "verifies_req", f"req:{r}", line=i)
        for m in EP_RE.finditer(s):
            o.edge(f"tc:{phase}/{idc}", "exercises_ep", ep_id(m.group(1), m.group(2)), line=i)
        for tid in mention_ids - {idc}:
            o.edge(sid, "mentions_tc", f"tcid:{tid}", line=i)
    if wf_blocks:
        emit_workflows(o, phase, wf_blocks)


def emit_workflows(o, phase, blocks):
    """PHASE_PLAN §E2E Workflows Unlocked entries: project_planner's `- name: "slug"` + description/triggers
    form, `- **"Title"** — text`, `- slug: text`, or a table row. FRs and TC IDs come from the whole entry."""
    seen = set()
    for (line, parts) in blocks:
        text = " ".join(parts)
        first = parts[0]
        if first.startswith("|"):
            cells = [strip_md(c) for c in first.strip("|").split("|")]
            if not cells or cells[0].lower() in ("id", "name", "workflow", "slug", ""):
                continue
            name, desc = cells[0], " ".join(cells[1:])
        else:
            body = re.sub(r"^[-*+]\s+", "", first)
            m = re.search(r"\bname:\s*[\"']?([^\"'\n]+?)[\"']?\s*$", body) or re.search(r"\bname:\s*[\"']([^\"']+)[\"']", body)
            d = re.search(r"\bdescription:\s*\"([^\"]+)\"", text) or re.search(r"\bdescription:\s*(.+?)(?:\s+\w+:|$)", text)
            if m:
                name, desc = m.group(1).strip(), d.group(1) if d else text
            else:
                m = re.match(r"^\**[\"“]?([^\"”*]+?)[\"”]?\**\s*(?:[:—–]|\s-\s)\s*(.*)$", body)
                name, desc = (m.group(1), " ".join([m.group(2)] + parts[1:])) if m else (body[:60], text)
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]
        if not slug or slug in seen or slug in ("none", "n-a"):
            continue
        seen.add(slug)
        wid = f"wf:{phase}/{slug}"
        o.node(wid, "workflow", slug, phase=phase, line=line, text=desc.strip()[:240])
        o.edge(wid, "unlocked_in", f"phase:{phase}", line=line)
        for r in sorted(set(REQ_RE.findall(text))):
            o.edge(wid, "exercises", f"req:{r}", line=line)
        for a, n in sorted(set(TC_ID_RE.findall(text))):
            o.edge(wid, "has_tc", f"tcid:TC-{a}-{n}", line=line)


def expand_range(o, m, phase, line, sid, section, text, is_def, prio, tier, reason):
    cat, a, b = m.group(1), int(m.group(2)), int(m.group(3))
    width = len(m.group(2))
    rid = f"TC-{cat}-{m.group(2)} – TC-{cat}-{m.group(3)}"
    size = b - a + 1
    if is_def and (size < 1 or size > 500):
        is_def, reason = False, f"range of {size} IDs is not expanded (1–500)"
    o.node(f"tcrange:{phase}/{rid}", "spec_range", rid, phase=phase, line=line, expanded=is_def,
           reason=reason, text=text[:160], section=section)
    if not is_def:
        return
    for n in range(a, b + 1):
        tid = f"TC-{cat}-{n:0{width}d}"
        o.node(f"tc:{phase}/{tid}", "tc", tid, phase=phase, line=line, priority=prio or "MEDIUM", tier=tier,
               inventory=True, from_range=True, desc=text[:140], section=section, sec=sid, category=cat,
               reqs=sorted(set(REQ_RE.findall(text))))
        o.edge(f"doc:{o.rel}", "defines_tc", f"tc:{phase}/{tid}", line=line)


def ex_stitch(o, text):
    try:
        st = json.loads(text)
    except ValueError:
        return
    screens = st.get("screens") if isinstance(st.get("screens"), dict) else {}
    for key, v in sorted(screens.items()):
        if isinstance(v, dict):
            o.node(f"page:{key}", "page", key, line=1, route=v.get("route"), app=v.get("app"),
                   device=v.get("deviceType"), status=v.get("status"))
            if v.get("route"):
                o.edge(f"page:{key}", "baselines", f"route:{norm_path(v['route'])}", line=1)
    pages = st.get("pages") if isinstance(st.get("pages"), dict) else {}     # pre-v2 layout
    for key, v in sorted(pages.items()):
        route = key.split(":", 1)[-1].split("|")[0]
        o.node(f"page:{key}", "page", key, line=1, route=route, status=(v or {}).get("status"))
        o.edge(f"page:{key}", "baselines", f"route:{norm_path(route)}", line=1)


def ex_sql(o, text):
    for i, l in enumerate(text.split("\n"), 1):
        for m in re.finditer(r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?(?:\w+\.)?([A-Za-z_]\w*)", l, re.I):
            t = m.group(1).lower()
            o.node(f"table:{t}", "table", t, line=i)
            o.edge(f"file:{o.rel}", "creates", f"table:{t}", line=i)
        for m in re.finditer(r"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?[`\"]?(?:\w+\.)?([A-Za-z_]\w*)", l, re.I):
            o.edge(f"file:{o.rel}", "alters", f"table:{m.group(1).lower()}", line=i)


def ex_prisma(o, text):
    cur = None
    for i, l in enumerate(text.split("\n"), 1):
        m = re.match(r"^model\s+(\w+)\s*\{", l)
        if m:
            cur = (m.group(1), i)
        m2 = re.search(r'@@map\("([^"]+)"\)', l)
        if cur and (m2 or l.strip() == "}"):
            t = (m2.group(1) if m2 else cur[0]).lower()
            o.node(f"table:{t}", "table", t, line=cur[1], model=cur[0])
            o.edge(f"file:{o.rel}", "creates", f"table:{t}", line=cur[1])
            cur = None


# ─── agent_state ─────────────────────────────────────────────────────────────────────────────────
COUNT_LINE_RE = re.compile(r"BLOCKING:\s*(\d+)\s+WARNING:\s*(\d+)\s+INFO:\s*(\d+)")


def ex_agent_state(o, text, kind, phase):
    rel = o.rel
    if kind == "roster":
        try:
            r = json.loads(text)
        except ValueError:
            o.node(f"roster:{phase}", "roster", f"roster {phase}", phase=phase, line=1, invalid=True)
            return
        req = [a for a in (r.get("required") or []) if isinstance(a, str)]
        o.node(f"roster:{phase}", "roster", f"roster {phase}", phase=phase, line=1, required=req)
        for a in req:
            o.edge(f"roster:{phase}", "requires", f"agent:{a}", line=1)
    elif kind == "exec":
        for i, l in enumerate(text.split("\n"), 1):
            if not l.strip():
                continue
            try:
                e = json.loads(l)
            except ValueError:
                o.node(f"exec:{phase}:{i}", "exec", "invalid line", phase=phase, line=i, invalid=True)
                continue
            if not isinstance(e, dict):
                continue
            rep = e.get("report")
            o.node(f"exec:{phase}:{i}", "exec", str(e.get("agent")), phase=phase, line=i, agent=e.get("agent"),
                   status=e.get("status"), report=rep if isinstance(rep, str) and rep != "null" else None,
                   ts=e.get("ts"))
            if isinstance(rep, str) and rep not in ("null", ""):
                o.edge(f"agent:{e.get('agent')}", "produced", f"report:{rep}", line=i, status=e.get("status"))
    elif kind == "phase_gate":
        o.node(f"gate:{phase}", "phase_gate", "gate.passed", phase=phase, line=1, text=text.strip()[:160])
    elif kind == "phase_sha":
        o.node(f"{os.path.basename(rel)}:{phase}", "phase_sha", os.path.basename(rel), phase=phase, line=1,
               sha=text.strip()[:64])
    elif kind == "manifest":
        try:
            m = json.loads(text)
        except ValueError:
            return
        g = m.get("gate") if isinstance(m.get("gate"), dict) else {}
        o.node(f"manifest:{phase}", "manifest", f"manifest {phase}", phase=phase, line=1,
               gate_passed=g.get("passed"), e2e_workflows_unlocked=m.get("e2e_workflows_unlocked"),
               gate_state=g.get("state") if isinstance(g.get("state"), str) else None,
               status=m.get("status") if isinstance(m.get("status"), str) else None,
               goal=str(m.get("goal"))[:160] if isinstance(m.get("goal"), str) else None)
    elif kind == "report_json":
        try:
            j = json.loads(text)
        except ValueError:
            o.node(f"report:{rel}", "report", os.path.basename(rel), phase=phase, line=1, invalid=True)
            return
        if not isinstance(j, dict):
            return
        if j.get("schema") == "sdlc.test-results/v1":
            o.node(f"sidecar:{rel}", "sidecar", os.path.basename(rel), phase=phase, line=1, tier=j.get("tier"),
                   verdict=j.get("verdict"), total=j.get("total"), passed=j.get("passed"), failed=j.get("failed"),
                   flaky=j.get("flaky"), code_sha=j.get("code_sha"), dirty=j.get("dirty"))
            for k, c in enumerate(j.get("cases") or []):
                if not isinstance(c, dict):
                    continue
                for tid in c.get("ids") or []:
                    o.edge(f"sidecar:{rel}", "result", f"tcid:{tid}", line=k + 1, verdict=c.get("verdict"),
                           test=str(c.get("name", ""))[:160])
        else:
            o.node(f"report:{rel}", "report", os.path.basename(rel), phase=phase, line=1,
                   verdict=j.get("verdict"), blocking=j.get("blocking"), total=j.get("total"))
    elif kind == "report_md":
        cl = None
        for i, l in enumerate(text.split("\n"), 1):
            m = COUNT_LINE_RE.search(l)
            if m:
                cl = (i, int(m.group(1)), int(m.group(2)), int(m.group(3)))
        o.node(f"report:{rel}", "report", os.path.basename(rel), phase=phase, line=1,
               blocking=cl[1] if cl else None, warning=cl[2] if cl else None, info=cl[3] if cl else None,
               count_line=cl[0] if cl else None, lines=text.count("\n"))


# ─── code (rung 1: regex) ────────────────────────────────────────────────────────────────────────
KEYWORDS = set("""if for while switch return func function catch match case new typeof sizeof make len append cap
delete panic recover print println range select go defer import from class def lambda await async yield assert
super this self not and or in is elif else try except finally with raise int str float bool list dict set tuple
string error nil None True False null undefined var let const fn impl pub use mod struct enum trait type where
loop break continue static void public private protected""".split())


def brace_end(lines, start):
    """Line (1-based) where the brace block opened at/after `start` closes; strings/comments approximated."""
    depth, opened = 0, False
    for j in range(start - 1, min(len(lines), start + 4000)):
        l = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`[^`]*`', '""', lines[j])
        l = l.split("//")[0]
        for ch in l:
            if ch == "{":
                depth += 1
                opened = True
            elif ch == "}":
                depth -= 1
                if opened and depth <= 0:
                    return j + 1
        if not opened and j > start + 3:
            return start                  # declaration without a body (interface method, prototype)
    return len(lines)


def indent_end(lines, start):
    ind = len(lines[start - 1]) - len(lines[start - 1].lstrip())
    end = start
    for j in range(start, len(lines)):
        l = lines[j]
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        if len(l) - len(l.lstrip()) <= ind and not l.lstrip().startswith((")", "]", "}")):
            break
        end = j + 1
    return end


def defs_go(lines):
    out = []
    for i, l in enumerate(lines, 1):
        m = re.match(r"^func\s+(?:\(\s*\w*\s*\*?\s*(\w+)(?:\[[^\]]*\])?\s*\)\s*)?(\w+)", l)
        if m:
            out.append((i, f"{m.group(1)}.{m.group(2)}" if m.group(1) else m.group(2), m.group(2),
                        "method" if m.group(1) else "func", brace_end(lines, i)))
            continue
        m = re.match(r"^type\s+(\w+)(?:\[[^\]]*\])?\s+(?:(struct|interface)\b|=?\s*[\w*\[(])", l)
        if m:
            out.append((i, m.group(1), m.group(1), m.group(2) or "type", brace_end(lines, i) if m.group(2) else i))
    return out


def defs_ts(lines):
    out, cls = [], None
    for i, l in enumerate(lines, 1):
        if cls and i > cls[1]:
            cls = None
        m = re.match(r"^(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(\w+)", l)
        if m:
            end = brace_end(lines, i)
            cls = (m.group(1), end)
            out.append((i, m.group(1), m.group(1), "class", end))
            continue
        m = (re.match(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+(\w+)", l) or
             re.match(r"^(?:export\s+)?(?:const|let|var)\s+(\w+)\s*(?::[^=]{0,80})?=\s*(?:async\s+)?(?:function\b|\(|\w+\s*=>|React\.memo|memo\(|forwardRef)", l))
        if m:
            out.append((i, m.group(1), m.group(1), "func", brace_end(lines, i)))
            continue
        m = re.match(r"^(?:export\s+)?(?:declare\s+)?(?:interface|type|enum)\s+(\w+)", l)
        if m:
            out.append((i, m.group(1), m.group(1), "type", brace_end(lines, i) if "{" in l else i))
            continue
        if cls:
            m = re.match(r"^\s{2,8}(?:(?:public|private|protected|static|async|readonly|override|get|set)\s+)*(\w+)\s*(?:<[^>]*>)?\s*\([^)]*\)?\s*(?::\s*[^{=;]+)?\{?\s*$", l)
            if m and m.group(1) not in KEYWORDS and m.group(1) != "constructor":
                out.append((i, f"{cls[0]}.{m.group(1)}", m.group(1), "method", brace_end(lines, i)))
    return out


def defs_py(lines):
    out, stack = [], []
    for i, l in enumerate(lines, 1):
        m = re.match(r"^(\s*)(?:async\s+)?(def|class)\s+(\w+)", l)
        if not m:
            continue
        ind = len(m.group(1))
        while stack and stack[-1][0] >= ind:
            stack.pop()
        qual = ".".join([s[1] for s in stack] + [m.group(3)])
        kind = "class" if m.group(2) == "class" else ("method" if stack else "func")
        out.append((i, qual, m.group(3), kind, indent_end(lines, i)))
        stack.append((ind, m.group(3)))
    return out


def defs_jvm(lines):
    out, cls = [], None
    for i, l in enumerate(lines, 1):
        m = re.match(r"^\s*(?:@\w+(?:\([^)]*\))?\s*)*(?:(?:public|private|protected|internal|abstract|final|open|data|sealed|static)\s+)*(?:class|interface|enum|object|record)\s+(\w+)", l)
        if m:
            cls = m.group(1)
            out.append((i, cls, cls, "class", brace_end(lines, i)))
            continue
        m = (re.match(r"^\s+(?:(?:public|private|protected|internal|override|suspend|open|static|final|synchronized|abstract)\s+)*fun\s+(?:<[^>]*>\s*)?(?:\w+\.)?(\w+)\s*\(", l) or
             re.match(r"^\s+(?:(?:public|private|protected|static|final|synchronized|abstract|default)\s+)+[\w<>\[\],.? ]+?\s+(\w+)\s*\(", l))
        if m and m.group(1) not in KEYWORDS:
            out.append((i, f"{cls}.{m.group(1)}" if cls else m.group(1), m.group(1), "method", brace_end(lines, i)))
    return out


def defs_rs(lines):
    out, impl = [], None
    for i, l in enumerate(lines, 1):
        if impl and i > impl[1]:
            impl = None
        m = re.match(r"^\s*impl(?:<[^>]*>)?\s+(?:[\w:<>]+\s+for\s+)?(\w+)", l)
        if m:
            impl = (m.group(1), brace_end(lines, i))
            continue
        m = re.match(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+(\w+)", l)
        if m:
            q = f"{impl[0]}.{m.group(1)}" if impl and l.startswith((" ", "\t")) else m.group(1)
            out.append((i, q, m.group(1), "method" if "." in q else "func", brace_end(lines, i)))
            continue
        m = re.match(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait)\s+(\w+)", l)
        if m:
            out.append((i, m.group(1), m.group(1), "type", brace_end(lines, i) if "{" in l else i))
    return out


DEFS = {"go": defs_go, "ts": defs_ts, "js": defs_ts, "py": defs_py, "java": defs_jvm, "kt": defs_jvm, "rs": defs_rs}
ROUTER_RECV = re.compile(r"^(app|router|r|e|g|s|srv|server|mux|api|v\d|routes?|\w*[Rr]outer|\w*[Gg]roup|grp|engine|fiber|f)$")
CLIENT_RECV = re.compile(r"^(axios|http|client|apiClient|request|\$http|instance|ky|fetcher|\w*[Cc]lient|\w*Api|api)$")


def routes_of(lang, rel, text, lines):
    """[(method, path, handler_name, line)] — rung-1 regex route extraction per framework."""
    out = []
    if lang == "go":
        prefix = {}
        for m in (re.finditer(r"(?m)^\s*(\w+)\s*:?=\s*(\w+)\.Group\(\s*\"([^\"]*)\"", text) if ".Group(" in text else ()):
            prefix[m.group(1)] = prefix.get(m.group(2), "") + m.group(3)
        nest = []                                    # chi: r.Route("/certificates", func(r chi.Router) { … }) prefixes its block
        if ".Route(" in text:
            t = blank("go", text)
            for m in re.finditer(r"\.Route\(\s*\"([^\"]*)\"\s*,\s*func\s*\(", text):
                b = t.find("{", m.end())
                if b > 0:
                    nest.append((b, close_at(t, b, 2000000), m.group(1)))
        under = lambda pos: "".join(p for a, b, p in nest if a < pos < b)
        for m in re.finditer(r"(?:(\w+)|\))\.(GET|POST|PUT|PATCH|DELETE|Get|Post|Put|Patch|Delete)\(\s*\"([^\"]+)\"\s*,\s*(?:[\w.]+\s*,\s*)*?&?([\w.]+?)(?:\(\))?\s*\)", text):
            out.append((m.group(2).upper(), (under(m.start()) + prefix.get(m.group(1), "") + m.group(3)).replace("//", "/"), m.group(4).split(".")[-1],
                        tci.line_of(text, m.start(2))))
        for m in re.finditer(r"HandleFunc\(\s*\"(?:(GET|POST|PUT|PATCH|DELETE)\s+)?([^\"]+)\"\s*,\s*([\w.]+)\)(?:\s*\.Methods\(\s*\"(\w+)\")?", text):
            out.append(((m.group(1) or m.group(4) or "GET").upper(), m.group(2), m.group(3).split(".")[-1], tci.line_of(text, m.start())))
    elif lang in ("ts", "js"):
        for m in re.finditer(r"\b(\w+)\.(get|post|put|patch|delete)\(\s*['\"`]([^'\"`]+)['\"`]\s*,\s*((?:[^()]|\([^()]*\))*?)\)", text):
            recv, args = m.group(1), m.group(4)
            if not ROUTER_RECV.match(recv) or CLIENT_RECV.match(recv) and recv != "api":
                continue
            if recv == "api" and not re.search(r"\b(req|res|ctx|request|reply)\b|=>|function|Handler|handler|controller", args):
                continue
            h = re.findall(r"([A-Za-z_][\w.]*)", args.split("=>")[0])
            out.append((m.group(2).upper(), m.group(3), h[-1].split(".")[-1] if h else "<inline>", tci.line_of(text, m.start())))
        ctl = re.search(r"@Controller\(\s*['\"]([^'\"]*)['\"]", text)
        if ctl or "@Controller(" in text:
            pre = "/" + ctl.group(1).strip("/") if ctl and ctl.group(1) else ""
            for m in re.finditer(r"@(Get|Post|Put|Patch|Delete)\(\s*(?:['\"]([^'\"]*)['\"])?\s*\)\s*(?:@\w+\([^)]*\)\s*)*(?:async\s+)?(\w+)\s*\(", text):
                out.append((m.group(1).upper(), pre + ("/" + m.group(2).strip("/") if m.group(2) else ""), m.group(3), tci.line_of(text, m.start())))
        nm = re.search(r"(?:^|/)app/(.*)/route\.[jt]sx?$", rel) or re.search(r"(?:^|/)pages/(api/.*?)(?:/index)?\.[jt]sx?$", rel)
        if nm:
            path = "/" + re.sub(r"\([^)]*\)/?", "", nm.group(1))
            for m in re.finditer(r"export\s+(?:async\s+)?(?:function|const)\s+(GET|POST|PUT|PATCH|DELETE)\b", text):
                out.append((m.group(1), path, m.group(1), tci.line_of(text, m.start())))
    elif lang == "py":
        pre = {m.group(1): m.group(2) for m in re.finditer(r"(?m)^\s*(\w+)\s*=\s*APIRouter\([^)]*prefix\s*=\s*['\"]([^'\"]+)['\"]", text)} \
            if "APIRouter" in text else {}
        if "@" in text:                          # line-based: decorator, then the next def within 12 lines
            for i, l in enumerate(lines):
                s_ = l.strip()
                if not s_.startswith("@"):
                    continue
                m = re.match(r"@(\w+)\.(get|post|put|patch|delete)\(\s*['\"]([^'\"]*)['\"]", s_)
                f = re.match(r"@(\w+)\.route\(\s*['\"]([^'\"]+)['\"](.*)", s_)
                if not (m or f):
                    continue
                fn = next((dm.group(1) for dm in (re.match(r"\s*(?:async\s+)?def\s+(\w+)", x) for x in lines[i + 1:i + 13]) if dm), None)
                if not fn:
                    continue
                if m:
                    out.append((m.group(2).upper(), pre.get(m.group(1), "") + m.group(3), fn, i + 1))
                else:
                    for me in re.findall(r"['\"](GET|POST|PUT|PATCH|DELETE)['\"]", f.group(3).upper()) or ["GET"]:
                        out.append((me, f.group(2), fn, i + 1))
        if "path(" in text and ("urlpatterns" in text or "django" in text):
            for m in re.finditer(r"\b(?:re_)?path\(\s*r?['\"]\^?([^'\"]*)['\"]\s*,\s*([\w.]+)", text):
                out.append(("ANY", "/" + m.group(1).lstrip("^").rstrip("$"), m.group(2).split(".")[-1], tci.line_of(text, m.start())))
    elif lang in ("java", "kt"):
        cm = re.search(r"@RequestMapping\(\s*(?:value\s*=\s*|path\s*=\s*)?\"([^\"]*)\"", text)
        pre = cm.group(1) if cm and cm.start() < (text.find("class ") if "class " in text else 0) + 400 else ""
        for m in re.finditer(r"@(Get|Post|Put|Patch|Delete)Mapping(?:\(\s*(?:value\s*=\s*|path\s*=\s*)?\"?([^\")]*)\"?[^)]*\))?\s*(?:@\w+(?:\([^)]*\))?\s*)*(?:public\s+|fun\s+|suspend\s+fun\s+)?[\w<>\[\],.? ]*?(\w+)\s*\(", text):
            out.append((m.group(1).upper(), pre + (m.group(2) or ""), m.group(3), tci.line_of(text, m.start())))
    elif lang == "rs":
        for m in re.finditer(r"\.route\(\s*\"([^\"]+)\"\s*,\s*([^;]*?)\)\s*(?=\.|;|\n)", text):
            for mm in re.finditer(r"\b(get|post|put|patch|delete)\(\s*([\w:]+)\s*\)", m.group(2)):
                out.append((mm.group(1).upper(), m.group(1), mm.group(2).split("::")[-1], tci.line_of(text, m.start())))
        for m in re.finditer(r"#\[(get|post|put|patch|delete)\(\s*\"([^\"]+)\"[^\]]*\]\s*(?:pub\s+)?(?:async\s+)?fn\s+(\w+)", text):
            out.append((m.group(1).upper(), m.group(2), m.group(3), tci.line_of(text, m.start())))
    return out


def client_calls(lang, text):
    out = []
    if lang not in ("ts", "js"):
        return out
    for m in re.finditer(r"\bfetch\(\s*[`'\"]([^`'\"]+)[`'\"](?:\s*,\s*\{[^}]*?method:\s*['\"](\w+)['\"])?", text):
        out.append(((m.group(2) or "GET").upper(), m.group(1), tci.line_of(text, m.start())))
    for m in re.finditer(r"\b([\w$]+)\.(get|post|put|patch|delete)\(\s*[`'\"]([^`'\"]+)[`'\"]", text):
        if CLIENT_RECV.match(m.group(1)) and m.group(3).startswith(("/", "${")):
            out.append((m.group(2).upper(), m.group(3), tci.line_of(text, m.start())))
    return [(me, p, ln) for me, p, ln in out if p.startswith("/") or p.startswith("${")]


# ── call facts: every call site with an access path for its receiver ──
# A path says how the receiver is reached: `(T)` a value of type T, `pkg.New()` what New returns, `(T).repo` a field,
# `x[]` an element; "" a bare call; "?" a receiver whose type the file does not show. Resolved at query time.
BLANK_RE = {
    "go": re.compile(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|`[^`]*`|'(?:\\.|[^'\\\n])+'", re.S),
    "ts": re.compile(r"(?<!:)//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.S),
    "py": re.compile(r"#[^\n]*|[A-Za-z]{0,2}\"\"\".*?\"\"\"|[A-Za-z]{0,2}'''.*?'''|[A-Za-z]{0,2}\"(?:\\.|[^\"\\\n])*\"|[A-Za-z]{0,2}'(?:\\.|[^'\\\n])*'", re.S),
}
CALL_RE = re.compile(r"(?<![\w$@])((?:[A-Za-z_$][\w$]*[?!]?\.)*)([A-Za-z_$][\w$]*)(?:\[[\w.,*\[\] ]*\]|<[\w.,\[\]| ]*>)?(?:\?\.)?\(")
REF_RE = re.compile(r"(?:[(,\[{:=]|\breturn)[ \t\n]*((?:[A-Za-z_]\w*\.)*)([A-Za-z_]\w*)[ \t]*(?=[,)\]}\n;])")
JSX_RE = re.compile(r"(?<![\w$)\]])<((?:[A-Za-z_]\w*\.)*)([A-Z]\w*)(?=[\s/>])")
DECO_RE = re.compile(r"(?m)^[ \t]*@((?:\w+\.)*)(\w+)[ \t]*$")
IDENT_RE = re.compile(r"[A-Za-z_$][\w$]*")
PATH_MAX = 160
STD_ROOTS = {"go": set("bufio bytes compress container context crypto database encoding errors flag fmt hash html io log maps math mime net os "
                       "path reflect regexp runtime slices sort strconv strings sync syscall testing text time unicode unsafe".split()),
             "py": set("os re sys json time datetime logging typing pathlib collections itertools functools math random subprocess".split())}


def blank(lang, text):
    """Comments and string contents become spaces, offsets and lines kept (f-strings and template literals hold calls: kept)."""
    rx = BLANK_RE.get("ts" if lang == "js" else lang, BLANK_RE["go"])

    def sub(m):
        s = m.group(0)
        if lang == "py" and s[0] in "fFrRbB" and "f" in s[:2].lower() and s[0] not in "\"'":
            return s
        return re.sub(r"[^\n]", " ", s) if s[0] in "#/" else re.sub(r"[^\n\"'`]", " ", s)
    return rx.sub(sub, text)


def close_at(t, i, limit=20000):
    """Offset just past the bracket that closes the one at t[i] (or len when unbalanced)."""
    depth = 0
    for j in range(i, min(len(t), i + limit)):
        c = t[j]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return j + 1
    return min(len(t), i + limit)


def open_before(t, i, limit=4000):
    """Offset of the bracket opened for the one closing at t[i]."""
    depth = 0
    for j in range(i, max(-1, i - limit), -1):
        c = t[j]
        if c in ")]}":
            depth += 1
        elif c in "([{":
            depth -= 1
            if depth == 0:
                return j
    return -1


def split_top(s, sep=","):
    out, depth, cur = [], 0, []
    for c in s:
        if c in "([{<":
            depth += 1
        elif c in ")]}>":
            depth -= 1
        if c == sep and depth <= 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
    out.append("".join(cur))
    return [x.strip() for x in out if x.strip()]


def path_at(lang, t, i):
    """(access path of the expression starting at t[i], end offset); "?" when it is more than one primary expression."""
    n = len(t)
    while i < n and t[i] in " \t":
        i += 1
    m = re.compile(r"(?:await|yield)\s+").match(t, i)
    if m:
        i = m.end()
    if lang == "go":
        m = re.compile(r"new\(([^()\n]+)\)|make\(([^,()\n]+)").match(t, i)
        if m:
            return f"({(m.group(1) or m.group(2)).strip()})", m.end()
        m = re.compile(r"&?((?:\[\w*\]|map\[[^\]]*\])*\*?[A-Za-z_][\w.]*(?:\[[\w.,* ]*\])?)\{").match(t, i)
        if m:
            return f"({m.group(1)})", m.end()
    if lang in ("ts", "js"):
        m = re.compile(r"new\s+([\w$.]+)").match(t, i)
        if m:
            j = m.end()
            if j < n and t[j] == "<":
                j = t.find(">", j) + 1 or j
            j = close_at(t, j) if j < n and t[j] == "(" else j
            return (f"({m.group(1)})" if t[j:j + 1] != "." else "?"), j
    m = IDENT_RE.match(t, i)
    if not m or m.group(0) in KEYWORDS and m.group(0) not in ("self", "this", "super"):
        return "?", i
    path, j = m.group(0), m.end()
    while j < n:
        c = t[j]
        if c == "(":
            j, path = close_at(t, j), path + "()"
        elif c == "[":
            j, path = close_at(t, j), path + "[]"
        elif c in "?!" and t[j + 1:j + 2] == ".":
            j += 1
        elif c == ".":
            if t[j + 1:j + 2] == "(":                  # Go type assertion
                e = close_at(t, j + 1)
                j, path = e, f"({t[j + 2:e - 1].strip()})" if lang == "go" else "?"
                continue
            m = IDENT_RE.match(t, j + 1)
            if not m:
                return "?", j
            j, path = m.end(), path + "." + m.group(0)
        else:
            break
    rest = re.compile(r"[ \t]*").match(t, j).end()
    if lang in ("ts", "js"):
        m = re.compile(r"[ \t]+as[ \t]+(?!const\b)([\w$.\[\]]+)").match(t, j)
        if m:
            return f"({m.group(1)})", m.end()
    if rest < n and t[rest] not in "\n\r;,{}):]":
        return "?", j
    return (path if len(path) <= PATH_MAX else "?"), j


def params_of(lang, s):
    """[(name, type or None)] of a parameter list's inside."""
    parts, out = split_top(s), []
    if lang == "go":
        named = [re.match(r"^(\w+)\s+(\S.*)$", p, re.S) for p in parts]
        if not any(m and m.group(1) not in ("chan", "func", "map", "interface", "struct") for m in named):
            return [(None, p) for p in parts]
        typ = None
        for p, m in zip(reversed(parts), reversed(named)):
            if m:
                typ = m.group(2).strip()
                out.append((m.group(1), typ))
            else:
                out.append((p, typ))
        return out[::-1]
    for p in parts:
        p = re.sub(r"^(?:@\w+(?:\([^)]*\))?\s*)?(?:(?:public|private|protected|readonly|override)\s+)*", "", p).lstrip("*. ")
        m = re.match(r"^([\w$]+)\s*\??\s*(?::\s*(.+?))?\s*(?:=(?!>).*)?$", p, re.S)
        if m:
            out.append((m.group(1), re.sub(r"\s+", " ", m.group(2)) if m.group(2) else None))
    return out


def go_sig(params, rets):
    norm = lambda ts: ",".join(re.sub(r"\b\w+\.(?=\w)", "", re.sub(r"\s+", "", t or "")) for _n, t in ts)
    return norm(params) + ">" + norm(rets)


def signature(lang, t, i):
    """(params, first return type or None, Go signature) of the function whose name ends at t[i]."""
    p = t.find("(", i)
    if p < 0 or p - i > 200:
        return [], None, None
    e = close_at(t, p)
    params = params_of(lang, t[p + 1:e - 1])
    if lang == "go":
        m = re.compile(r"[ \t]*").match(t, e)
        k = m.end()
        if t[k:k + 1] == "(":
            rets = params_of("go", t[k + 1:close_at(t, k) - 1])
        else:
            m = re.compile(r"((?:func\([^)]*\)|interface\{\}|struct\{\}|[^{\n])*)").match(t, k)
            rets = [(None, m.group(1).strip())] if m.group(1).strip() else []
        return params, (rets[0][1] if rets else None), go_sig(params, rets)
    m = re.compile(r"\s*->\s*([^:\n]+(?:\[[^\]]*\])?)\s*:" if lang == "py" else r"\s*:\s*([^{=;\n]+?)\s*(?:\{|=>|;|\n)").match(t, e)
    return params, (m.group(1).strip() if m else None), None


ASSIGN_RE = {
    "go": re.compile(r"(?m)(?:^|[;{(]|\bif|\bfor|\bswitch|\bvar)[ \t]*([A-Za-z_]\w*)((?:[ \t]*,[ \t]*\w+)*)[ \t]*(?::=|=(?!=))[ \t]*(?=(range\b)?)"),
    "py": re.compile(r"(?m)^[ \t]*((?:self\.)?[A-Za-z_]\w*)((?:[ \t]*,[ \t]*\w+)*)[ \t]*(?::[ \t]*([^=\n]+?)[ \t]*)?=(?!=)[ \t]*"),
    "ts": re.compile(r"(?m)(?:\b(?:const|let|var)[ \t]+|^[ \t]*(?=this\.))((?:this\.)?[A-Za-z_$][\w$]*)()[ \t]*(?::[ \t]*([^=;\n]+?)[ \t]*)?=(?![=>])[ \t]*\n?[ \t]*"),
}


def field_types(lang, body):
    """Fields and embedded/base types from a struct, interface or class body (text inside the braces)."""
    fields, embeds, methods = {}, [], {}
    depth = 0
    for off, l in enumerate(body.split("\n")):
        s = l.strip()
        if depth == 0 and s:
            m = re.match(r"^([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\(", s)
            if lang == "go" and m:
                e = close_at(s, m.end() - 1)
                ps, _r, sig = signature("go", s, len(m.group(1)))
                methods[m.group(1)] = [off, sig if e <= len(s) and s.count("(") == s.count(")") else None, _r]
            elif lang == "go":
                m = re.match(r"^([A-Za-z_]\w*(?:\s*,\s*\w+)*)\s+([^`\"/]+)", s)
                if m:
                    for n in re.split(r"\s*,\s*", m.group(1)):
                        fields[n] = f"({m.group(2).strip()})"
                elif re.match(r"^\*?[\w.]+(?:\[[^\]]*\])?\s*(?:$|[`\"/])", s):
                    embeds.append(re.match(r"^\*?([\w.]+)", s).group(1))
            else:
                m = re.match(r"^(?:(?:public|private|protected|readonly|static|declare)\s+)*([\w$]+)\s*[?!]?\s*:\s*([^=;,(]+?)\s*[;,=]?\s*(?:$|=)", s)
                if m:
                    fields[m.group(1)] = f"({m.group(2)})"
                else:
                    m = re.match(r"^(?:(?:public|private|protected|readonly|static)\s+)*([\w$]+)\s*=\s*(?=new\b)", s)
                    if m:
                        fields[m.group(1)] = path_at("ts", s, m.end())[0]
        depth += sum(l.count(c) for c in "{([") - sum(l.count(c) for c in "})]")
        depth = max(depth, 0)
    return fields, embeds, methods


def aliases_of(lang, rel, text):
    """({local name: import target}, [star targets]). Go: the import path; Python: `a.b` or `a.b:name`; TS: `spec:name`."""
    al, star = {}, []
    if lang == "go":
        for b in re.findall(r'(?ms)^import\s*(?:\((.*?)^\s*\)|((?:[\w.]+\s+)?"[^"\n]+"))', text):
            for m in re.finditer(r'(?m)^\s*(?:([\w.]+)\s+)?"([^"\n]+)"', b[0] or b[1]):
                if m.group(1) == ".":
                    star.append(m.group(2))
                elif m.group(1) != "_":
                    seg = [x for x in m.group(2).split("/") if not re.fullmatch(r"v\d+", x)] or [m.group(2)]
                    al[m.group(1) or re.sub(r"\.v\d+$", "", seg[-1])] = m.group(2)
    elif lang == "py":
        pkg = rel.split("/")[:-1]
        for m in re.finditer(r"(?m)^[ \t]*from[ \t]+(\.*)([\w.]*)[ \t]+import[ \t]+(?:\(([^)]*)\)|([^\n;#]+))", text):
            base = m.group(2)
            if m.group(1):
                up = pkg[:len(pkg) - (len(m.group(1)) - 1)]
                base = "/" + ".".join(up + ([base] if base else []))      # "/": rooted at the repo, not on a search path
            for it in re.sub(r"#[^\n]*", "", m.group(3) or m.group(4)).replace("\\", " ").split(","):
                w = it.split()
                if not w:
                    continue
                if w[0] == "*":
                    star.append(base)
                else:
                    al[w[2] if len(w) == 3 and w[1] == "as" else w[0]] = f"{base}:{w[0]}"
        for m in re.finditer(r"(?m)^[ \t]*import[ \t]+([^\n;#(]+)", text):
            for it in m.group(1).split(","):
                w = it.split()
                if len(w) == 3 and w[1] == "as":
                    al[w[2]] = w[0]
                elif w and re.fullmatch(r"[\w.]+", w[0]):
                    al.setdefault(w[0].split(".")[0], w[0].split(".")[0])
    elif lang in ("ts", "js"):
        for m in re.finditer(r"\b(import|export)\s+(?:type\s+)?([\w$*{][^'\"`;=()]*?)\s*from\s*['\"]([^'\"]+)['\"]", text):
            spec, body = m.group(3), m.group(2)
            br = re.search(r"\{([^}]*)\}", body)
            for it in (br.group(1).split(",") if br else []):
                w = re.sub(r"^\s*type\s+", "", it).split()
                if w:
                    al[w[2] if len(w) == 3 else w[0]] = f"{spec}:{w[0]}"
            head = re.sub(r"\{[^}]*\}", "", body)
            ns = re.search(r"\*\s+as\s+([\w$]+)", head)
            if ns:
                al[ns.group(1)] = f"{spec}:*"
            elif "*" in head:
                star.append(spec)
            d = re.match(r"\s*([A-Za-z_$][\w$]*)", head)
            if d and m.group(1) == "import":
                al[d.group(1)] = f"{spec}:default"
        for m in re.finditer(r"\b(?:const|let|var)\s+([\w$]+)\s*=\s*(?:React\.)?lazy\(\s*\(\)\s*=>\s*import\(\s*['\"]([^'\"]+)['\"]\s*\)(?:\s*\.then\([^)]*\)?\s*=>\s*\(\{\s*default:\s*\w+\.(\w+))?", text):
            al[m.group(1)] = f"{m.group(2)}:{m.group(3) or 'default'}"
        for m in re.finditer(r"\b(?:const|let|var)\s+(\{[^}]*\}|[\w$]+)\s*=\s*(?:await\s+)?(?:require|import)\(\s*['\"]([^'\"]+)['\"]\s*\)", text):
            if m.group(1)[0] == "{":
                for it in m.group(1)[1:-1].split(","):
                    w = re.split(r"\s*:\s*", it.strip())
                    if w[0]:
                        al[w[-1]] = f"{m.group(2)}:{w[0]}"
            else:
                al[m.group(1)] = f"{m.group(2)}:*"
    return al, star


def call_facts(lang, rel, text, defs):
    """(aliases, stars, {def index: attrs}, file variables, [(owner index or None, rel, callee, path, line)])."""
    t = blank(lang, text)
    starts = [0]
    for m in re.finditer("\n", t):
        starts.append(m.end())
    line_of = lambda pos: bisect.bisect_right(starts, pos)
    tl = "ts" if lang == "js" else lang
    al, star = aliases_of(lang, rel, text)
    types = ("struct", "interface", "type")
    own = [None] * (len(starts) + 2)
    order = sorted(range(len(defs)), key=lambda k: (defs[k][0], -defs[k][4]))
    parent = {}
    for k in order:
        i, _q, _s, kind, end = defs[k]
        parent[k] = own[i] if i < len(own) else None
        for j in range(i, min(end, len(own) - 1) + 1):
            own[j] = k
    attrs, env, gvars = {}, {None: {}}, {}
    skip = {(d[0], d[2]) for d in defs}
    cls_of = lambda k: defs[k][1].rsplit(".", 1)[0] if k is not None and "." in defs[k][1] else None
    by_name = {d[1]: k for k, d in enumerate(defs)}
    ev = []                                        # (offset, 0 assign | 1 use, …) in text order
    for k in order:
        i, qual, simple, kind, end = defs[k]
        a, b = starts[i - 1], (starts[end] if end < len(starts) else len(t))
        env[k] = {}
        if kind in types or kind == "class":
            br = t.find("{", a, b)
            if tl == "py":
                m = re.compile(r"\s*class\s+\w+\s*(?:\[[^\]]*\])?\s*\(").match(t, a)
                bases = [x for x in split_top(t[m.end():close_at(t, m.end() - 1) - 1]) if "=" not in x] if m else []
                attrs[k] = {"embeds": [re.sub(r"\[.*", "", x, flags=re.S) for x in bases], "fields": {}}
                for m in re.finditer(r"(?m)^[ \t]+(\w+)[ \t]*:[ \t]*([^=\n]+)", t[a:b]):
                    if own[line_of(a + m.start(1))] == k:
                        attrs[k]["fields"][m.group(1)] = f"({m.group(2).strip()})"
            elif br >= 0:
                f, e, ms = field_types(tl, t[br + 1:close_at(t, br, 400000) - 1])
                if tl == "ts":
                    head = t[a:br]
                    e = re.findall(r"(?:extends|implements|,)\s+([\w$.]+)", head)
                    m = re.search(r"\bconstructor\s*\(", t[br:b])
                    if m:
                        inside = t[br + m.end():close_at(t, br + m.end() - 1) - 1]
                        for p in split_top(inside):
                            if re.match(r"^(?:@\w+(?:\([^)]*\))?\s*)?(?:public|private|protected|readonly)\b", p):
                                for n, ty in params_of("ts", p):
                                    if ty:
                                        f[n] = f"({ty})"
                base_line = line_of(br + 1)
                attrs[k] = {"fields": f, "embeds": e, "methods": {n: [base_line + v[0]] + v[1:] for n, v in ms.items()}}
            elif tl == "go":
                m = re.match(r"type\s+\w+\s*=?\s*(.+)", t[a:b])
                attrs[k] = {"under": m.group(1).strip()} if m else {}
            continue
        m = re.compile(r"\b%s\b" % re.escape(simple)).search(t, a)
        if tl == "go":
            r = re.compile(r"func\s*\(\s*(\w+)\s+([^)]*)\)\s*(\w+)").match(t, a)
            if r:
                env[k][r.group(1)] = f"({r.group(2).strip()})"
                m = re.compile(r"\w+").match(t, r.start(3))
        ps, ret, sig = signature(tl, t, m.end()) if m else ([], None, None)
        attrs[k] = {"ret": f"({ret})" if ret and ret not in ("None", "void") else None, "sig": sig if kind == "method" else None}
        for n, ty in ps:
            if n:
                env[k][n] = f"({ty})" if ty else "?"
        c = cls_of(k)
        if c and tl == "py" and ps and ps[0][0] in ("self", "cls"):
            env[k][ps[0][0]] = f"({c})"
        if c and tl == "ts":
            env[k]["this"] = f"({c})"
    for m in ASSIGN_RE.get(tl, ASSIGN_RE["go"]).finditer(t):
        ty = m.group(3)
        ev.append((m.end(), 0, m.group(1), m.group(2), ty, m.start(1)))
    if tl == "go":
        for m in re.finditer(r"(?m)(?:^|\bvar)[ \t]*(?<=var )([A-Za-z_]\w*)[ \t]+([\w.*\[\]]+)[ \t]*$", t):
            ev.append((m.end(), 0, m.group(1), "", "=" + m.group(2), m.start(1)))
        for m in re.finditer(r"\bfunc\s*\(", t):
            for n, ty in params_of("go", t[m.end():close_at(t, m.end() - 1) - 1]):
                if n and ty and t[starts[line_of(m.start()) - 1]:m.start()].strip():
                    ev.append((m.end(), 0, n, "", "=" + ty, m.start()))
    if tl == "py":
        for m in re.finditer(r"\bwith\s+([^\n]+?)\s+as\s+(\w+)", t):
            ev.append((m.start(1), 0, m.group(2), "", None, m.start(1)))
        for m in re.finditer(r"\bfor\s+(\w+)((?:\s*,\s*\w+)*)\s+in\s+", t):
            ev.append((m.end(), 0, m.group(1), m.group(2), "[]", m.start(1)))
    if tl == "ts":
        for m in re.finditer(r"\b(?:const|let|var)\s+\{([^{}]*)\}\s*=\s*", t):
            for it in m.group(1).split(","):
                w = re.split(r"\s*:\s*", re.sub(r"=.*", "", it).strip())
                if w[0] and w[0][0] != ".":
                    ev.append((m.end(), 0, w[-1], "", "." + w[0], m.start(1)))
    for m in CALL_RE.finditer(t):
        ev.append((m.start(2), 1, m, "calls"))
    if rel.endswith((".tsx", ".jsx", ".js")):
        for m in JSX_RE.finditer(t):
            ev.append((m.start(2), 1, m, "calls"))
    imp = [m.span() for m in re.finditer(r"(?m)^[ \t]*(?:from[ \t]+[\w.]+[ \t]+)?import\b[ \t]*(?:\([^)]*\)|[^\n]*)" if tl == "py" else
                                         r"(?m)^[ \t]*(?:import|export)\b[^;'\"()=]*?\bfrom\b", t)] if tl in ("py", "ts") else []
    ends = [b for _a, b in imp]
    for rx in ((REF_RE, DECO_RE) if tl == "py" else (REF_RE,)):
        for m in rx.finditer(t):
            j = bisect.bisect_right(ends, m.start(2))
            if j == len(imp) or m.start(2) < imp[j][0]:          # naming it in an import is not using it
                ev.append((m.start(2), 1, m, "refs"))
    ev.sort(key=lambda x: (x[0], x[1]))

    def look(k, name):
        while True:
            if name in env.get(k, ()):
                return env[k][name]
            if k is None:
                return None
            k = parent[k]

    def subst(k, path):
        if path == "?" or path.startswith("("):
            return path
        root = re.match(r"[\w$]*", path).group(0)
        v = look(k, root)
        if v is None:
            return path
        p = v + path[len(root):] if v != "?" else "?"
        return p if len(p) <= PATH_MAX else "?"

    out = []
    for e in ev:
        ln = line_of(e[5] if e[1] == 0 else e[0])
        k = own[ln] if ln < len(own) else None
        if e[1] == 0:
            pos, _z, name, more, ty, _s = e
            if ty and ty.startswith("=") or tl != "go" and ty and ty not in ("[]",) and not ty.startswith("."):
                p = f"({ty.lstrip('=').strip()})"
            else:
                p = subst(k, path_at(tl, t, pos + (len("range") if ty == "range" else 0))[0])
                if p != "?" and ty in ("range", "[]"):
                    p += "[]"
                elif p != "?" and ty and ty.startswith("."):
                    p += ty
            if name.startswith(("self.", "this.")):
                c = by_name.get(cls_of(k)) if k is not None else None
                if c is not None and p != "?":
                    attrs.setdefault(c, {}).setdefault("fields", {}).setdefault(name.split(".", 1)[1], p)
                continue
            if ty == "range" or (ty == "[]" and more and tl == "py"):      # `for i, v := range xs`: v is the element
                names = [x.strip() for x in more.split(",") if x.strip()]
                env[k][name] = "?"
                for n in names:
                    env[k][n] = p if ty == "range" else "?"
                continue
            if k is not None and defs[k][3] == "class":
                if p != "?":
                    attrs[k]["fields"].setdefault(name, p)
                continue
            if k is not None and defs[k][3] in types:
                continue
            for n in [x.strip() for x in more.split(",") if x.strip()]:
                if n != "_":
                    env[k][n] = "?"
            if tl == "py" and more:
                p = "?"
            if p == "?" and env[k].get(name, "?") != "?":
                continue                                # `x = nil`, `x = a or b`: the known type stands
            if k is None and name in al:
                continue                                # `const Page = lazy(() => import(…))`: an import, not a variable
            if k is None:
                gvars[name] = p
            elif name != "_" and not (defs[k][0] == ln and defs[k][2] == name):
                env[k][name] = p
            continue
        m, kind = e[2], e[3]
        chain, callee = re.sub(r"[?!]", "", m.group(1)).rstrip("."), m.group(2)
        if callee in KEYWORDS and (not chain or callee == "append") or len(callee) < 2 or (ln, callee) in skip and kind == "calls" and not chain:
            continue
        if (ln, callee) in skip and tl == "go" and t[starts[ln - 1]:starts[ln - 1] + 5] == "func ":
            continue
        if k is not None and defs[k][3] in types:
            continue
        j = m.start(1) - 1
        while j >= 0 and t[j] in " \t\n":
            j -= 1
        if kind == "calls" and j >= 0 and t[j] == "." and t[max(0, j - 2):j] != "..":
            while j >= 0 and t[j] in " \t\n.?!":
                j -= 1
            p = "?"
            if j >= 0 and t[j] in ")]":                 # New(x).Do(…), xs[i].Do(…)
                b = open_before(t, j)
                r = re.search(r"(?:[A-Za-z_$][\w$]*\.)*[A-Za-z_$][\w$]*$", t[max(0, b - 200):b]) if b > 0 else None
                if r and t[max(0, b - 200) + r.start() - 1] != ".":
                    p = subst(k, r.group(0) + ("()" if t[j] == ")" else "[]"))
                    p = p + ("." + chain if chain else "") if p != "?" else p
            chain = p
        elif chain:
            chain = subst(k, chain)
        else:
            v = look(k, callee)
            if v is not None:                           # a local variable, not the function of that name
                continue
            if kind == "refs" and callee not in al and tl != "go" and callee not in {d[2] for d in defs}:
                continue
            orig = al.get(callee, "").rpartition(":")[2] if tl in ("py", "ts") else ""
            if orig and orig not in ("*", "default", callee):
                out.append((k, kind, orig, "=" + callee, ln))
                continue
        if chain.startswith("?"):
            chain = "?"
        r = re.match(r"\(?[*&]*([A-Za-z_]\w*)\.", chain) or re.match(r"([A-Za-z_]\w*)$", chain)
        if r and re.split(r"[/.:]", al.get(r.group(1), ""))[0] in STD_ROOTS.get(tl, ()):
            continue                                    # a standard-library call: nothing in the repo to reach
        if kind == "refs" and chain == "?":
            continue
        out.append((k, kind, callee, chain if len(chain) <= PATH_MAX else "?", ln))
    return al, star, attrs, gvars, out


def imports_of(lang, rel, text, aliases, stars):
    if lang == "go":
        return sorted(set(aliases.values()) | set(stars) | set(re.findall(r'(?m)^\s*(?:import\s+)?_\s+"([^"\n]+)"', text)))
    if lang in ("ts", "js"):
        return sorted(set(re.findall(r"""(?:from\s+|import\s*\(\s*|require\(\s*|^import\s+)['"]([^'"]+)['"]""", text, re.M)))
    if lang == "py":
        out = set(stars) | set(re.findall(r"(?m)^[ \t]*import[ \t]+([\w.]+)", text)) | \
            {x.strip().split()[0] for m in re.findall(r"(?m)^[ \t]*import[ \t]+([\w., \t]+)", text) for x in m.split(",") if x.strip()}
        for v in aliases.values():                      # `from pkg import mod` may name a module: record both readings
            mod, c, item = v.rpartition(":")
            if c:
                out |= {mod, (mod if mod.endswith("/") or not mod else mod + ".") + item}
        return sorted(x for x in out if x.strip("/"))
    if lang in ("java", "kt"):
        return sorted(set(re.findall(r"^import\s+([\w.]+)", text, re.M)))
    if lang == "rs":
        return sorted(set(re.findall(r"^\s*use\s+((?:crate|super|self)::[\w:]+)", text, re.M)))
    return []


def ex_code(o, text, is_test):
    rel = o.rel
    lang = CODE_EXT.get(os.path.splitext(rel)[1])
    lines = text.split("\n")
    fid = f"file:{rel}"
    defs = [(i, q, s_, k, max(e, i)) for (i, q, s_, k, e) in DEFS.get(lang, lambda _l: [])(lines)]
    aliases, stars, facts, gvars, uses = call_facts(lang, rel, text, defs)
    top = {"pkg": (re.findall(r"(?m)^package\s+(\w+)", text) or [None])[0] if lang == "go" else None,
           "default": (re.findall(r"(?m)^export\s+default\s+(?:async\s+)?(?:function\*?\s+|class\s+)?(?:memo\(|React\.memo\()?(\w+)", text) or [None])[0]
           if lang in ("ts", "js") else None} if lang in ("go", "ts", "js") else {}
    o.node(fid, "file", rel, line=1, end_line=len(lines), lang=lang, test=is_test or None, tokens=len(text) // 4,
           aliases=aliases, stars=stars, gvars=gvars, **top)
    for imp in imports_of(lang, rel, text, aliases, stars):
        o.edge(fid, "imports", f"imp:{lang}:{imp}", line=None)
    for (k, rel_, callee, path, ln) in uses:
        o.edge(f"sym:{rel}#{defs[k][1]}" if k is not None else fid, rel_, f"name:{callee}", line=ln, q=path)
    for di, (i, qual, simple, kind, end) in enumerate(defs):
        body = "\n".join(lines[i - 1:end])
        sid = f"sym:{rel}#{qual}"
        o.node(sid, "symbol", qual, line=i, end_line=end, simple=simple, symkind=kind,
               hash=hashlib.sha1(body.encode()).hexdigest()[:12], test=is_test or None,
               **{k: v for k, v in facts.get(di, {}).items() if v})
        o.edge(fid, "defines", sid, line=i)
        if kind == "class" or kind in ("struct", "interface", "type"):
            continue
        for mm in re.finditer(r"\b(FROM|JOIN|INTO|UPDATE|DELETE\s+FROM)\s+[`\"]?(?:\w+\.)?([a-z_][a-z0-9_]*)", body, re.I):
            word = mm.group(2).lower()
            if word in ("select", "set", "where", "the", "a", "values", "only", "lateral"):
                continue
            rel_ = "writes" if mm.group(1).upper() in ("INTO", "UPDATE") or mm.group(1).upper().startswith("DELETE") else "reads"
            o.edge(sid, rel_, f"table:{word}", line=i + body[:mm.start()].count("\n"))
    m = re.search(r"__tablename__\s*=\s*['\"](\w+)['\"]", text) or re.search(r"func\s*\([^)]*\)\s*TableName\(\)\s*string\s*\{\s*return\s*\"(\w+)\"", text)
    if m:
        o.edge(fid, "maps_table", f"table:{m.group(1).lower()}", line=tci.line_of(text, m.start()))

    def enclosing(line):
        best = None
        for (i, qual, simple, kind, end) in defs:
            if i <= line <= end and (best is None or i >= best[0]):
                best = (i, qual)
        return f"sym:{rel}#{best[1]}" if best else fid

    for (meth, path, handler, ln) in routes_of(lang, rel, text, lines):
        e = ep_id(meth, path)
        o.edge(fid, "route", e, line=ln, handler=handler, confidence="regex")
    for (meth, path, ln) in client_calls(lang, text):
        o.edge(enclosing(ln), "calls_endpoint", ep_id(meth, path), line=ln, confidence="regex")
    for m in re.finditer(r"<Route\s+[^>]*?path=[\"'{`]+([^\"'}`]+)[\"'}`]+[^>]*?(?:element=\{\s*<(\w+)|component=\{(\w+))", text):
        o.edge(f"route:{norm_path(m.group(1))}", "renders", f"component:{m.group(2) or m.group(3)}", line=tci.line_of(text, m.start()))
    for m in re.finditer(r"\bpath:\s*['\"`]([^'\"`]+)['\"`]\s*,\s*(?:element:\s*<(\w+)|component:\s*(\w+))", text):
        o.edge(f"route:{norm_path(m.group(1))}", "renders", f"component:{m.group(2) or m.group(3)}", line=tci.line_of(text, m.start()))


def ex_tests(o, text, rel):
    """Test cases exactly as tc-inventory.py's scan_tests() sees them."""
    fn = os.path.basename(rel)
    if fn.endswith(".go"):
        found = tci.cases_go(text)
    elif re.search(r"\.[cm]?[jt]sx?$", fn):
        found = tci.cases_js(text)
    elif fn.endswith(".py"):
        found = tci.cases_py(text)
    elif fn.endswith(".rs"):
        if "#[test]" not in text and "#[tokio::test" not in text:
            return False
        found = tci.cases_rs(text)
    elif re.search(r"\.(java|kt)$", fn):
        found = tci.cases_jvm(text)
    else:
        found = tci.cases_maestro(rel, text)
    for k, (name, ln, skipped) in enumerate(found):
        ids = sorted(tci.ids_in(name))
        tid = f"test:{rel}::{name}"
        o.node(tid, "test", name[:200], line=ln, skipped=bool(skipped), ids=ids, ord=k)
        for i in ids:
            o.edge(tid, "verifies", f"tcid:{i}", line=ln, skipped=bool(skipped) or None)
    for m in tci.TC_RE.finditer(text):
        o.node(f"tcmention:{tci.norm(m)}", "tc_mention", tci.norm(m), line=tci.line_of(text, m.start()))
    for m in tci.RANGE_RE.finditer(text):
        o.node(f"testrange:{rel}:{tci.line_of(text, m.start())}", "test_range", m.group(0),
               line=tci.line_of(text, m.start()))
    return True


# Rung-2 hook: map a language to a callable(o, text, is_test) that emits the same node/edge schema with
# confidence "compiler"/"ast". Leave None to use the regex rung. (go list -json + gopls, the TypeScript
# compiler API via node, Python ast, tree-sitter.) An extractor that raises falls back to the regex rung.
CODE_EXTRACTORS = {"go": None, "ts": None, "js": None, "py": None, "java": None, "kt": None, "rs": None}


# ─── the find index (interactive questions): one row per section / symbol / route / test / table / report ──────
# Rows are a pure function of one file (like the graph), so incremental == full holds for the index too.
FTS_BODY_MAX = 12000
DEC_RE = re.compile(r"(?<![A-Za-z0-9-])D-?(\d{1,4})(?![\w-])")
FACT_RE = re.compile(r"(?<![A-Za-z0-9-])F-(\d{1,4})(?![\w-])")
ADR_RE = re.compile(r"(?<![A-Za-z0-9-])(ADR|AD)-(\d{1,4})(?![\w-])")
SHALL_RE = re.compile(r"\bshall\b", re.I)
DOCSTRING_Q = ('"' * 3, "'" * 3)


def refs_in(text):
    """{canonical ID} mentioned in a text: FR/NFR/OBJ, TC, D-n (D-002 == D2), F-n, AD-n/ADR-n, endpoints."""
    out = set(REQ_RE.findall(text))
    out |= {f"TC-{a}-{n}" for a, n in TC_ID_RE.findall(text)}
    out |= {f"D-{int(n)}" for n in DEC_RE.findall(text)}
    out |= {f"F-{int(n)}" for n in FACT_RE.findall(text)}
    out |= {f"{k}-{int(n)}" for k, n in ADR_RE.findall(text)}
    out |= {ep_id(m.group(1), m.group(2)) for m in EP_RE.finditer(text)}
    return out


def _clean(s):
    s = re.sub(r"<!--.*?-->|<[^>]+>", " ", s)
    s = re.sub(r"^[-*+>]\s+|^\d+[.)]\s+", "", s.strip())
    s = s.replace("**", "").replace("`", "").replace("__", "")
    return re.sub(r"\s+", " ", s).strip(" |")


def summarize(title, lines):
    """Heading + the first SHALL/EARS line, else the first sentence of the first prose line. No LLM."""
    first, in_code = None, False
    for l in lines[:80]:
        st = l.strip()
        if st.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not st or st.startswith(("#", "<!--", "---", "===")) or re.fullmatch(r"[\s|:-]+", st):
            continue
        if SHALL_RE.search(st):
            if st.startswith("|"):
                st = next((c for c in st.strip("|").split("|") if SHALL_RE.search(c)), st)
            return f"{title} — {_clean(st)}"
        if first is None and not st.startswith("|"):
            first = _clean(st)
    if first:
        first = re.split(r"(?<=[.!?])\s", first)[0]
        return f"{title} — {first}"
    return title


def words_of(ident):
    return re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", ident).replace("_", " ").replace(".", " ").replace("/", " ")


def md_rows(o, dkind, phase, text):
    """One row per heading, spanning its OWN lines (to the next heading of any level), + a preamble row.
    A bare heading (no own lines) is kept only when it is the file's last line, so its title stays findable."""
    lines = text.split("\n")
    heads, in_code = [], False
    for i, l in enumerate(lines, 1):
        if l.strip().startswith("```"):
            in_code = not in_code
            continue
        if not in_code and l.startswith("#"):
            h = HEADING_RE.match(l.strip())
            if h:
                heads.append((i, strip_md(h.group(2)), True))
    bounds = heads
    if not heads or heads[0][0] > 1:
        bounds = [(1, os.path.basename(o.rel), False)] + heads
    for k, (s0, title, is_head) in enumerate(bounds):
        e0 = bounds[k + 1][0] - 1 if k + 1 < len(bounds) else len(lines)
        while e0 > s0 and not lines[e0 - 1].strip():
            e0 -= 1
        own = lines[s0 - 1:e0]
        if not "\n".join(own).strip():
            continue
        for (c0, c1, ctitle) in md_chunks(lines, s0, e0, title, is_head):
            part = lines[c0 - 1:c1]
            body = "\n".join(part)
            refs = {r: 0 for r in refs_in(body)}
            for r in refs_in(ctitle if c0 != s0 or not is_head else title):
                refs[r] = 1
            skip = 1 if (c0 == s0 and is_head) or ctitle != title else 0
            o.doc(dkind, phase, c0, c1, ctitle, summarize(ctitle, part[skip:]), body[:FTS_BODY_MAX], refs)


ITEM_START_RE = re.compile(r"^\s{0,3}(?:[-*+]\s+|\|\s*)?\**\s*((?:FR|NFR|OBJ|CON|OQ)(?:-[A-Z]+)*-\d+[a-z]?|D-?\d{1,4}|F-\d{1,4})\b(?!-)")
CHUNK_LINES = 60


def md_chunks(lines, s0, e0, title, is_head):
    """A long section is split so a hit points at a small span: at each requirement/decision item that starts a
    line (when the section holds 2+ of them), and every CHUNK_LINES lines. Short sections stay one row."""
    if e0 - s0 + 1 <= CHUNK_LINES and not any(ITEM_START_RE.match(lines[i - 1]) for i in range(s0 + 1, e0 + 1)):
        return [(s0, e0, title)]
    starts = [i for i in range(s0 + (1 if is_head else 0), e0 + 1) if ITEM_START_RE.match(lines[i - 1])]
    cuts = sorted({s0} | (set(starts) if len(starts) >= 2 or (starts and e0 - s0 + 1 > CHUNK_LINES) else set()))
    out = []
    for k, c0 in enumerate(cuts):
        c1 = cuts[k + 1] - 1 if k + 1 < len(cuts) else e0
        while c1 > c0 and not lines[c1 - 1].strip():
            c1 -= 1
        if c0 > s0 and not "\n".join(lines[c0 - 1:c1]).strip():
            continue
        t = title
        if c0 in starts:
            t = _clean(lines[c0 - 1])[:120] or title
        for x0 in range(c0, c1 + 1, CHUNK_LINES):
            x1 = min(c1, x0 + CHUNK_LINES - 1)
            out.append((x0, x1, t if x0 == c0 else f"{t} (cont. L{x0})"))
    return out


def json_strings(j, out, budget=6000):
    """Flatten a JSON report's string/number leaves into 'key: value' lines (bounded)."""
    if sum(len(x) for x in out) > budget:
        return
    if isinstance(j, dict):
        for k, v in j.items():
            if isinstance(v, str) or (isinstance(v, (int, float)) and not isinstance(v, bool)):
                out.append(f"{k}: {v}")
            else:
                json_strings(v, out, budget)
    elif isinstance(j, list):
        for v in j[:200]:
            json_strings(v, out, budget)
    elif isinstance(j, str):
        out.append(j)


def fts_extract(o, kind, phase, text):
    rel = o.rel
    base = os.path.basename(rel)
    if kind == "phasedoc":
        dk = "screen" if re.search(r"\.(wireframe|ui-spec)\.md$", base) else "spec" if "/specs/" in rel else "phasedoc"
        md_rows(o, dk, phase, text)
    elif kind in ("brd", "ledger", "doc", "phase_note", "report_md", "requirement"):
        md_rows(o, {"phase_note": "note", "report_md": "report"}.get(kind, kind), phase, text)
    elif kind in ("report_json", "manifest"):
        try:
            j = json.loads(text)
        except ValueError:
            return
        strs = []
        json_strings(j, strs)
        body = "\n".join(strs)[:FTS_BODY_MAX]
        head = ""
        if isinstance(j, dict):
            g_ = j.get("gate") if isinstance(j.get("gate"), dict) else {}
            bits = [f"{k} {j[k]}" for k in ("tier", "verdict", "status", "total", "passed", "failed")
                    if isinstance(j.get(k), (str, int)) and not isinstance(j.get(k), bool)]
            if g_:
                bits.append(f"gate {g_.get('state') or ('passed' if g_.get('passed') else 'not passed')}")
            if isinstance(j.get("goal"), str):
                bits.append(j["goal"][:100])
            head = ", ".join(bits)
        title = f"phase {phase} manifest" if kind == "manifest" else base
        o.doc("manifest" if kind == "manifest" else "report", phase, 1, text.count("\n") + 1, title,
              f"{title} — {head}" if head else title, body, {r: 0 for r in refs_in(body)})
    elif kind in ("code", "test"):
        lines = text.split("\n")
        for (nid, nk, name, ph, _f, line, end, attrs) in o.nodes:
            a = json.loads(attrs)
            if nk == "symbol":
                sig = lines[line - 1].strip() if 0 < line <= len(lines) else ""
                doc = ""
                nxt = lines[line].strip() if line < len(lines) else ""
                prev = lines[line - 2].strip() if line >= 2 else ""
                if nxt.startswith(DOCSTRING_Q):
                    doc = nxt.strip("\"' ") or (lines[line + 1].strip() if line + 1 < len(lines) else "")
                elif prev.startswith(("//", "#", "/*", "*")) and not prev.startswith("#!"):
                    doc = prev.lstrip("/#* ")
                o.doc("symbol", None, line, end or line, name,
                      f"{a.get('symkind', 'symbol')} {name} — {sig[:110]}" + (f" — {doc[:80]}" if doc else ""),
                      f"{words_of(name)} {words_of(rel)} {sig} {doc}", {f"sym:{name.lower()}": 1})
            elif nk == "test":
                ids = a.get("ids") or []
                o.doc("test", None, line, line, name, f"test {name}" + (f" [{', '.join(ids[:4])}]" if ids else ""),
                      f"{words_of(name)} {words_of(rel)}", {i: 0 for i in ids})
        for (src, rl, dst, _f, line, attrs) in o.edges:
            if rl == "route":
                a = json.loads(attrs)
                o.doc("route", None, line, line, dst[3:], f"route {dst[3:]} → {a.get('handler')}",
                      f"{dst[3:]} {words_of(dst[3:])} {words_of(str(a.get('handler')))} {words_of(rel)}", {dst: 1})
    elif kind in ("migration", "prisma"):
        for (nid, nk, name, ph, _f, line, end, attrs) in o.nodes:
            if nk == "table":
                o.doc("table", None, line, line, f"table {name}", f"table {name} — created in {base}",
                      f"{name} {words_of(name)} table migration {words_of(rel)}", {f"table:{name}": 1})


def extract(rel, kind, phase, text):
    o = Out(rel)
    if kind == "phasedoc":
        ex_phasedoc(o, text, phase)
    elif kind == "brd":
        ex_brd(o, text)
    elif kind == "requirement":
        ex_requirement(o, text)
    elif kind == "ledger":
        ex_ledger(o, text)
    elif kind == "stitch":
        ex_stitch(o, text)
    elif kind in ("roster", "exec", "phase_sha", "phase_gate", "manifest", "report_json", "report_md"):
        ex_agent_state(o, text, kind, phase)
    elif kind == "migration":
        ex_sql(o, text)
    elif kind == "prisma":
        ex_prisma(o, text)
    elif kind in ("code", "test"):
        is_test = kind == "test"
        if is_test:
            ex_tests(o, text, rel)
        elif rel.endswith(".rs") and is_test_path(rel):
            is_test = ex_tests(o, text, rel)          # tc-inventory.py: a .rs file is a test file iff it has #[test]
        if os.path.splitext(rel)[1] in CODE_EXT:
            rung2 = CODE_EXTRACTORS.get(CODE_EXT[os.path.splitext(rel)[1]])
            done = False
            if rung2:
                try:
                    rung2(o, text, is_test)
                    done = True
                except Exception:          # rung 2 is best effort; regex rung is the floor
                    done = False
            if not done:
                ex_code(o, text, is_test)
    fts_extract(o, kind, phase, text)
    return o


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# The graph store
# ═══════════════════════════════════════════════════════════════════════════════════════════════
class Graph:
    def __init__(self, root, graph_dir=None):
        self.root = os.path.abspath(root)
        self.dir = os.path.abspath(graph_dir or os.environ.get("SDLC_GRAPH_DIR") or
                                   os.path.join(self.root, "agent_state", "graph"))
        os.makedirs(self.dir, exist_ok=True)
        gi = os.path.join(self.dir, ".gitignore")
        if not os.path.exists(gi):
            with open(gi, "w") as f:
                f.write("# rebuildable: python3 .claude/hooks/sdlc-graph.py build\ngraph.sqlite*\ngraph.jsonl\n.lock\n")
        self.path = os.path.join(self.dir, "graph.sqlite")
        self.db = sqlite3.connect(self.path, timeout=60)
        self.db.executescript(SCHEMA)
        self.fts5 = True
        try:
            self.db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(title, body, tokenize='porter unicode61')")
        except sqlite3.OperationalError:       # no FTS5 in this sqlite: plain table, LIKE ranking in find
            self.fts5 = False
            self.db.execute("CREATE TABLE IF NOT EXISTS fts(title TEXT, body TEXT)")
        if self.meta("schema_version") not in (None, SCHEMA_VERSION):
            self.wipe()
        self.stats = {}
        self.cache = {}

    # ── meta / lock ──
    def meta(self, k):
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
        return r[0] if r else None

    def set_meta(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, v))

    def wipe(self):
        for t in ("nodes", "edges", "files", "meta", "docs", "docids", "fts"):
            self.db.execute(f"DELETE FROM {t}")

    def q(self, sql, *a):
        return self.db.execute(sql, a).fetchall()

    # ── discovery ──
    def walk(self):
        out = {}
        for base, dirs, files in os.walk(self.root):
            relbase = os.path.relpath(base, self.root)
            relbase = "" if relbase == "." else relbase.replace(os.sep, "/")
            keep = []
            for d in sorted(dirs):
                if d in WALK_PRUNE:
                    continue
                if relbase == "agent_state" and d not in ("phases", "reconciliation"):
                    continue                     # only phase evidence; not junit dumps, sessions, the graph itself
                if os.path.abspath(os.path.join(base, d)) == self.dir:
                    continue
                keep.append(d)
            dirs[:] = keep
            for fn in files:
                rel = f"{relbase}/{fn}" if relbase else fn
                kind, phase = classify(rel)
                if kind:
                    out[rel] = (kind, phase)
        return out

    # ── indexing ──
    def forget_docs(self, rel):
        self.db.execute("DELETE FROM fts WHERE rowid IN (SELECT id FROM docs WHERE file=?)", (rel,))
        self.db.execute("DELETE FROM docs WHERE file=?", (rel,))
        self.db.execute("DELETE FROM docids WHERE file=?", (rel,))

    def forget(self, rel):
        self.db.execute("DELETE FROM nodes WHERE file=?", (rel,))
        self.db.execute("DELETE FROM edges WHERE file=?", (rel,))
        self.db.execute("DELETE FROM files WHERE path=?", (rel,))
        self.forget_docs(rel)

    def index(self, rel, kind, phase, raw=None):
        p = os.path.join(self.root, rel)
        try:
            st = os.stat(p)
            raw = raw if raw is not None else open(p, "rb").read()
        except OSError:
            self.forget(rel)
            return
        text = raw.decode("utf-8", errors="replace") if len(raw) <= MAX_FILE_BYTES else ""
        o = extract(rel, kind, phase, text)
        self.db.execute("DELETE FROM nodes WHERE file=?", (rel,))
        self.db.execute("DELETE FROM edges WHERE file=?", (rel,))
        self.db.executemany("INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?)", o.nodes)
        self.db.executemany("INSERT INTO edges VALUES(?,?,?,?,?,?)", o.edges)
        self.forget_docs(rel)
        for (dk, ph, s0, e0, title, summ, body, refs) in o.docs:
            cur = self.db.execute("INSERT INTO docs(file, kind, phase, start, end_, title, summary, body) VALUES(?,?,?,?,?,?,?,?)",
                                  (rel, dk, ph, s0, e0, title, summ, body))
            self.db.execute("INSERT INTO fts(rowid, title, body) VALUES(?,?,?)", (cur.lastrowid, title, body))
            self.db.executemany("INSERT INTO docids VALUES(?,?,?,?)", [(cur.lastrowid, r, d, rel) for r, d in sorted(refs.items())])
        self.db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?,?)",
                        (rel, kind, hashlib.sha256(raw).hexdigest(), st.st_size, int(st.st_mtime_ns)))

    def build(self, incremental=False, export=True):
        t0 = time.time()
        lockf = open(os.path.join(self.dir, ".lock"), "w")
        fcntl.flock(lockf, fcntl.LOCK_EX)
        try:
            cur = self.walk()
            known = {r[0]: r[1:] for r in self.q("SELECT path, kind, sha, size, mtime FROM files")}
            head = (git(self.root, "rev-parse", "HEAD") or "").strip() or None
            mode = ("incremental" if incremental and known and self.meta("built_at")
                    and self.meta("extractor") == EXTRACTOR_SIG else "full")
            changed = removed = 0
            if mode == "full":
                self.wipe()
                for rel in sorted(cur):
                    self.index(rel, *cur[rel])
                changed = len(cur)
            else:
                gitset = set()
                last = self.meta("head")
                if last and head and last != head:
                    gitset |= set((git(self.root, "diff", "--name-only", last, head) or "").splitlines())
                for l in (git(self.root, "status", "--porcelain", "--untracked-files=all") or "").splitlines():
                    gitset.add(l[3:].split(" -> ")[-1].strip('"'))
                for rel in sorted(cur):
                    kind, phase = cur[rel]
                    k = known.get(rel)
                    p = os.path.join(self.root, rel)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    if k and k[0] == kind and rel not in gitset and k[2] == st.st_size and k[3] == int(st.st_mtime_ns):
                        continue
                    raw = open(p, "rb").read()
                    if k and k[0] == kind and k[1] == hashlib.sha256(raw).hexdigest():
                        self.db.execute("UPDATE files SET size=?, mtime=? WHERE path=?", (st.st_size, int(st.st_mtime_ns), rel))
                        continue
                    self.index(rel, kind, phase, raw)
                    changed += 1
                for rel in sorted(set(known) - set(cur)):
                    self.forget(rel)
                    removed += 1
            self.set_meta("schema_version", SCHEMA_VERSION)
            self.set_meta("extractor", EXTRACTOR_SIG)
            self.set_meta("head", head or "")
            self.set_meta("built_at", now_iso())
            self.set_meta("root", self.root)
            if mode == "full":
                self.set_meta("full_built_at", now_iso())
                self.set_meta("full_head", head or "")
            stale = bool(changed or removed or self.meta("export_stale") == "1" or not os.path.exists(os.path.join(self.dir, "graph.jsonl")))
            self.set_meta("export_stale", "1" if stale and not export else "0")
            self.db.commit()
            if stale and export:                  # a text dump for diffs, written by `build`: queries never read it
                self.export()
            self.stats = {"mode": mode, "files": len(cur), "reindexed": changed, "removed": removed,
                          "seconds": round(time.time() - t0, 2), "head": head}
            return self.stats
        finally:
            fcntl.flock(lockf, fcntl.LOCK_UN)
            lockf.close()

    def export(self):
        tmp = os.path.join(self.dir, "graph.jsonl.tmp")
        with open(tmp, "w") as f:
            for r in self.db.execute("SELECT id, kind, name, phase, file, line, end_line, attrs FROM nodes "
                                     "ORDER BY id, file, line, kind, attrs"):
                d = {"t": "node", "id": r[0], "kind": r[1], "name": r[2], "phase": r[3], "file": r[4],
                     "line": r[5], "end_line": r[6]}
                d.update(json.loads(r[7] or "{}"))
                f.write(json.dumps(d, sort_keys=True) + "\n")
            for r in self.db.execute("SELECT src, rel, dst, file, line, attrs FROM edges "
                                     "ORDER BY src, rel, dst, file, line, attrs"):
                d = {"t": "edge", "src": r[0], "rel": r[1], "dst": r[2], "file": r[3], "line": r[4]}
                d.update(json.loads(r[5] or "{}"))
                f.write(json.dumps(d, sort_keys=True) + "\n")
        os.replace(tmp, os.path.join(self.dir, "graph.jsonl"))

    # ── node helpers ──
    def nodes(self, where, *a):
        out = []
        for r in self.q(f"SELECT id, kind, name, phase, file, line, end_line, attrs FROM nodes WHERE {where}", *a):
            d = {"id": r[0], "kind": r[1], "name": r[2], "phase": r[3], "file": r[4], "line": r[5], "end_line": r[6]}
            d.update(json.loads(r[7] or "{}"))
            out.append(d)
        return out

    def edges(self, where, *a):
        out = []
        for r in self.q(f"SELECT src, rel, dst, file, line, attrs FROM edges WHERE {where}", *a):
            d = {"src": r[0], "rel": r[1], "dst": r[2], "file": r[3], "line": r[4]}
            d.update(json.loads(r[5] or "{}"))
            out.append(d)
        return out

    def phases(self):
        return sorted({r[0] for r in self.q("SELECT DISTINCT phase FROM nodes WHERE phase IS NOT NULL")})


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# TC inventory + gate
# ═══════════════════════════════════════════════════════════════════════════════════════════════
def spec_inventory(g, phase):
    """{id: row} for a phase with tc-inventory.py's precedence (an inventory row beats a passing mention; the
    first row wins; two inventory rows = duplicate) + expanded definition ranges (only where no row exists)."""
    rows = g.nodes("kind='tc' AND phase=? ORDER BY file, line", phase)
    spec, dup = {}, {}
    for r in [r for r in rows if not r.get("from_range")]:
        r["where"] = f"{r['file']}:{r['line']}"
        prev = spec.get(r["name"])
        if prev is None or (r.get("inventory") and not prev.get("inventory")):
            spec[r["name"]] = r
        elif r.get("inventory") and prev.get("inventory"):
            dup.setdefault(r["name"], [prev["where"]]).append(r["where"])
    expanded = []
    for r in [r for r in rows if r.get("from_range")]:
        r["where"] = f"{r['file']}:{r['line']}"
        if r["name"] not in spec:
            spec[r["name"]] = r
            expanded.append(r["name"])
    return spec, dup, sorted(set(expanded))


def discover_results(g, phase):
    out = []
    for d in (f"agent_state/phases/{phase}/reports",):
        p = os.path.join(g.root, d)
        if not os.path.isdir(p):
            continue
        for fn in sorted(os.listdir(p)):
            if not fn.endswith(".json"):
                continue
            try:
                j = json.load(open(os.path.join(p, fn)))
            except (OSError, ValueError):
                continue
            if isinstance(j, dict) and j.get("schema") == "sdlc.test-results/v1" and j.get("tier") not in TIER_SIDECAR_EXCLUDE:
                out.append(os.path.join(p, fn))
    return out


def tc_inventory(g, phase, results=None, diff_base=None, gate_mode=False, policy=None):
    """The same computation as tc-inventory.py main(), over the graph, plus the graph-only checks.

    D-002: the graph-only checks (TC_GATE_CHECKS) block only when the gate policy enforces them; otherwise each
    is a WARNING (inv["warnings"]), never counted in `failed`. Everything tc-inventory.py counts always blocks."""
    phase = int(phase)
    policy = policy or load_gate_policy(g.root)
    strict = policy["strict"]
    spec, dup_in_phase, expanded = spec_inventory(g, phase)
    # cross-phase duplicates: tc-inventory's (both rows real) always block; one that exists only because a range
    # was expanded (here or in the other phase) is the range_ids check
    others, others_range = {}, {}
    for p in g.phases():
        if p == phase:
            continue
        for r in g.nodes("kind='tc' AND phase=?", p):
            if r["name"] in spec:
                (others_range if r.get("from_range") else others).setdefault(r["name"], set()).add(str(p))
    dups, range_dups = {}, {}
    for k in set(others) | set(others_range):
        ps_real = others.get(k, set()) if not spec[k].get("from_range") else set()
        ps_all = others.get(k, set()) | others_range.get(k, set())
        if ps_real:
            dups[k] = sorted(ps_real, key=int)
        if ps_all - ps_real:
            range_dups[k] = sorted(ps_all - ps_real, key=int)
    if "range_ids" in strict:
        for k, ps in range_dups.items():
            dups[k] = sorted(set(dups.get(k, [])) | set(ps), key=int)
    named = {}
    for t in g.nodes("kind='test' ORDER BY file, line"):
        for i in t.get("ids") or []:
            named.setdefault(i, []).append(t)
    anywhere = {r[0] for r in g.q("SELECT DISTINCT name FROM nodes WHERE kind='tc_mention'")}
    ranges = [f"{r['file']}:{r['line']}: {r['name']}" for r in g.nodes("kind='test_range' ORDER BY file, line")]
    res_by_id, results_used, results_err = {}, [], []
    if results is not None:
        for p in results:
            try:
                sc = json.load(open(p))
            except (OSError, ValueError) as e:
                results_err.append(f"{p}: {e}")
                continue
            results_used.append(os.path.relpath(p, g.root) if os.path.isabs(p) else p)
            for c in sc.get("cases", []) or []:
                for i in c.get("ids", []) or []:
                    res_by_id.setdefault(i, []).append(c.get("verdict", ""))
    results_mode = results is not None and bool(results)
    range_strict = "range_ids" in strict
    cases, missing, failing, skipped_only, comment_only, range_uncovered = [], [], [], [], [], []
    for tid, meta in sorted(spec.items()):
        blocking = meta["priority"] in ("HIGH", "MEDIUM")
        live = [c for c in named.get(tid, []) if not c.get("skipped")]
        if results_mode:
            vs = res_by_id.get(tid, [])
            if any(v in ("FAIL", "FLAKY") for v in vs):
                v = "FAIL"
                failing.append(tid)          # a test that RAN and FAILED blocks, range-defined or not
            elif "PASS" in vs:
                v = "PASS"
            else:
                v = "UNTESTED"
        else:
            v = "PASS" if live else "UNTESTED"
        if v == "UNTESTED":
            if named.get(tid):
                skipped_only.append(tid)
            elif tid in anywhere:
                comment_only.append(tid)
            if blocking:
                (missing if range_strict or not meta.get("from_range") else range_uncovered).append(tid)
        cases.append({"name": tid, "ids": [tid], "priority": meta["priority"], "tier": meta.get("tier", ""),
                      "verdict": v, "tests": [f"{c['file']}:{c['line']}" for c in live][:5],
                      "spec": meta["where"], "section": meta.get("section", ""),
                      **({"from_range": True} if meta.get("from_range") else {})})
    weak, unack, changes, invalid = [], [], [], []
    base_err = None
    if gate_mode and not diff_base:
        bp = os.path.join(g.root, "agent_state", "phases", str(phase), "base_sha")
        diff_base = open(bp).read().strip() if os.path.exists(bp) else None
        if not diff_base:
            base_err = f"no base commit: agent_state/phases/{phase}/base_sha is missing or empty (Wave 0c writes it) — the test-weakening check can't run"
    if diff_base:
        weak, unack, changes, invalid = tci.weakening(g.root, diff_base, phase)
    malformed = [f"{r['file']}:{r['line']}: {r['name']}" for r in g.nodes("kind='tc_malformed' AND phase=? ORDER BY file, line", phase)]
    spec_ranges = [{"where": f"{r['file']}:{r['line']}", "range": r["name"], "expanded": bool(r.get("expanded")),
                    **({"reason": r["reason"]} if r.get("reason") else {})}
                   for r in g.nodes("kind='spec_range' AND phase=? ORDER BY file, line", phase)]
    # in warn mode, uncovered range-defined IDs are neither required nor counted (tc-inventory's total)
    blocking_ids = [k for k, m in spec.items() if m["priority"] in ("HIGH", "MEDIUM") and (range_strict or not m.get("from_range"))]
    gate_blockers, found = [], {}
    if gate_mode and not results_mode:
        found["results_required"] = [f"no runner results: no sdlc.test-results/v1 sidecar in agent_state/phases/{phase}/reports/ "
                                     "(an ID counts only when a test named with it RAN and PASSED)"]
    if results_err:
        gate_blockers += [f"unreadable results sidecar {e}" for e in results_err]
    if base_err:
        found["base_sha_required"] = [base_err]
    if malformed:
        found["malformed_ids"] = malformed
    if not range_strict and (range_uncovered or range_dups):
        by = {c["name"]: c for c in cases}
        found["range_ids"] = ([f"{t} ({by[t]['priority']}, {by[t]['tier'] or 'no tier'}) uncovered — {by[t]['spec']} [defined by a range]"
                               for t in range_uncovered]
                              + [f"{t} (from a range) is also defined by phase(s) {', '.join(ps)}" for t, ps in sorted(range_dups.items())])
    if policy.get("error"):
        gate_blockers.append("gate policy: " + policy["error"])
    warnings = []
    for chk in TC_GATE_CHECKS:
        items = found.get(chk)
        if not items:
            continue
        if chk in strict:
            if chk in ("results_required", "base_sha_required"):
                gate_blockers += items
            # malformed_ids: blocking_lines lists inv["graph"]["malformed_ids"]; range_ids: already in missing/dups
        else:
            warnings.append({"check": chk, "count": len(items), "what": TC_GATE_CHECKS[chk][0],
                             "examples": items[:WARN_EXAMPLES], "items": items, "fix": TC_GATE_CHECKS[chk][1],
                             "enforce": f"sdlc-graph.py policy --strict-check {chk}"})
    failed = (len(set(missing) | set(failing)) + len(dups) + len(dup_in_phase) + len(ranges) + len(unack)
              + (len(malformed) if "malformed_ids" in strict else 0) + len(gate_blockers))
    sha, dirty = tci.code_state(g.root)
    has_rows = bool(spec) if range_strict else any(not m.get("from_range") for m in spec.values())
    verdict = "PASS" if has_rows and failed == 0 else ("BLOCKED" if not has_rows else "FAIL")
    return {
        "schema": "sdlc.test-results/v1", "tier": "tc-inventory", "source": "sdlc-graph", "verdict": verdict,
        "phase": phase, "total": len(blocking_ids),
        "passed": len(blocking_ids) - len({x for x in set(missing) | set(failing) if x in set(blocking_ids)}),
        "failed": failed, "skipped": len(skipped_only), "flaky": 0, "code_sha": sha, "dirty": dirty,
        "mode": "results" if results_mode else "source", "results": results_used,
        "missing": missing, "failing": failing, "skipped_only": skipped_only, "comment_only": comment_only,
        "duplicate_ids": dups, "duplicate_in_phase": dup_in_phase, "range_annotations": ranges,
        "weakening": weak, "weakening_unacknowledged": unack, "test_changes": changes, "test_change_invalid": invalid,
        "warning_count": sum(w["count"] for w in warnings), "warnings": warnings,
        "policy": {"strict_checks": sorted(strict), "warn_checks": sorted(set(TC_GATE_CHECKS) - strict),
                   "source": policy["source"], "decision": "D-002"},
        "graph": {"range_expanded_ids": expanded, "range_uncovered_ids": range_uncovered, "spec_ranges": spec_ranges,
                  "malformed_ids": malformed, "gate_blockers": gate_blockers, "diff_base": diff_base, "graph_head": g.meta("head")},
        "cases": cases, "ts": now_iso(),
    }


def blocking_lines(inv):
    """One `BLOCKING: …` line per reason (verify-gate.sh reads these)."""
    out = []
    by = {c["name"]: c for c in inv["cases"]}
    if inv["verdict"] == "BLOCKED":
        out.append(f"no TC inventory rows under docs/design/phases/{inv['phase']}/ (a phase with no TC IDs can't pass)")
    for t in inv["missing"]:
        c = by.get(t, {})
        why = "only skipped tests" if t in inv["skipped_only"] else "only a comment" if t in inv["comment_only"] else \
              "no test named with it" + (" ran and passed" if inv["mode"] == "results" else "")
        out.append(f"{t} ({c.get('priority')}, {c.get('tier') or 'no tier'}) uncovered: {why} — {c.get('spec')}"
                   + (" [defined by a range]" if c.get("from_range") else ""))
    for t in inv["failing"]:
        out.append(f"{t} failing: a test named with it FAILED/FLAKY in {', '.join(inv['results']) or 'the results'}")
    for t, ps in sorted(inv["duplicate_ids"].items()):
        out.append(f"{t} is also defined by phase(s) {', '.join(ps)} — IDs are project-unique")
    for t, ws in sorted(inv["duplicate_in_phase"].items()):
        out.append(f"{t} has {len(ws)} inventory rows in this phase: {', '.join(ws)}")
    for r in inv["range_annotations"]:
        out.append(f"range annotation in a test covers nothing: {r}")
    for w in inv["weakening_unacknowledged"]:
        out.append(f"test weakening {w['kind']} at {w['file']}:{w['line']} — needs {w.get('needs', 'an acknowledgement')}")
    if "malformed_ids" in inv.get("policy", {}).get("strict_checks", TC_GATE_CHECKS):
        for m in inv["graph"]["malformed_ids"]:
            out.append(f"malformed TC ID in an inventory table (row is invisible to the inventory): {m}")
    out += inv["graph"]["gate_blockers"]
    return out


def warning_lines(inv):
    """One `WARNING: …` line per warn-mode check (D-002): count, first examples, the fix, how to enforce it."""
    out = []
    for w in inv.get("warnings", []):
        more = f" (+{w['count'] - len(w['examples'])} more)" if w["count"] > len(w["examples"]) else ""
        body = w["examples"][0] if w["check"] in ("results_required", "base_sha_required") else \
            f"{w['count']} {w['what']}: {'; '.join(w['examples'])}{more}"
        out.append(f"[{w['check']}] {body} — fix: {w['fix']} "
                   f"— a warning under D-002 until `{w['enforce']}`")
    return out


def roster_summary(g, phase):
    r = g.nodes("kind='roster' AND phase=?", phase)
    required = r[0].get("required", []) if r else []
    lines = sorted(g.nodes("kind='exec' AND phase=?", phase), key=lambda d: d["line"])
    last, completed, failed_after = {}, set(), {}
    for e in lines:
        a, st = e.get("agent"), e.get("status")
        if not a:
            continue
        last[a] = e
        if st == "completed":
            completed.add(a)
            failed_after.pop(a, None)
        elif st == "failed":
            failed_after[a] = e["line"]
    reports = {}
    for e in lines:
        if e.get("status") == "completed" and e.get("report"):
            reports[e["agent"]] = e["report"]
    rep_state = []
    for a, rp in sorted(reports.items()):
        exists = os.path.isfile(os.path.join(g.root, rp))
        side = os.path.splitext(rp)[0] + ".json"
        sc = g.nodes("id=?", f"sidecar:{side}")
        md = g.nodes("id=?", f"report:{rp}")
        st = {"agent": a, "report": rp, "exists": exists}
        if sc:
            st.update({k: sc[0].get(k) for k in ("verdict", "total", "failed", "flaky", "code_sha", "dirty")})
        elif md and md[0].get("blocking") is not None:
            st["blocking"] = md[0]["blocking"]
        rep_state.append(st)
    return {"roster_present": bool(r), "required": required, "missing": [a for a in required if a not in completed],
            "dangling_failed": sorted(failed_after), "reports": rep_state}


def evidence_summary(g, phase):
    sha, dirty = tci.code_state(g.root)
    out = []
    for s in g.nodes("kind='sidecar' AND phase=? ORDER BY file", phase):
        if s.get("tier") in TIER_SIDECAR_EXCLUDE and "reconciliation" not in s["file"]:
            continue
        bad_cases = len([1 for e in g.edges("src=? AND rel='result'", s["id"]) if e.get("verdict") in ("FAIL", "FLAKY")])
        out.append({"file": s["file"], "tier": s.get("tier"), "verdict": s.get("verdict"), "total": s.get("total"),
                    "failed": s.get("failed"), "flaky": s.get("flaky"), "failing_case_ids": bad_cases,
                    "stale": bool(sha and s.get("code_sha") and s.get("code_sha") != sha)})
    recon = []
    for r in g.nodes("kind='report' AND phase=? ORDER BY file", phase):
        if "/reconciliation/" in r["file"] and r["file"].endswith(".md"):
            recon.append({"file": r["file"], "blocking": r.get("blocking")})
    return {"code_sha": sha, "dirty": dirty, "sidecars": out, "reconcilers": recon}


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# Queries
# ═══════════════════════════════════════════════════════════════════════════════════════════════
def tests_for(g, tid):
    return g.nodes("kind='test' AND id IN (SELECT src FROM edges WHERE rel='verifies' AND dst=?) ORDER BY file, line", f"tcid:{tid}")


def results_for(g, tid, phase=None):
    rows = g.edges("rel='result' AND dst=?" + (" AND src IN (SELECT id FROM nodes WHERE kind='sidecar' AND phase=?)" if phase else ""),
                   *([f"tcid:{tid}"] + ([phase] if phase else [])))
    vs = [r.get("verdict") for r in rows]
    return "FAIL" if any(v in ("FAIL", "FLAKY") for v in vs) else "PASS" if "PASS" in vs else ("UNTESTED" if rows else None)


def cmd_tc(g, a):
    phase = int(a.phase)
    if a.spec_only:                 # {id: priority} for the results converters — range-defined IDs included
        spec, _, expanded = spec_inventory(g, phase)
        dest = a.out or os.path.join(g.dir, f"tc-priorities-phase-{phase}.json")
        os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
        with open(dest, "w") as f:
            json.dump({k: v["priority"] for k, v in sorted(spec.items())}, f, indent=1)
        return {"_line": f"phase {phase}: {len(spec)} spec TC IDs ({len(expanded)} from definition ranges) -> {dest}"}
    results = None if a.source else (a.results if a.results else discover_results(g, phase))
    inv = tc_inventory(g, phase, results=results or None, diff_base=a.diff_base or None)
    if a.out:                       # the whole inventory, tc-inventory.py's JSON shape + the graph's extra checks
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w") as f:
            json.dump(inv, f, indent=1)
        return {"_line": f"sdlc-graph tc phase {phase}: {inv['verdict']} {inv['passed']}/{inv['total']} HIGH+MEDIUM "
                         f"({inv['mode']} mode, {len(inv['results'])} sidecar(s)); missing {len(inv['missing'])}, failing "
                         f"{len(inv['failing'])}, range-expanded IDs {len(inv['graph']['range_expanded_ids'])}, malformed "
                         f"{len(inv['graph']['malformed_ids'])}; warnings {inv['warning_count']} (D-002 warn mode: "
                         f"{', '.join(inv['policy']['warn_checks']) or 'none'}); detail {a.out}",
                "_rc": 0 if inv["verdict"] == "PASS" else 1}
    tiers = [t.strip().lower() for t in (a.tier or "").split(",") if t.strip()]
    prios = [p.strip().upper() for p in (a.priority or "").split(",") if p.strip()]
    rows = []
    for c in inv["cases"]:
        if tiers and c["tier"] not in tiers:
            continue
        if prios and c["priority"] not in prios:
            continue
        done = c["verdict"] == "PASS"
        st = a.status or "all"
        if st == "todo" and done or st == "done" and not done:
            continue
        if st == "missing" and c["name"] not in inv["missing"] or st == "failing" and c["name"] not in inv["failing"]:
            continue
        rows.append(c)
    ids = {c["name"] for c in rows}
    return {"phase": phase, "mode": inv["mode"], "verdict": inv["verdict"], "covered": f"{inv['passed']}/{inv['total']} HIGH+MEDIUM",
            "filter": {"tier": tiers or None, "priority": prios or None, "status": a.status or "all"},
            "counts": {k: len([x for x in inv[k] if x in ids]) for k in ("missing", "failing", "comment_only", "skipped_only")},
            "rows": [{"tc": c["name"], "priority": c["priority"], "tier": c["tier"], "verdict": c["verdict"], "spec": c["spec"],
                      "tests": c["tests"][:3],
                      **({"note": "comment only"} if c["name"] in inv["comment_only"] else
                         {"note": "skipped only"} if c["name"] in inv["skipped_only"] else {}),
                      **({"from_range": True} if c.get("from_range") else {})} for c in rows],
            "problems": {"duplicate_ids": {k: v for k, v in inv["duplicate_ids"].items() if k in ids},
                         "duplicate_in_phase": {k: v for k, v in inv["duplicate_in_phase"].items() if k in ids},
                         "malformed_ids": inv["graph"]["malformed_ids"] if not (tiers or prios) else len(inv["graph"]["malformed_ids"]),
                         "range_expanded_ids": len(inv["graph"]["range_expanded_ids"])},
            "warnings": warning_lines(inv), "policy": inv["policy"]}


def section_rows(g, sids):
    out = []
    key = lambda x: (x.split("#L")[0], int(x.rsplit("#L", 1)[1]) if "#L" in x else 0)
    for sid in sorted(set(sids), key=key):
        n = g.nodes("id=?", sid)
        if n:
            n = n[0]
            out.append({"where": f"{n['file']}:{n['line']}-{n['end_line']}", "title": n["name"], "tokens": n.get("tokens")})
        elif sid.startswith("doc:"):
            d = g.nodes("id=?", sid)
            out.append({"where": sid[4:], "title": "(whole file)", "tokens": d[0].get("tokens") if d else None})
    return out


def handlers_for(g, ep):
    """[(symbol id or file, file, line, confidence)] for an endpoint id. Exact path first, then suffix match."""
    out = []
    rows = g.edges("rel='route' AND dst=?", ep)
    if not rows:
        meth, path = ep[3:].split(" ", 1)
        for e in g.edges("rel='route' AND (dst LIKE ? OR dst LIKE ?)", f"ep:{meth} %{path}", f"ep:ANY %{path}"):
            out_path = e["dst"].split(" ", 1)[1]
            if path.endswith(out_path) or out_path.endswith(path):
                rows.append(dict(e, confidence="suffix"))
        seg = path.strip("/").split("/")              # a router mounted elsewhere: its routes are a tail of the full path
        for k in range(1, len(seg) if not rows else 0):
            tail = "/" + "/".join(seg[k:])
            if not re.search(r"\w", tail.replace("{}", "")):
                break
            hit = g.edges("rel='route' AND dst IN (?,?)", f"ep:{meth} {tail}", f"ep:ANY {tail}")
            if hit:
                rows = [dict(e, confidence="suffix") for e in hit]
                break
    tests = {r[0] for r in g.q("SELECT path FROM files WHERE kind='test'")} if len(rows) > 1 else set()
    rows = [e for e in rows if e["file"] not in tests] or rows
    for e in rows:
        h = e.get("handler")
        syms = [s for s in g.nodes("kind='symbol' AND id LIKE ?", f"%#%{h}") if s.get("simple") == h and not s.get("test")]
        same = [s for s in syms if s["file"] == e["file"]]
        dirs = imported_dirs(g, e["file"]) if not same else set()
        imported = [s for s in syms if os.path.dirname(s["file"]) in dirs or os.path.splitext(s["file"])[0] in dirs]
        R = resolver(g)                               # the route line names the handler (`certHandler.BulkRevoke`): follow it when it resolves
        exact = [s for s in syms if any(R.reaches(x, s) not in (None, "?") for x in g.edges(
            "file=? AND line BETWEEN ? AND ? AND rel IN ('refs','calls') AND dst=?", e["file"], e["line"], e["line"] + 3, f"name:{h}"))] if len(syms) > 1 else []
        pick, conf = (exact, "+type") if exact else (same, "") if same else (imported, "+import") if imported else (syms, "+name")
        if pick:
            for s in pick[:3]:
                out.append({"handler": s["id"], "span": f"{s['file']}:{s['line']}-{s['end_line']}", "route_at": f"{e['file']}:{e['line']}",
                            "confidence": e.get("confidence", "regex") + conf})
        else:
            out.append({"handler": h, "span": None, "route_at": f"{e['file']}:{e['line']}", "confidence": e.get("confidence", "regex")})
    return out


def imported_dirs(g, file):
    """Repo dirs / module stems that `file` imports (Go module packages, relative TS/JS, Python dotted)."""
    out = set()
    lang = CODE_EXT.get(os.path.splitext(file)[1])
    for e in g.edges("src=? AND rel='imports'", f"file:{file}"):
        spec_ = e["dst"].split(":", 2)[2]
        if lang == "go":
            out |= {resolver(g).go_dir(spec_)} - {None}
        elif lang in ("ts", "js") and spec_.startswith("."):
            out.add(os.path.normpath(os.path.join(os.path.dirname(file), spec_)).replace(os.sep, "/"))
        elif lang == "py":
            out.add(spec_.strip("/").replace(".", "/"))
    return out


def phase_endpoints(g, phase):
    return sorted({r[0] for r in g.q("SELECT DISTINCT id FROM nodes WHERE kind='endpoint' AND phase=?", phase)})


# ─── role profiles: which spec sections a non-test role reads ─────────────────────────────────────
# A spec is split into READING UNITS: its preamble (title + intro) and each section at the first heading level
# that repeats (## in a "# Title / ## …" spec). A unit's category comes from its title; content signals
# (SIG_RES) and endpoint mentions refine it. A profile keeps whole units, keeps only the child sections that
# carry a signal ("refine"), or skips the unit — and every skipped unit is listed with its span, so the agent
# can open it when its work touches it. Nothing is hidden; the list is the floor, not the ceiling.
UNIT_CATS = [
    ("test", re.compile(r"test (case|coverage|plan|matrix|scenario)|tests? required|\binventory\b|\btc[- ]?(ids?|rows?)\b|verification matrix")),
    ("trace", re.compile(r"traceab|requirements? map")),
    ("perf", re.compile(r"performance|latency|throughput|\bslos?\b|capacity")),
    ("ui", re.compile(r"\bdom\b|\bcss\b|component tree|layout|wireframe|\bscreens?\b|\b(4|four) states\b|^(the )?states\b|"
                      r"interaction|bindings?|accessib|a11y|responsive|visual|design tokens?|archetype|offline|error boundary|"
                      r"\bpages?\b|\bux\b")),
    ("data", re.compile(r"data model|schema|database|\btables?\b|migrations?|entit|\bindex(es)?\b|persistence|storage|backfill|\bddl\b|\berd\b|columns?")),
    ("api", re.compile(r"contracts?|\bapis?\b|endpoints?|routes?|requests?|responses?|envelope|\bwire\b|grpc|graphql|\bevents?\b|"
                       r"webhooks?|interfaces?|payloads?|error codes?")),
    ("edge", re.compile(r"edge cases?|failure modes?|error (cases|handling)|abuse")),
    ("flow", re.compile(r"flows?\b|behaviou?r|algorithms?|pseudocode|state machine|lifecycle|sequence|processing")),
]
UI_DOC_RE = re.compile(r"(?i)(?<![a-z])(ui|ux|screens?|pages?|frontend|front-end|wireframes?|views?)(?![a-z])")
UI_AUDITORS = {"accessibility_auditor", "ui_standards_auditor"}
CROSS_CUT_RE = re.compile(r"(?i)envelope|error|convention|common|shared|auth|pagination|canonical|overview|general")
BACKEND_ROLES = {"backend_developer", "api_developer", "backend_audit_agent"}
DB_ROLES = {"database_agent", "migration_agent"}
UI_ROLES = {"ui_developer": "web", "mobile_developer": "mobile", "ui_audit_agent": None}
PROFILE_ROLES = BACKEND_ROLES | DB_ROLES | set(UI_ROLES) | {
    "code_quality_verifier", "tenant_isolation_verifier", "migration_safety_reviewer", "accessibility_auditor",
    "ui_standards_auditor", "spec_impl_reconciler"}
PROFILE_DESC = {
    "backend": "backend/API developer: every component-spec and contract section except test inventories, BRD "
               "traceability and UI-only sections; screen specs belong to the UI roles",
    "db": "schema roles: data-model sections, sections with schema content (CREATE/ALTER, columns, keys), "
          "acceptance criteria and edge cases",
    "ui": "UI developer: your platform's screen specs (minus test inventories), the contract sections for the endpoints "
          "your screens bind, acceptance criteria",
    "code_quality_verifier": "stub check needs the declared endpoints and their handlers only — no spec prose",
    "tenant_isolation_verifier": "data-model sections + sections that define ownership/tenancy (created_by, owner, "
                                 "'their own', tenant)",
    "migration_safety_reviewer": "data-model / schema sections the migrations must satisfy",
    "accessibility_auditor": "web screen specs' accessibility, states, tokens, layout/markup/component and interaction sections",
    "ui_standards_auditor": "every screen spec section except test inventories (bindings come from the graph)",
    "spec_impl_reconciler": "every spec section except test inventories (spec_test_reconciler's): read each on demand "
                            "while you verify it, using the inventory below",
}


def unit_cat(title):
    t = title.lower()
    for cat, rx in UNIT_CATS:
        if rx.search(t):
            return cat
    return "general"


def doc_lines(g, rel):
    c = g.cache.setdefault("doclines", {})
    if rel not in c:
        c[rel] = read_text(os.path.join(g.root, rel)).split("\n")
    return c[rel]


def span_tokens(g, rel, s, e):
    return sum(len(x) + 1 for x in doc_lines(g, rel)[s - 1:e]) // 4


def doc_units(g, d):
    """[unit] for one spec file: {start, end, title, cat, tokens, sig, eps, children:[same, no children]}."""
    f = d["file"]
    secs = g.nodes("kind='section' AND file=? ORDER BY line", f)
    end = d.get("end_line") or len(doc_lines(g, f))
    eps = [(e["line"], e["dst"]) for e in g.edges("rel='mentions_ep' AND file=?", f)]

    def mk(s, e, title, cat):
        inside = [x for x in secs if s <= x["line"] <= e]
        return {"start": s, "end": e, "title": title, "cat": cat, "tokens": span_tokens(g, f, s, e),
                "sig": set().union(*[set(x.get("sig") or ()) for x in inside]) if inside else set(),
                "eps": {dst for (ln, dst) in eps if ln is not None and s <= ln <= e}}
    counts = {}
    for x in secs:
        counts[x["level"]] = counts.get(x["level"], 0) + 1
    lv = min((k for k, c in counts.items() if c > 1), default=None)
    tops = [x for x in secs if x["level"] == lv] if lv is not None else []
    units = []
    first = tops[0]["line"] if tops else end + 1
    if first > 1:
        units.append(dict(mk(1, first - 1, "(preamble) " + (secs[0]["name"] if secs and secs[0]["line"] < first else ""), "preamble"),
                          children=[]))
    for x in tops:
        u = mk(x["line"], x["end_line"], x["name"], unit_cat(x["name"]))
        kids = [k for k in secs if k["level"] == x["level"] + 1 and x["line"] < k["line"] <= x["end_line"]]
        u["children"] = [mk(k["line"], k["end_line"], k["name"], unit_cat(k["name"])) for k in kids]
        u["intro_end"] = (kids[0]["line"] - 1) if kids else x["end_line"]
        units.append(u)
    return units


def refine(g, f, u, pred):
    """The unit's own intro + the child sections pred keeps; the whole unit when it has no children and pred(u)."""
    if not u.get("children"):
        return [(u["start"], u["end"], u["title"])] if pred(u) else []
    kids = [c for c in u["children"] if pred(c)]
    if not kids:
        return []
    return [(u["start"], u["intro_end"], u["title"] + " (intro)")] + [(c["start"], c["end"], c["title"]) for c in kids]


def profile_choice(role, kind, u, bound, want, g, f):
    """[(start, end, title)] to read from unit u, or a skip reason (str)."""
    cat, sig = u["cat"], u["sig"]
    whole = [(u["start"], u["end"], u["title"])]
    if cat == "test":
        return "test inventory (Wave 3 test agents' work list)"
    if role in BACKEND_ROLES:
        if kind == "screen":
            return "screen spec (UI roles)"
        if kind == "spec" and cat in ("trace", "ui"):
            return "BRD traceability" if cat == "trace" else "UI-only section"
        return whole
    if role in DB_ROLES:
        if kind == "screen":
            return "screen spec (UI roles)"
        if cat in ("data", "preamble") or (kind == "spec" and cat in ("general", "edge")):
            return whole
        got = refine(g, f, u, lambda x: "sql" in x["sig"] or x["cat"] == "data")
        return got or "no schema content"
    if role in UI_ROLES:
        if kind == "screen":
            return whole if want is None or u["platform"] == want else f"{u['platform']} screen (the other UI role)"
        if cat == "preamble" or (kind == "spec" and cat in ("general", "ui")):
            return whole
        if kind == "contract" and (not bound or CROSS_CUT_RE.search(u["title"])):
            return whole
        if kind == "contract" or cat == "api":
            got = refine(g, f, u, lambda x: bool(x["eps"] & bound))
            return got or "no endpoint your screens bind"
        return "backend-only section"
    if role == "code_quality_verifier":
        return "not needed for the quality checks"
    if role == "tenant_isolation_verifier":
        if kind == "screen":
            return "screen spec"
        if cat == "data":
            return whole
        got = refine(g, f, u, lambda x: "owner" in x["sig"])
        return got or "no ownership/tenancy content"
    if role == "migration_safety_reviewer":
        if kind == "screen":
            return "screen spec"
        if cat == "data":
            return whole
        got = refine(g, f, u, lambda x: "sql" in x["sig"] or x["cat"] == "data")
        return got or "no schema content"
    if role == "accessibility_auditor":
        if kind != "screen" or u["platform"] == "mobile":
            return "not a web screen spec" if kind != "screen" else "mobile screen (mobile_platform_auditor)"
        if cat == "preamble" or "a11y" in sig or re.search(r"(?i)accessib|a11y|states?\b|tokens?|css|interaction|focus|keyboard|component|markup|layout|\bdom\b|wireframe|screen|page", u["title"]):
            return whole
        return "no accessibility-relevant content"
    if role == "ui_standards_auditor":
        return whole if kind == "screen" else "bindings come from the graph (screens below)"
    if role == "spec_impl_reconciler":
        return whole
    return whole


def profile_sections(g, phase, role):
    """(read rows, skipped rows, read tokens, whole-dir tokens) for a profile role."""
    docs = g.nodes("kind IN ('spec','screen_spec') AND phase=? ORDER BY file", phase)
    for d in docs:      # a component spec NAMED as UI (08_ui.md, frontend.md) is a screen spec to the UI roles
        base_ = os.path.splitext(os.path.basename(d["file"]))[0]
        d["ui_doc"] = d["kind"] == "screen_spec" or (bool(UI_DOC_RE.search(base_)) and not CONTRACT_RE.search(d["file"]))
        if d["ui_doc"] and not d.get("platform"):
            d["platform"] = "mobile" if MOBILE_RE.search(base_) else "web"
    want = UI_ROLES.get(role)
    if role in UI_ROLES and want and not any(d.get("platform") == want for d in docs if d["ui_doc"]):
        want = None                                   # no screen is marked for this platform: can't tell, read them all
    bound = set()
    if role in UI_ROLES:
        for s in g.nodes("kind='screen' AND phase=?", phase):
            d = next((x for x in docs if x["file"] == s["file"]), None)
            if want is None or (d and d.get("platform") == want):
                bound |= {e["dst"] for e in g.edges("src=? AND rel='binds'", s["id"])}
        for d in docs:
            if d["ui_doc"] and (want is None or d.get("platform") == want):
                bound |= {e["dst"] for e in g.edges("rel='mentions_ep' AND file=?", d["file"])}
    read, skipped, read_tok, whole_tok = [], [], 0, 0
    for d in docs:
        f, base = d["file"], os.path.basename(d["file"])
        kind = ("screen" if d["kind"] == "screen_spec" or (d["ui_doc"] and (role in UI_ROLES or role in UI_AUDITORS))
                else "contract" if CONTRACT_RE.search(base) else "spec")
        whole_tok += d.get("tokens") or 0
        spans, skips = [], []
        units = doc_units(g, d)
        for u in units:
            u["platform"] = d.get("platform")
            ch = profile_choice(role, kind, u, bound, want, g, f)
            if isinstance(ch, str):
                skips.append((u, ch))
            else:
                spans += ch
                if len(ch) > 1:            # refined: the unit's other children are skipped
                    kept = {(s_, e_) for (s_, e_, _) in ch}
                    skips += [(c, "not in your scope") for c in u.get("children", []) if (c["start"], c["end"]) not in kept]
        if spans and not any(s_ == 1 for (s_, _, _) in spans):
            pre = [u for u in units if u["cat"] == "preamble"]
            if pre:
                spans.insert(0, (1, pre[0]["end"], pre[0]["title"]))
                skips = [(u, r) for (u, r) in skips if u["cat"] != "preamble"]
        spans.sort()
        merged = []
        for (s_, e_, t_) in spans:
            if merged and s_ <= merged[-1][1] + 2:
                merged[-1][1] = max(merged[-1][1], e_)
                merged[-1][2].append(t_)
            else:
                merged.append([s_, e_, [t_]])
        if merged:
            tok = sum(span_tokens(g, f, s_, e_) for (s_, e_, _) in merged)
            read_tok += tok
            titles = [re.sub(r"\s+", " ", t)[:34] for m in merged for t in m[2] if not t.startswith("(preamble)")]
            read.append(f"{f}: " + ", ".join(f"{s_}-{e_}" for (s_, e_, _) in merged) + f" (~{tok:,} tok)"
                        + (" — " + "; ".join(titles[:6]) + (f"; +{len(titles) - 6}" if len(titles) > 6 else "") if titles else ""))
        if skips:
            stok = sum(u["tokens"] for (u, _) in skips)
            if not merged:
                skipped.append(f"{f} (whole file, ~{d.get('tokens') or stok:,} tok): {skips[0][1]}")
            else:
                why = {}
                for (u, r) in skips:
                    why.setdefault(r, []).append(f"{u['start']}-{u['end']}")
                skipped.append(f"{f}: ~{stok:,} tok — " + "; ".join(f"{r} {', '.join(v[:4])}{' …' if len(v) > 4 else ''}" for r, v in why.items()))
    return read, skipped, read_tok, whole_tok


def context_profile(g, phase, role):
    read, skipped, read_tok, whole_tok = profile_sections(g, phase, role)
    key = ("backend" if role in BACKEND_ROLES else "db" if role in DB_ROLES else "ui" if role in UI_ROLES else role)
    results = discover_results(g, phase)
    inv = tc_inventory(g, phase, results=results or None)
    tiers = {}
    for c in inv["cases"]:
        tiers[c["tier"] or "?"] = tiers.get(c["tier"] or "?", 0) + 1
    out = {"agent": role, "phase": phase, "profile": PROFILE_DESC[key]}
    want_rf = []                     # only what the role's job uses: verifiers/auditors get no phase prose
    if role in BACKEND_ROLES or role in DB_ROLES or role in UI_ROLES or role == "spec_impl_reconciler":
        want_rf.append("phase_context.md")
    if role in BACKEND_ROLES or role in UI_ROLES:
        want_rf.append("threat_model.md")
    rf = [p for p in (os.path.join("docs", "design", "phases", str(phase), x) for x in want_rf)
          if os.path.exists(os.path.join(g.root, p))]
    out["read_first"] = rf
    out["spec_sections_to_read (file: line spans)"] = read
    out["spec_sections_tokens"] = read_tok
    out["whole_specs_dir_tokens"] = whole_tok
    out["skipped (open on demand: file: start-end)"] = skipped
    spec_tc = {r["name"]: r for r in g.nodes("kind='tc' AND phase=?", phase)}
    eps = phase_endpoints(g, phase)
    if role in BACKEND_ROLES or role in DB_ROLES:
        out["tc_rows_by_tier (tests are Wave 3's; `tc --phase N` lists them)"] = tiers
    if role in BACKEND_ROLES or role in UI_ROLES:
        out["security_rows (TC-SEC: implement the mitigation)"] = [
            f"{c['name']} {c['priority']} {c['spec']} {(spec_tc.get(c['name']) or {}).get('desc', '')[:90]}"
            for c in inv["cases"] if c["name"].startswith("TC-SEC-")]
    if role in BACKEND_ROLES:
        out["endpoints"] = [{"endpoint": e[3:], "handlers": [h["span"] or h["handler"] for h in handlers_for(g, e)[:2]]} for e in eps]
    if role in DB_ROLES:
        out["tables (existing)"] = sorted({r[0][6:] for r in g.q("SELECT DISTINCT id FROM nodes WHERE kind='table'")})
    if role in UI_ROLES:
        want = UI_ROLES[role]
        docs = {d["file"]: d for d in g.nodes("kind='screen_spec' AND phase=?", phase)}
        if want and not any(d.get("platform") == want for d in docs.values()):
            want = None
        scr = [s for s in g.nodes("kind='screen' AND phase=? ORDER BY name", phase)
               if want is None or (docs.get(s["file"]) or {}).get("platform") == want]
        out["screens"] = [{"screen": s["name"], "route": s.get("route"), "spec": s["file"],
                           "binds": [e["dst"][3:] for e in g.edges("src=? AND rel='binds'", s["id"])]} for s in scr]
        bound = sorted({e["dst"] for s in scr for e in g.edges("src=? AND rel='binds'", s["id"])})
        out["bound_endpoints (declared in a contract?)"] = [
            f"{e[3:]} → " + (", ".join(f"{x['file']}:{x['line']}" for x in g.edges("rel='declares' AND dst=?", e)[:2]) or "NOT DECLARED")
            for e in bound]
    if role == "code_quality_verifier":
        rows = [{"endpoint": e[3:], "handlers": [h["span"] or h["handler"] for h in handlers_for(g, e)[:2]]} for e in eps]
        out["endpoints (Check 2: verify each handler is substantive)"] = rows
        out["endpoints_without_handler"] = [r["endpoint"] for r in rows if not r["handlers"]]
    if role == "tenant_isolation_verifier":
        files, _ = changed_since(g, default_base(g, phase))
        id_routes = []
        for e in g.edges("rel='route'"):
            if "{}" in e["dst"] and (files is None or e["file"] in files):
                hs = handlers_for(g, e["dst"])
                id_routes.append(f"{e['dst'][3:]} @{e['file']}:{e['line']} handler "
                                 + (", ".join(h["span"] or h["handler"] for h in hs[:2] if h["route_at"] == f"{e['file']}:{e['line']}") or e.get("handler") or "?"))
        out["id_routes (changed this phase; Step 1 seed — grep for what regex routes miss)"] = sorted(set(id_routes))
    if role == "migration_safety_reviewer":
        files, _ = changed_since(g, default_base(g, phase))
        migs = sorted(f for f in (files or {}) if g.q("SELECT 1 FROM files WHERE path=? AND kind IN ('migration','prisma')", f))
        out["migrations_changed (UP/DOWN to review)"] = [
            {"file": f, "creates": sorted({e["dst"][6:] for e in g.edges("file=? AND rel='creates'", f)}),
             "alters": sorted({e["dst"][6:] for e in g.edges("file=? AND rel='alters'", f)})} for f in migs]
    if role == "accessibility_auditor":
        out["a11y_rows (results: e2e_results.json)"] = [
            f"{c['name']} {c['priority']} {c['tier'] or '?'} {c['spec']} {c['verdict']}" for c in inv["cases"]
            if c["name"].startswith("TC-A11Y-") or SIG_RES["a11y"].search((spec_tc.get(c["name"]) or {}).get("desc", ""))]
        out["screens (web)"] = [{"screen": s["name"], "route": s.get("route"), "spec": s["file"]}
                                for s in g.nodes("kind='screen' AND phase=? ORDER BY name", phase)
                                if (g.nodes("id=?", f"doc:{s['file']}") or [{}])[0].get("platform") != "mobile"]
    if role == "ui_standards_auditor":
        pages = g.nodes("kind='page'")
        base = {norm_path(p["route"]): p["name"] for p in pages if p.get("route")}
        out["screens (all phases)"] = [
            f"{s['name']} p{s['phase']} {s.get('route') or 'no route'} stitch={base.get(norm_path(s['route'])) if s.get('route') else None} "
            f"binds={','.join(sorted({(x.get('shape') or 'OBJECT')[0] + ':' + x['dst'][3:] for x in g.edges('src=? AND rel=?', s['id'], 'binds')}))}"
            for s in g.nodes("kind='screen' ORDER BY phase, name")]
    if role == "spec_impl_reconciler":
        rows = [(e[3:], handlers_for(g, e)) for e in eps]
        out["endpoints declared → handler (Level 1)"] = [f"{e} → {(hs[0]['span'] or hs[0]['handler']) if hs else 'MISSING'}" for e, hs in rows]
        files, _ = changed_since(g, default_base(g, phase))
        declared_all = {r[0] for r in g.q("SELECT DISTINCT id FROM nodes WHERE kind='endpoint'")}
        out["routes changed this phase with no contract (impl → spec)"] = sorted({
            f"{e['dst'][3:]} @{e['file']}:{e['line']}" for e in g.edges("rel='route'")
            if (files is None or e["file"] in files) and e["dst"] not in declared_all})
        types = g.nodes("kind='type' AND phase=? ORDER BY name", phase)
        tdefs = {}
        for t in types:
            hit = [s for s in g.nodes("kind='symbol' AND name=?", t["name"]) if not s.get("test")]
            tdefs[t["name"]] = f"{hit[0]['file']}:{hit[0]['line']}" if hit else "NOT FOUND (by name)"
        out["contract types → code"] = [f"{k} ({next(t['file'] for t in types if t['name'] == k)}) → {v}" for k, v in sorted(tdefs.items())]
        in_scope = sorted({e["src"][4:] for e in g.edges("rel='assigned_to' AND dst=?", f"phase:{phase}")})
        mentioned = {e["dst"][4:] for e in g.edges("rel='mentions_req' AND file LIKE ?", f"docs/design/phases/{phase}/specs/%")}
        out["FRs in scope with no spec section"] = [r for r in in_scope if r not in mentioned]
    out["note"] = ("Read the listed spans (file: start-end) instead of the whole specs/ directory; open a skipped span when "
                   "your work touches it. Lists ending '… +N more' were capped: re-run with --full. Code links are rung-1 "
                   "regex (by name): confirm before you act on one.")
    return out


PROTECTED_KEYS = ("spec_sections_to_read (file: line spans)", "read_first")


def cmd_context(g, a):
    phase, role = int(a.phase), a.agent
    if role in PROFILE_ROLES:
        return context_profile(g, phase, role)
    tiers = ROLE_TIERS.get(role)
    results = discover_results(g, phase)
    inv = tc_inventory(g, phase, results=results or None)
    rows = [c for c in inv["cases"] if (tiers is None or c["tier"] in tiers or (c["tier"] == "" and role in ROLE_TIERS))]
    focus = getattr(a, "focus_specs", None)               # a brief for one component: only its spec's rows
    if focus:
        rows = [c for c in rows if any(os.path.basename(f) in (c["spec"] or "") for f in focus)]
    todo = [c for c in rows if c["verdict"] != "PASS"]
    done = [c["name"] for c in rows if c["verdict"] == "PASS"]
    todo.sort(key=lambda c: ({"HIGH": 0, "MEDIUM": 1, "LOW": 2}.get(c["priority"], 3), c["name"]))
    # the spec sections to read: each todo row's inventory section + every section that mentions the ID
    sids = set()
    spec_tc = {r["name"]: r for r in g.nodes("kind='tc' AND phase=?", phase)}
    for c in (todo if tiers else rows):
        r = spec_tc.get(c["name"])
        if r and r.get("sec"):
            sids.add(r["sec"])
        for e in g.edges("rel='mentions_tc' AND dst=? AND file LIKE ?", f"tcid:{c['name']}", f"docs/design/phases/{phase}/specs/%"):
            sids.add(e["src"])
    eps = phase_endpoints(g, phase)
    if tiers is not None and not set(tiers) & {"integration", "e2e", "acceptance", "performance", "system", "component"}:
        eps_rel = []
    else:
        eps_rel = eps
    # contract sections for endpoints the todo rows exercise (tiers that call the API)
    for c in (todo if eps_rel else []):
        for e in g.edges("src=? AND rel='exercises_ep'", f"tc:{phase}/{c['name']}"):
            for d in g.edges("rel='declares' AND dst=?", e["dst"]):
                n = g.nodes("kind='section' AND file=? AND line<=? AND end_line>=? ORDER BY line DESC", d["file"], d["line"], d["line"])
                if n:
                    sids.add(n[0]["id"])
    endpoints = []
    for e in eps_rel:
        endpoints.append({"endpoint": e[3:], "handlers": handlers_for(g, e)[:2]})
    ctx = os.path.join("docs", "design", "phases", str(phase), "phase_context.md")
    out = {"agent": role, "phase": phase, "tiers": tiers or "all (developer/auditor: whole phase)", "results_mode": inv["mode"],
           "read_first": [ctx] if os.path.exists(os.path.join(g.root, ctx)) else [],
           "todo (id priority tier spec-row [status])": [
               f"{c['name']} {c['priority']} {c['tier'] or '?'} {c['spec']}" + (" FAILING" if c["verdict"] == "FAIL" else "")
               + (" [defined by a range]" if c.get("from_range") else "") for c in todo],
           "done": done, "spec_sections_to_read": section_rows(g, sids), "endpoints": endpoints}
    out["spec_sections_tokens"] = sum(x.get("tokens") or 0 for x in out["spec_sections_to_read"])
    out["whole_specs_dir_tokens"] = sum(d.get("tokens") or 0 for d in g.nodes("kind IN ('spec','screen_spec') AND phase=?", phase))
    if role in DEV_ROLES or tiers is None:
        out["tables"] = sorted({r[0][6:] for r in g.q("SELECT DISTINCT id FROM nodes WHERE kind='table'")})
        out["specs"] = [{"file": d["file"], "tokens": d.get("tokens")} for d in g.nodes("kind IN ('spec','screen_spec') AND phase=? ORDER BY file", phase)]
    if role in ("ui_test_agent", "ui_developer", "mobile_developer", "mobile_test_agent", "ui_audit_agent"):
        out["screens"] = [{"screen": s["name"], "route": s.get("route"), "spec": s["file"],
                           "binds": [e["dst"][3:] for e in g.edges("src=? AND rel='binds'", s["id"])]}
                          for s in g.nodes("kind='screen' AND phase=? ORDER BY name", phase)]
    out["note"] = ("Read ONLY the listed sections (file:start-end); open more of a spec only when a row needs it. "
                   "TC IDs go in test NAMES. 'status' is from the latest runner sidecar when one exists, else from source.")
    return out


# ── brief: one file per agent with the text it needs, so nobody reads whole documents to find their part ──
# Parts: ctx = phase_context.md; req = this phase's requirements from the BRD; plan, disc, guide = whole files; spans = the
# role's own spec sections (context); specs / contracts / screens = whole spec files of that kind; small = whole specs up to
# SMALL_SPECS_CHARS, else line ranges; deps = the guideline sections about packages and versions; short = plan, context and guidelines, each only up to SHORT_DOC_CHARS; diff = changed symbols.
BRIEF_PARTS = {
    "phase_assumptions_analyzer": "req guide", "decision_researcher": "req", "project_planner": "req guide disc",
    "threat_model_agent": "ctx short specs", "spec_writer": "ctx plan disc req guide contracts", "ux_designer": "ctx disc contracts",
    "spec_verifier": "ctx req plan disc guide specs", "brd_spec_reconciler": "ctx req plan disc guide specs", "plan_goal_verifier": "ctx req plan disc guide specs",
    "design_quality_reviewer": "ctx req plan specs", "adr_agent": "disc guide specs",
    "backend_audit_agent": "ctx short spans", "ui_audit_agent": "ctx spans",
    "code_reviewer_I": "req specs diff", "code_reviewer_II": "guide plan small contracts diff", "security_reviewer": "ctx contracts diff",
    "breaking_change_reviewer": "plan contracts diff", "acceptance_test_agent": "req spans", "e2e_orchestrator": "spans",
    "spec_impl_reconciler": "req short spans", "spec_test_reconciler": "plan small contracts", "dependency_scanner": "deps", "test_runner": "",
    "accessibility_auditor": "spans", "ui_standards_auditor": "spans", "code_quality_verifier": "spans",
    "tenant_isolation_verifier": "spans", "migration_safety_reviewer": "spans", "reliability_agent": "ctx diff",
    "performance_agent": "ctx spans", "system_test_agent": "plan spans",
    "database_agent": "ctx short spans", "migration_agent": "ctx short spans", "backend_developer": "ctx short spans", "api_developer": "ctx short spans",
    "ui_developer": "ctx short spans", "mobile_developer": "ctx short spans", "unit_test_agent": "ctx spans", "integration_test_agent": "ctx spans",
    "ui_test_agent": "ctx spans", "mobile_test_agent": "ctx spans", "mobile_e2e_orchestrator": "spans", "manual_test_agent": "req spans",
    "mobile_platform_auditor": "ctx screens", "wireframe_generator": "ctx", "solution_selector": "ctx specs",
    "ci_cd_agent": "guide", "deployment_agent": "guide", "observability_agent": "req guide diff", "documentation_agent": "ctx contracts diff",
    "demo_documenter": "req plan", "c4_diagram_agent": "req guide plan", "sequence_diagram_agent": "req guide plan specs",
    "deployment_diagram_agent": "req guide", "eagle_diagram_agent": "req guide plan",
    "main_session": "maps",                              # not an agent: the session that runs /plan or /develop
}
_whole = "reads whole source documents by design: it writes or compares all of them"
_none = "doesn't work from the phase documents"
NO_BRIEF = {
    **dict.fromkeys(("brd_agent", "brd_analyzer", "brd_interviewer", "brd_writer", "impl_guidelines_agent", "product_manager",
                     "requirements_brd_reconciler", "agent_factory", "pipeline_completeness_agent"), _whole),
    **dict.fromkeys(("codebase_mapper", "code_optimizer", "ui_code_optimizer"), "works from the code: consumers, impact, flow, repomap"),
    **dict.fromkeys(("debate_moderator", "debate_researcher", "debate_advocate", "debate_arbitrator"), "gets its question in a request file"),
    "claim_verifier": "checks one claim; its prompt quotes the claim and names the source line and files",
    **dict.fromkeys(("demo_executor", "demo_validator", "architecture_orchestrator"), _none),
    **dict.fromkeys(("phase_builder", "phase_reviewer"), "/direct writes one short page and no specs"),
    **dict.fromkeys(("capability_flow_mapper", "product_api_researcher", "product_doc_researcher", "product_video_researcher",
                     "workflow_synthesizer"), "researches an outside product"),
}
BRIEF_MAX_CHARS = int(os.environ.get("SDLC_BRIEF_MAX_TOKENS", "70000")) * 4
# Checkers that compare all specs with each other get them in full up to a higher limit. Measured on a phase with 76k tokens of
# specs and 14 planted contradictions, 2 runs each: one reader found 13 and 13, split readers 13 and 14, at twice the time and cost.
WHOLE_READERS = ("spec_verifier", "brd_spec_reconciler", "plan_goal_verifier", "design_quality_reviewer")
WHOLE_MAX_CHARS = max(BRIEF_MAX_CHARS, 130000 * 4)
SMALL_SPECS_CHARS = 25000 * 4
REVIEW_BRIEF_CHARS = int(os.environ.get("SDLC_REVIEW_BRIEF_CHARS", "200000"))
SHORT_DOC_CHARS = 6000 * 4
BRIEF_PART_CHARS = 25000                                 # a shell command's output is cut to a preview at 30,000 characters


def brief_lines(g, rel, s, e):
    """Lines s-e of a document with their own line numbers, so findings can cite the source."""
    ls = doc_lines(g, rel)
    return "\n".join(f"{n}| {ls[n - 1]}" for n in range(s, min(e, len(ls)) + 1))


def brief_requirements(g, phase, only=None, own_only=False):
    """[(start, end)] of docs/BRD.md for this phase + (ID or title, start, end) of the parts left out, which get a map entry.
    A requirement starts at a heading or at a bold paragraph line ('**FR-006: ...**'). only: the requirement IDs of one
    component; then long sections that name none of them and no NFR are left out too. own_only: nothing but those requirements."""
    ls = doc_lines(g, "docs/BRD.md")
    heads, code = [], False
    for n, l in enumerate(ls, 1):
        code ^= l.lstrip().startswith("```")
        m = None if code else re.match(r"^(#{1,6})\s+(.*)$", l) or re.match(r"^(\*\*)((?:FR|NFR)-[A-Z0-9-]*\d+\b.*)$", l)
        if m:
            heads.append((n, 7 if m.group(1) == "**" else len(m.group(1)), m.group(2)))
    mine = {e["src"][4:] for e in g.edges("rel='assigned_to' AND dst=?", f"phase:{phase}")}
    drop, left = [], []
    for k, (n, lv, title) in enumerate(heads):
        end = next((x[0] - 1 for x in heads[k + 1:] if x[1] <= lv), len(ls))
        m = re.match(r"\W*((?:FR|NFR)-[A-Z0-9-]*\d+)\b", title)
        if not m:
            own = "\n".join(ls[n - 1:(heads[k + 1][0] - 1 if k + 1 < len(heads) else len(ls))])
            if own_only or only and len(own) > 4000 and "NFR-" not in own and not any(re.search(rf"\b{re.escape(i)}\b", own) for i in only):
                drop.append((n, n + own.count("\n"))); left.append((title, n, n + own.count("\n")))
            continue
        rid = m.group(1)
        if only:
            if (own_only or rid.startswith("FR")) and rid not in only:
                drop.append((n, end)); left.append((rid, n, end))
            continue
        ph = re.search(r"^[-*\s]*\**Phase\**\s*:?\**\s*:?\s*(\d+)", "\n".join(ls[n:end]), re.M | re.I)
        if rid in mine or not (mine or ph) or (ph and int(ph.group(1)) == phase) or (ph is None and not rid.startswith("FR")):
            continue                                       # an NFR with no phase applies to every phase
        drop.append((n, end)); left.append((rid, n, end))
    if only:                                               # table rows about other requirements only (matrix, mapping, questions)
        rows = [n for n, l in enumerate(ls, 1) if l.lstrip().startswith("|") and (r := req_ids(l)) and not r & only and "NFR-" not in l
                and not any(s <= n <= e for s, e in drop)]
        for n in rows:
            if drop and drop[-1][1] == n - 1 and len(drop[-1]) == 3:
                drop[-1] = (drop[-1][0], n, "rows")
            else:
                drop.append((n, n, "rows"))
        left += [("rows", s, e) for s, e, *x in drop if x]
        drop = [d[:2] for d in drop]
    keep, at = [], 1
    for s, e in sorted(drop):
        if s > at:
            keep.append((at, s - 1))
        at = max(at, e + 1)
    if at <= len(ls):
        keep.append((at, len(ls)))
    return keep, left


def req_ids(text):
    """The FR IDs a text names, with ranges such as FR-030 to FR-035 or FR-030..035 written out."""
    out = set()
    for m in re.finditer(r"\b(FR-(?:[A-Z]+-)?)(\d+)(?:\s*(?:to|through|\.\.|…|–|—|-)\s*(?:\1)?(\d+)\b)?", text):
        lo, hi = int(m.group(2)), int(m.group(3) or m.group(2))
        out |= {f"{m.group(1)}{x:0{len(m.group(2))}d}" for x in range(lo, (hi if lo <= hi < lo + 200 else lo) + 1)}
    return out


# These compare a component with its rules, not with its tests: spec_test_reconciler and the test agents keep every row
# It runs tests that are already written: the sections with its test rows are quoted, the rest of the specs is a map
ROWS_ONLY = ("e2e_orchestrator",)
# On a re-review they judge the changes since the first one, whose report they read: the phase's rules are a map, and the change
# list starts at that review
RECHECK_ROLES = ("security_reviewer",)
NO_TEST_ROWS = ("code_reviewer_I", "code_reviewer_II", "spec_impl_reconciler")


def without_test_rows(g, rel):
    """[(start, end)] of a long spec without its test-case table rows + the runs left out, or (None, []) when it is short."""
    ls = doc_lines(g, rel)
    if sum(len(l) + 1 for l in ls) <= SMALL_SPECS_CHARS:
        return None, []
    runs = []
    for n, l in enumerate(ls, 1):
        if re.match(r"\s*\|[\s*`]*TC-[A-Z0-9]+-\d", l):
            if runs and runs[-1][1] == n - 1:
                runs[-1][1] = n
            else:
                runs.append([n, n])
    keep, at = [], 1
    for s, e in runs:
        if s > at:
            keep.append((at, s - 1))
        at = e + 1
    return (keep + ([(at, len(ls))] if at <= len(ls) else []), runs) if runs else (None, [])


def brief_decisions(g, focus, ids):
    """[(start, end)] of a long decision ledger for one component + the headings left out. In full: decisions its spec cites, that name
    the component or one of its requirements, or that cite or amend such a decision. The rest keep their heading, which states the ruling."""
    rel = "docs/DECISIONS.md"
    ls = doc_lines(g, rel)
    heads = [(n, m.group(1)) for n, l in enumerate(ls, 1) if (m := re.match(r"^#{2,4}\s+(D-\d+)\b", l))]
    if not heads:
        return None, []
    text = {d: (n, heads[k + 1][0] - 1 if k + 1 < len(heads) else len(ls)) for k, (n, d) in enumerate(heads)}
    body = {d: "\n".join(ls[s - 1:e]) for d, (s, e) in text.items()}
    old = {d for d in body if re.search(r"(?m)^\s*-\s*status:\s*(?:reversed|superseded)\b", body[d])}
    if not focus or sum(len(l) + 1 for l in ls) - sum(len(body[d]) for d in old) <= SHORT_DOC_CHARS:
        if not old:
            return None, []
        keep = [(1, heads[0][0] - 1)] + [text[d] for d in body if d not in old]            # what no longer holds is a heading only
        return [x for x in keep if x[0] <= x[1]], [(*text[d], f"{d} reversed") for d in body if d in old]
    spec = "\n".join("\n".join(doc_lines(g, f)) for f in focus)
    names = [n for f in focus for n in {os.path.basename(f)[:-3], os.path.basename(f)[:-3].split("-")[0]} if len(n) > 2]
    names = re.compile(r"(?i)(?<![a-z0-9])(?:" + "|".join(re.escape(n).replace(r"\-", r"[-_ ]") for n in names) + r")(?![a-z0-9])")
    mine = {d for d in body if re.search(rf"\b{d}\b", spec) or names.search(body[d]) or req_ids(body[d]) & ids}
    mine |= {d for d in body if set(re.findall(r"\bD-\d+\b", ls[text[d][0] - 1])) & mine}        # "D-0xx amended": the later ruling
    keep = [(1, heads[0][0] - 1)] + [text[d] for d in body if d in mine - old]
    return [x for x in keep if x[0] <= x[1]], [(*text[d], f"{d} reversed" if d in old else d) for d in body if d not in mine - old]


def dependency_sections(g, rel):
    """[(start, end)] of the guideline sections about packages, versions, licences or security, or None (quote it all) when no
    heading names versions or dependencies. The rest is in the document's map."""
    ls, heads, code = doc_lines(g, rel), [], False
    for n, l in enumerate(ls, 1):
        code ^= l.lstrip().startswith("```")
        if not code and re.match(r"^#{1,6}\s", l):
            heads.append(n)
    if not any(re.search(r"(?i)version|dependenc", ls[n - 1]) for n in heads):
        return None
    keep = [(1, heads[0] - 1)] if heads[0] > 1 else []
    for k, n in enumerate(heads):
        end = heads[k + 1] - 1 if k + 1 < len(heads) else len(ls)
        if (re.search(r"(?i)stack|version|dependenc|package|licen[cs]|supply|securit|constraint", ls[n - 1])
                or re.search(r"(?i)\bdependenc|\bpackages?\b|licen[cs]e|lock-?file|registry|install script", "\n".join(ls[n:end]))):
            keep.append((n, end))
    return keep


def recheck_base(g, phase, words):
    """The commit a re-review starts from: the range its prompt names, else the commit of the first reviews."""
    m = re.search(r"\b([0-9a-f]{7,40})\.\.", words)
    try:
        sha = m.group(1) if m else open(os.path.join(g.root, f"agent_state/phases/{phase}/wave4_sha")).read().strip()
    except OSError:
        return None
    ok = subprocess.run(["git", "-C", g.root, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0
    return sha if ok else None


def doc_map(g, rel):
    """Every section of a document as 'start-end title (tokens)', so any part can be opened by line range."""
    ls, out, code = doc_lines(g, rel), [], False
    heads = []
    for n, l in enumerate(ls, 1):
        code ^= l.lstrip().startswith("```")
        m = None if code else re.match(r"^(#{1,6})\s+(.*)$", l)
        if m:
            heads.append((n, len(m.group(1)), m.group(2)))
    for k, (n, lv, title) in enumerate(heads):
        end = heads[k + 1][0] - 1 if k + 1 < len(heads) else len(ls)
        out.append(f"{n}-{end} {'  ' * (lv - 1)}{title[:110]} (~{sum(len(x) + 1 for x in ls[n - 1:end]) // 4})")
    return "\n".join(out) or f"1-{len(ls)} (no headings)"


def brief_focus(g, phase, words):
    """What one agent works on: the phase's spec files and the requirement IDs named in its prompt or task."""
    have = [d["file"] for d in g.nodes("kind IN ('spec','screen_spec') AND phase=? ORDER BY file", phase) if d["file"].endswith(".md")]
    shared = re.compile(r"/(data-contracts|api-contracts|README|INDEX|index|archetype-mapping)\.md$")
    own = [f for f in have if not shared.search(f)]
    named = lambda fs: [f for f in fs if re.search(rf"(?<![\w-]){re.escape(os.path.basename(f))}(?!\w)", words)]
    specs = named(own)
    if not specs:                                          # "Component: provisioning" is provisioning.md or provisioning-api.md
        slug = lambda s: re.sub(r"[\W_]+", "-", s.lower()).strip("-")
        earlier = [d["file"] for d in g.nodes("kind IN ('spec','screen_spec') ORDER BY phase DESC, file") if d["file"].endswith(".md") and not shared.search(d["file"])]
        for c in re.findall(r"(?i)\bcomponent\s*[:=]\s*[`\"']?([\w-]+(?: [\w-]+)?)", words):
            for name in (slug(c), slug(c.split()[0])):
                hit = next((x for x in ([f for f in fs if re.match(re.escape(name) + r"(-|\.|$)", slug(os.path.basename(f)[:-3]))] for fs in (own, earlier)) if x), [])
                if hit:
                    specs += [f for f in hit if f not in specs]; break
    whole_phase = re.search(r"/specs/\*|\ball (?:the |phase \d+ )*specs\b", words)
    if own and len(set(specs) & set(own)) == len(own) or whole_phase:      # names every spec, or specs/*: it works on the whole phase
        specs = []
    ids = set()
    for m in re.finditer(r"\b(FR-[A-Z0-9-]*?)(\d+)(?:\s*(?:to|through|\.\.|–|-)\s*(?:\1)?(\d+))?\b", words):
        lo, hi = int(m.group(2)), int(m.group(3) or m.group(2))
        if hi - lo < 200:
            ids |= {f"{m.group(1)}{x:0{len(m.group(2))}d}" for x in range(lo, max(lo, hi) + 1)}
    mine = {e["src"][4:] for e in g.edges("rel='assigned_to' AND dst=?", f"phase:{phase}")}
    if mine and not specs:                                 # "FR-009..FR-024 are later phases" doesn't make them this agent's subject
        ids &= mine
        ids = set() if ids == mine or whole_phase else ids
    for f in specs:
        own = {e["dst"][4:] for e in g.edges("file=? AND rel='covers'", f) if e["dst"].startswith("req:")}
        ids |= own or {e["dst"][4:] for e in g.edges("file=? AND rel='mentions_req'", f) if e["dst"].startswith("req:")}
    return specs, ids


def write_brief(g, a, phase, role):
    P = f"docs/design/phases/{phase}"
    focus, ids = brief_focus(g, phase, getattr(a, "focus", None) or "")
    a = argparse.Namespace(**{**vars(a), "focus_specs": focus})
    parts = BRIEF_PARTS[role].split()
    have = lambda rel: os.path.exists(os.path.join(g.root, rel))
    words = getattr(a, "focus", None) or ""
    base = None                                            # set only for a re-review: its first report is there and the prompt says so
    if role in RECHECK_ROLES and have(f"agent_state/phases/{phase}/reports/security_review.md") and re.search(r"(?i)\bre-?(?:review|check|verif)|\bwave[- ]5v", words):
        base = recheck_base(g, phase, words)
    if base:
        parts = [x for x in parts if x != "ctx"]
    body, inc = [], []

    def add(rel, spans=None):
        if not have(rel) or rel in [i[0] for i in inc]:
            return
        n = len(doc_lines(g, rel))
        spans = [(s, min(e, n)) for s, e in (spans or [(1, n)]) if s <= n]
        inc.append((rel, spans == [(1, n)]))
        body.append(f"## {rel}" + ("" if spans == [(1, n)] else " (lines " + ", ".join(f"{s}-{e}" for s, e in spans) + ")")
                    + "\n\n" + "\n…\n".join(brief_lines(g, rel, s, e) for s, e in spans))
    add("docs/PROJECT_FACTS.md")
    spans, other_d = brief_decisions(g, focus, ids) if have("docs/DECISIONS.md") else (None, [])
    add("docs/DECISIONS.md", spans)
    left = []
    specs = [d["file"] for d in g.nodes("kind IN ('spec','screen_spec') AND phase=? ORDER BY file", phase) if d["file"].endswith(".md")]
    no_tc = {f: without_test_rows(g, f) for f in focus} if role in NO_TEST_ROWS else {}
    for x in parts:
        if x == "ctx":
            add(f"{P}/phase_context.md")
        elif x == "plan":
            add(f"{P}/PHASE_PLAN.md")
        elif x == "guide":
            add("docs/IMPLEMENTATION_GUIDELINES.md")
        elif x == "deps" and have("docs/IMPLEMENTATION_GUIDELINES.md"):
            add("docs/IMPLEMENTATION_GUIDELINES.md", dependency_sections(g, "docs/IMPLEMENTATION_GUIDELINES.md"))
        elif x == "disc":
            for f in ("DISCUSSION", "assumptions", "open_questions", "risks"):
                add(f"agent_state/phases/{phase}/{f}.md")
        elif x == "req" and have("docs/BRD.md"):
            spans, left = brief_requirements(g, phase, ids)
            add("docs/BRD.md", spans)
        elif x == "specs":
            for f in focus or specs:
                add(f, no_tc.get(f, (None,))[0])
            add(f"{P}/DESIGN_INDEX.md")
            if focus:
                for f in [f"{P}/specs/data-contracts.md", f"{P}/specs/api-contracts.md"]:
                    add(f)
        elif x == "small":                                 # the specs in full when they are its component's or short; else line ranges
            if focus or sum(len(l) + 1 for f in specs for l in doc_lines(g, f)) <= SMALL_SPECS_CHARS:
                for f in focus or specs:
                    add(f, no_tc.get(f, (None,))[0])
        elif x == "short":                                 # they opened these in full from a map: quote them when they are short
            for f in (f"{P}/PHASE_PLAN.md", f"{P}/phase_context.md", "docs/IMPLEMENTATION_GUIDELINES.md"):
                if have(f) and sum(len(l) + 1 for l in doc_lines(g, f)) <= SHORT_DOC_CHARS:
                    add(f)
        elif x == "contracts":
            for f in [f"{P}/specs/data-contracts.md", f"{P}/specs/api-contracts.md"]:
                add(f)
        elif x == "screens":
            for f in specs:
                if "wireframe" in f and (not focus or f in focus):
                    add(f)
        elif x in ("spans", "diff"):
            if x == "spans" and focus and role not in ROWS_ONLY:                     # one component: its whole spec, not only the sections with test rows
                for f in [*focus, f"{P}/specs/data-contracts.md"]:
                    add(f, no_tc.get(f, (None,))[0])
            c = argparse.Namespace(**{**vars(a), "agent": role, "phase": str(phase), "base": base})
            res = cmd_diff_context(g, c) if x == "diff" else cmd_context(g, c)
            for key in [k for k in res if k.startswith("spec_sections_to_read")]:
                rows = res.pop(key)
                for r in rows:
                    w = r["where"] if isinstance(r, dict) else r
                    m = re.match(r"([^\s:]+)(?::\s*([\d\-, ]+))?", w)
                    if m:
                        sp = [tuple(map(int, y.split("-"))) for y in re.findall(r"\d+-\d+", m.group(2) or "")]
                        prev = next((b for b in range(len(inc)) if inc[b][0] == m.group(1)), None)
                        if prev is None:
                            add(m.group(1), sorted(set(sp)) or None)
                        elif not inc[prev][1] and m.group(1) not in focus:             # more sections of a file already in the brief
                            body[prev] += "\n…\n" + "\n…\n".join(brief_lines(g, m.group(1), s, e) for s, e in sp)
            for k in ("read_first", "note", "whole_specs_dir_tokens", "spec_sections_tokens"):
                res.pop(k, None)
            body.append(f"## Your {'changes to review' if x == 'diff' else 'work list'} (from the project index)\n\n" + fit(cap_lists(res, a.limit), 20000, render))
            inc.append((f"({x})", True))
    # A reviewer also reads the component's code. With a large spec quoted as well, its context fills up and is summarised in the
    # middle of the review: measured in 23 of 24 reviews of a 95k-token component. Then the spec becomes line ranges.
    light = [f for f in focus if role in NO_TEST_ROWS and sum(map(len, body)) > REVIEW_BRIEF_CHARS and f in [i[0] for i in inc]]
    if light:
        for k in range(len(body) - 1, -1, -1):
            if any(body[k].startswith(f"## {f}") for f in light) or body[k].startswith("## docs/BRD.md"):
                del body[k]
        inc = [i for i in inc if i[0] not in (*light, "docs/BRD.md")]
        no_tc = {}
        if "req" in parts and have("docs/BRD.md"):
            spans, left = brief_requirements(g, phase, ids, own_only=True)
            add("docs/BRD.md", spans)
    note = [f"# Brief: {role}, phase {phase}", "",
            "Made from the project's documents just before you started. It replaces reading them. The number before each line is its "
            "line in the source file: cite that file and line, not this one. Open a source only for a part that is left out "
            "here and that your work needs."]
    if focus or ids:
        note.append(f"Made for {', '.join(focus + sorted(ids)[:40])}. " + ("The requirements are here in full; the spec and the rest of the phase are listed by line range."
                    if light else "Those are here in full; the rest of the phase is listed by line range."))
    # Over the limit: whole documents outside the agent's own component become a map, the largest first. Never cut text.
    keep = {"docs/PROJECT_FACTS.md", "docs/DECISIONS.md", f"{P}/phase_context.md", f"{P}/PHASE_PLAN.md", *focus, *(["docs/BRD.md"] if ids else [])}
    if base:
        note.append(f"You re-review the changes since {base[:12]}. Your first report and the findings say what to re-check; the phase's rules are listed by "
                    "line range: open those that a change or a finding touches.")
    if light:
        note.append("Your component is large. Read its code file by file, and before you judge a file open the spec sections that govern it, by the line "
                    "ranges in the map below. Every rule section counts; test-case tables only when a rule is unclear.")
    maps = list(light)
    if "maps" in parts:                                    # the main session coordinates: where everything is, not its text
        maps = [f for f in ("docs/BRD.md", "docs/IMPLEMENTATION_GUIDELINES.md", f"{P}/PHASE_PLAN.md", f"{P}/phase_context.md", f"{P}/DESIGN_INDEX.md",
                            f"agent_state/phases/{phase}/DISCUSSION.md", *specs) if have(f)]
    while sum(map(len, body)) > (REVIEW_BRIEF_CHARS * 6 // 10 if light else WHOLE_MAX_CHARS if role in WHOLE_READERS and "SDLC_BRIEF_MAX_TOKENS" not in os.environ else BRIEF_MAX_CHARS):
        big = max((k for k, b in enumerate(body) if (m := re.match(r"## ((?:docs|agent_state)/\S+)", b)) and m.group(1) not in keep), key=lambda k: len(body[k]), default=None)
        if big is None or len(body[big]) < 8000:
            break
        maps.append(re.match(r"## (\S+)", body[big]).group(1)); del body[big]
    whole = sorted(set(specs) - {i[0] for i in inc}) if focus or role in ROWS_ONLY or {"specs", "small"} & set(parts) else []
    # Every brief points to all main documents, so an agent opens the section it needs instead of the document
    got = {i[0] for i in inc} | set(maps) | set(whole)
    if role in ROWS_ONLY or "deps" in parts:               # quoted in part: the map says where the rest is
        got -= {f for f, all_ in inc if not all_ and f != "docs/DECISIONS.md"}
    other = [f for f in ("docs/BRD.md", "docs/IMPLEMENTATION_GUIDELINES.md", f"{P}/PHASE_PLAN.md", f"{P}/phase_context.md", f"{P}/threat-model.md",
                         f"agent_state/phases/{phase}/reports/threat_model.md", f"{P}/specs/data-contracts.md", f"{P}/specs/api-contracts.md",
                         *(sorted(set(specs) & {i[0] for i in inc}) if role in ROWS_ONLY else []),
                         # a component specified in an earlier phase: that phase's contracts
                         *sorted({f"{os.path.dirname(x)}/{c}-contracts.md" for x in focus for c in ("data", "api")} - {f"{P}/specs/{c}-contracts.md" for c in ("data", "api")}))
             if have(f) and f not in got]
    for f in maps + whole + other:
        body.append(f"## Map of {f} ({'quoted above in part' if f in [i[0] for i in inc] else 'not quoted here'}: open the sections you need by line range)\n\n{doc_map(g, f)}")
    for f, (_, runs) in no_tc.items():
        if runs:
            tc = lambda n: re.search(r"TC-[A-Z0-9]+-\d+", doc_lines(g, f)[n - 1]).group(0)
            body.append(f"## Map of the test cases in {f} (everything else of it is quoted above; open rows by line range when a rule is unclear)\n\n"
                        + "\n".join(f"{s}-{e} {tc(s)} to {tc(e)}" for s, e in runs))
    if other_d:
        body.append("## Map of the other decisions in docs/DECISIONS.md (settled too: each heading is the ruling; open one by line range when your work touches it)\n\n"
                    + "\n".join(f"{s}-{e} {doc_lines(g, 'docs/DECISIONS.md')[s - 1].lstrip('# ')}{' [REVERSED: no longer holds]' if d.endswith('reversed') else ''}" for s, e, d in other_d))
    if left and "docs/BRD.md" not in maps:
        body.append("## Map of the other requirements in docs/BRD.md (open one by line range when your work touches it)\n\n"
                    + "\n".join(f"{s}-{e} " + (f"table rows about {', '.join(x[:3])}{f' and {len(x) - 3} more' if len(x) > 3 else ''}" if t == "rows" and (x := sorted(req_ids(' '.join(doc_lines(g, 'docs/BRD.md')[s - 1:e]))))
                                else doc_lines(g, 'docs/BRD.md')[s - 1].lstrip('# ')[:110]) for t, s, e in left))
    rest = sorted(set(specs) - {i[0] for i in inc} - set(whole) - set(maps) - set(other))
    if rest:
        note.append("Specs with no part quoted here: " + ", ".join(rest) + ".")
    chunks, cur = [], "\n".join(note)
    for b in body:
        while len(cur) + len(b) > BRIEF_PART_CHARS:
            room = BRIEF_PART_CHARS - len(cur)
            cut = b.rfind("\n", 0, room) if room > 4000 else -1
            if cut > 0:
                cur, b = cur + "\n\n" + b[:cut], b[cut + 1:]
            chunks.append(cur); cur = "(continued)"
        cur += "\n\n" + b
    chunks.append(cur)
    if len(chunks) > 1:
        where = [f"part {k}: " + ", ".join(re.findall(r"(?m)^## ((?:docs/|agent_state/)\S+|Your [\w ]+|Map of \S+)", c)) for k, c in enumerate(chunks, 1)]
        chunks[0] = chunks[0].replace("\n\n## ", "\nWhat starts where: " + "; ".join(w.rstrip(": ") for w in where) + ".\n\n## ", 1)
    d = os.path.join(g.root, "agent_state", "graph", "briefs", f"phase-{phase}")     # ignored by git, like the index
    os.makedirs(d, exist_ok=True)
    paths = []
    slug = "__" + re.sub(r"\W+", "_", "_".join([os.path.basename(f)[:-3] for f in focus] or sorted(ids)[:2]))[:50] if focus or ids else ""
    slug += f"_{hashlib.sha1(' '.join(focus + sorted(ids)).encode()).hexdigest()[:4]}" if slug else ""
    for k, c in enumerate(chunks, 1):
        rel = f"agent_state/graph/briefs/phase-{phase}/{role}{slug}{'' if k == 1 else f'-{k}'}.md"
        with open(os.path.join(g.root, rel), "w", encoding="utf-8") as f:
            f.write(c + "\n")
        paths.append(rel)
    # 2 characters per token: measured on two projects (IDs, tables and line numbers split into many tokens), not the usual 4
    # said before the agent opens anything: it opens its brief and the files its prompt names in the same first turn
    held = [f for f, whole_ in inc if whole_ and "/" in f and f not in maps]
    part = [f for f, whole_ in inc if not whole_ and "/" in f and f not in maps]
    tell = lambda fs: ", ".join(f.replace(f"{P}/", "").replace(f"agent_state/phases/{phase}/", "") for f in fs)
    return (f"BRIEF {role}: {' '.join(paths)} (~{sum(map(len, chunks)) // 2:,} tokens)" + (f" HOLDS in full: {tell(held)}" if held else "")
            + (f"; the parts you need of: {tell(part)}" if part else "") + (f"; line ranges for: {tell(maps + whole + other)}" if maps + whole + other else ""))


def cmd_brief(g, a):
    roles = [r for r in re.split(r"[,\s]+", a.agents) if r]
    bad = [r for r in roles if not re.fullmatch(r"[A-Za-z0-9_]+", r)]
    if bad:
        return {"_line": f"sdlc-graph: not an agent name: {bad[0]}", "_rc": 2}
    lines = [write_brief(g, a, int(a.phase), r) if r in BRIEF_PARTS else f"no brief for {r}: {NO_BRIEF.get(r, 'not a phase agent')}" for r in roles]
    if any(l.startswith("BRIEF ") for l in lines):
        lines.append("Open every file with the Read tool, one call per file, all in one message. Don't `cat` them: a shell command's output is cut off "
                     "at 30,000 characters, and two parts are longer than that. Then don't open what they hold in full again.")
    return {"_line": "\n".join(lines)}


def cmd_split(g, a):
    """Groups of spec files that one checker can read in full: one line per group. One line = one checker for the phase."""
    phase, cap = int(a.phase), int(a.tokens)
    own = [d["file"] for d in g.nodes("kind IN ('spec','screen_spec') AND phase=? ORDER BY file", phase) if d["file"].endswith(".md")
           and not re.search(r"/(data-contracts|api-contracts|README|INDEX|index|archetype-mapping)\.md$", d["file"])]
    size = lambda f: sum(len(l) + 1 for l in doc_lines(g, f)) // 4
    if sum(map(size, own)) <= cap:
        return {"_line": f"1 group (~{sum(map(size, own)):,} tokens): the whole phase"}
    groups = []
    for f in sorted(own, key=size, reverse=True):
        room = next((x for x in groups if sum(map(size, x)) + size(f) <= cap), None)
        groups.append([f]) if room is None else room.append(f)
    return {"_line": "\n".join(f"group {k} (~{sum(map(size, x)):,} tokens): {' '.join(sorted(x))}" for k, x in enumerate(groups, 1))}


def changed_since(g, base):
    """{file: [(start, end)]} of changed line ranges in the NEW file since base (committed + working tree)."""
    diff = git(g.root, "diff", "--unified=0", "--no-color", base, "--", ".", ":(exclude)agent_state", ":(exclude)docs/design/stitch")
    if diff is None:
        return None, []
    files, cur, deleted, prev = {}, None, [], None
    for l in diff.splitlines():
        if l.startswith("+++ "):
            cur = l[6:] if l.startswith("+++ b/") else None
            if cur:
                files.setdefault(cur, [])
        elif l.startswith("--- a/"):
            prev = l[6:]
        if l.startswith("+++ /dev/null") and prev:
            deleted.append(prev)
        m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", l)
        if m and cur:
            s, n = int(m.group(1)), int(m.group(2)) if m.group(2) is not None else 1
            files[cur].append((s, s + max(n, 1) - 1))
    for l in (git(g.root, "ls-files", "--others", "--exclude-standard") or "").splitlines():
        if not l.startswith("agent_state/"):
            files.setdefault(l, []).append((1, 10 ** 9))
    return files, deleted


def changed_symbols(g, files):
    out = []
    for f, ranges in sorted(files.items()):
        for s in g.nodes("kind='symbol' AND file=? ORDER BY line", f):
            if any(a <= (s["end_line"] or s["line"]) and b >= s["line"] for a, b in ranges):
                out.append(s)
    return out


def default_base(g, phase):
    if phase is not None:
        for fn in ("base_sha",):
            p = os.path.join(g.root, "agent_state", "phases", str(phase), fn)
            if os.path.exists(p) and open(p).read().strip():
                return open(p).read().strip()
    return "HEAD~1"


# ── call resolution: which definition a recorded call site reaches ──
RESOLVED_LANGS = {"go", "py", "ts", "js"}
EXT = ("ext",)                                          # standard library, third party or a builtin type
GO_BUILTIN = set("string bool byte rune int int8 int16 int32 int64 uint uint8 uint16 uint32 uint64 uintptr float32 float64 "
                 "complex64 complex128 error any".split())
PY_BUILTIN = set("str int float bool bytes list dict set tuple object type None Any frozenset bytearray complex Exception "
                 "List Dict Set Tuple Callable Iterable Iterator Mapping Sequence Path datetime date Decimal".split())


class Resolver:
    """Follows access paths through imports, fields, return types and method sets. Values: ("pkg", key), ("type", key, name),
    ("expr", file, type text), ("func", node), ("iface", key, type, method), EXT, or None when the index cannot tell."""

    def __init__(self, g):
        self.g = g
        self.files = {r[0] for r in g.q("SELECT path FROM files WHERE kind IN ('code','test')")}
        self.fmeta, self.memo, self.ext_dirs = {}, {}, {}
        self.dirs = {}
        for f in self.files:
            self.dirs.setdefault(os.path.dirname(f), []).append(f)

    def meta(self, f):
        if f not in self.fmeta:
            n = self.g.nodes("id=? AND kind='file'", f"file:{f}")
            self.fmeta[f] = n[0] if n else {}
        return self.fmeta[f]

    def lang(self, f):
        return CODE_EXT.get(os.path.splitext(f)[1])

    def once(self, key, fn):
        if key not in self.memo:
            self.memo[key] = None                       # a cycle resolves to "cannot tell"
            self.memo[key] = fn()
        return self.memo[key]

    # ── where names live ──
    def go_modules(self):
        def find():
            out, seen = [], set()
            for f in self.files:
                d = os.path.dirname(f)
                while f.endswith(".go") and d not in seen:
                    seen.add(d)
                    m = re.search(r"(?m)^module\s+(\S+)", read_text(os.path.join(self.g.root, d, "go.mod")))
                    if m:
                        out.append((m.group(1), d))
                    if not d:
                        break
                    d = os.path.dirname(d)
            return sorted(out, key=lambda x: -len(x[0]))
        return self.once("gomod", find)

    def go_dir(self, spec):
        for mod, d in self.go_modules():
            if spec == mod or spec.startswith(mod + "/"):
                p = "/".join(x for x in (d, spec[len(mod) + 1:]) if x)
                return p if p in self.dirs else None
        return None

    def up(self, f):
        d = os.path.dirname(f)
        while True:
            yield d
            if not d:
                return
            d = os.path.dirname(d)

    def py_file(self, src, dotted):
        """The repo file of a module as `src` would import it: from any parent directory (source root), else a unique suffix."""
        def find():
            if not dotted.strip("/"):
                return None
            p = dotted.strip("/").replace(".", "/")
            for d in ([""] if dotted.startswith("/") else list(self.up(src)) + ["src"]):
                for c in (f"{p}.py", f"{p}/__init__.py"):
                    c = f"{d}/{c}" if d else c
                    if c in self.files:
                        return c
            if "/" in p and not dotted.startswith("/"):
                hit = [f for f in self.by_stem().get(p.rsplit("/", 1)[1], ()) if f.endswith((f"/{p}.py", f"/{p}/__init__.py"))]
                return hit[0] if len(hit) == 1 else None
            return None
        return self.once(("pyf", os.path.dirname(src), dotted), find)

    def by_stem(self):
        def find():
            out = {}
            for f in self.files:
                if f.endswith(".py"):
                    s = f[:-3].split("/")
                    out.setdefault(s[-2] if s[-1] == "__init__" and len(s) > 1 else s[-1], []).append(f)
            return out
        return self.once("stems", find)

    def ts_file(self, src, spec):
        def find():
            if spec.startswith("."):
                bases = [os.path.normpath(os.path.join(os.path.dirname(src), spec)).replace(os.sep, "/")]
            else:
                m = re.match(r"^(?:[@~]/|[#~](?=\w))(.+)$", spec)
                rest = m.group(1) if m else spec
                bases = [f"{d}/{x}".strip("/") for d in self.up(src) for x in (f"src/{rest}", rest, f"app/{rest}")] if m or "/" in spec else []
                for name, d in self.ts_packages():
                    if spec == name or spec.startswith(name + "/"):
                        r = spec[len(name) + 1:]
                        bases = [f"{d}/{x}".strip("/") for x in ((r, f"src/{r}") if r else ("src/index", "index"))]
            for b in bases:
                b2 = re.sub(r"\.(?:m|c)?jsx?$", "", b)
                for c in [b] + [x + e for x in (b, b2) for e in (".ts", ".tsx", ".js", ".jsx", ".mjs", "/index.ts", "/index.tsx", "/index.js", "/index.jsx")]:
                    if c in self.files:
                        return c
            return None
        return self.once(("tsf", os.path.dirname(src), spec), find)

    def ts_packages(self):
        def find():
            out, seen = [], set()
            for f in self.files:
                if self.lang(f) not in ("ts", "js"):
                    continue
                for d in self.up(f):
                    if d in seen:
                        break
                    seen.add(d)
                    m = re.search(r'(?m)^\s*"name"\s*:\s*"([^"]+)"', read_text(os.path.join(self.g.root, d, "package.json")))
                    if m:
                        out.append((m.group(1), d))
            return sorted(out, key=lambda x: -len(x[0]))
        return self.once("tspkg", find)

    def key(self, f):
        """The scope a file's top-level names share: its directory in Go, the file itself elsewhere."""
        return os.path.dirname(f) if f.endswith(".go") else f

    def syms(self, key, name):
        def find():
            rows = self.g.nodes("kind='symbol' AND name=?", name)
            return [r for r in rows if self.key(r["file"]) == key]
        return self.once(("sym", key, name), find)

    def as_value(self, n):
        return ("type", self.key(n["file"]), n["name"]) if n.get("symkind") in ("class", "struct", "interface", "type") else ("func", n)

    def member(self, key, name, depth=0):
        """A top-level name of a package or module."""
        def find():
            s = [x for x in self.syms(key, name) if "." not in x["name"]]
            if s:
                return self.as_value(s[0])
            files = self.dirs.get(key, []) if key not in self.files else [key]
            for f in files:
                v = self.meta(f).get("gvars", {}).get(name)
                if v:
                    return self.walk(f, v) if v != "?" else None
            if key in self.files:
                f = key
                if f.endswith("__init__.py"):
                    sub_ = self.py_file(f, "/" + (os.path.dirname(f) + "/" + name).replace("/", "."))
                    if sub_:
                        return ("pkg", sub_)
                if depth < 5:
                    if name in self.meta(f).get("aliases", {}):
                        return self.alias(f, name, depth + 1)
                    for st in self.meta(f).get("stars", []):
                        m = self.module(f, st)
                        v = self.member(m, name, depth + 1) if m else None
                        if v:
                            return v
            return None
        return self.once(("mem", key, name), find)

    def module(self, f, spec):
        return self.go_dir(spec) if f.endswith(".go") else self.py_file(f, spec) if f.endswith(".py") else self.ts_file(f, spec)

    def alias(self, f, name, depth=0):
        al = self.meta(f).get("aliases", {})
        if name not in al:
            return None
        spec = al[name]
        if f.endswith(".go"):
            d = self.go_dir(spec)
            return ("pkg", d) if d is not None else EXT
        mod, _c, item = spec.rpartition(":") if ":" in spec else (spec, "", "")
        m = self.module(f, mod)
        if f.endswith(".py"):
            if item:
                sub_ = self.py_file(f, f"{mod}.{item}" if mod.strip("/") else f"/{item}")
                if m:
                    return self.member(m, item, depth) or (("pkg", sub_) if sub_ else None)
                return ("pkg", sub_) if sub_ else ("ns", spec.replace(":", ".")) if self.py_dir(f, spec.replace(":", ".")) else EXT
            return ("pkg", m) if m else ("ns", spec) if self.py_dir(f, spec) else EXT
        if not m:
            return EXT if not spec.startswith(".") else None
        if item == "*":
            return ("pkg", m)
        if item == "default":
            return self.member(m, self.meta(m).get("default") or name, depth)
        return self.member(m, item, depth)

    def py_dir(self, f, dotted):
        """Whether a dotted prefix is a package directory without an __init__ of its own (namespace package)."""
        p = dotted.strip("/").replace(".", "/")
        return self.once(("pyd", os.path.dirname(f), p), lambda: any(
            x == q or x.startswith(q + "/") for d in self.up(f) for q in [f"{d}/{p}" if d else p] for x in self.dirs))

    def name(self, f, ident):
        """A bare identifier as `f` sees it."""
        v = self.alias(f, ident)
        if v:
            return v
        if ident in self.meta(f).get("aliases", {}):
            return None
        v = self.member(self.key(f), ident)
        if v:
            return v
        if f.endswith(".go"):
            for spec in self.meta(f).get("aliases", {}).values():         # package name differs from its directory
                d = self.go_dir(spec)
                if d is not None and any(self.meta(x).get("pkg") == ident for x in self.dirs[d][:1]):
                    return ("pkg", d)
            return EXT if ident in GO_BUILTIN else None
        return EXT if ident in PY_BUILTIN and f.endswith(".py") else None

    # ── types ──
    def named(self, f, txt):
        """The named type behind a type's text: pointers, optionals and generics stripped."""
        def find():
            t = txt.strip().strip("\"'").strip()
            if f.endswith(".py"):
                t = re.sub(r"\s*\|\s*None\b|\bNone\s*\|\s*", "", t)
                m = re.match(r"^(?:typing\.)?(?:Optional|Annotated|Type|type|ClassVar|Final|AsyncIterator|Iterator|Generator|AsyncGenerator|Awaitable)\[(.*)\]$", t, re.S)
                if m:
                    return self.named(f, split_top(m.group(1))[0])
            elif not f.endswith(".go"):
                t = re.sub(r"\s*\|\s*(?:null|undefined)\b", "", t)
                m = re.match(r"^(?:Promise|Partial|Readonly|Required|Awaited)<(.*)>$", t, re.S)
                if m:
                    return self.named(f, m.group(1))
            t = re.sub(r"[\[<].*$", "", t.lstrip("*& "), flags=re.S) if not t.lstrip("*& ").startswith(("[", "map[")) else ""
            if not re.fullmatch(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*", t):
                return EXT if txt.lstrip("*").startswith(("[", "map[", "chan ", "func(", "<-")) else None
            p = t.split(".")
            v = self.name(f, p[0])
            for x in p[1:]:
                v = self.member(v[1], x) if v and v[0] == "pkg" else v if v == EXT else None
            if v is None and f.endswith(".go") and len(p) == 1 and self.has_methods(self.key(f), t):
                return ("type", self.key(f), t)
            return v if v and v[0] in ("type", "ext") else None
        return self.once(("named", f, txt), find)

    def members(self):
        """({(scope, type): {member}}, {member: {(scope, type)}}) for every `Type.member` symbol."""
        def find():
            of, by = {}, {}
            for f, n in self.g.q("SELECT file, name FROM nodes WHERE kind='symbol' AND name LIKE '%.%'"):
                t, _d, m = n.rpartition(".")
                k = (self.key(f), t)
                of.setdefault(k, set()).add(m)
                by.setdefault(m, set()).add(k)
            return of, by
        return self.once("members", find)

    def has_methods(self, key, t):
        return (key, t) in self.members()[0]

    def tnode(self, key, name):
        s = [x for x in self.syms(key, name) if x.get("symkind") in ("class", "struct", "interface", "type")]
        return s[0] if s else None

    def method(self, key, name, m, seen=()):
        """("func", node) | ("iface", key, type, method) | EXT (an outside base may define it) | None."""
        s = self.syms(key, f"{name}.{m}")
        if s:
            return ("func", s[0])
        n = self.tnode(key, name)
        if not n or (key, name) in seen:
            return None
        if m in n.get("methods", {}):
            return ("iface", key, name, m)
        outside = None
        for b in n.get("embeds", []):
            v = self.named(n["file"], b)
            if v and v[0] == "type":
                r = self.method(v[1], v[2], m, tuple(seen) + ((key, name),))
                if r and r != EXT:
                    return r
                outside = outside or r
            else:
                outside = EXT
        return outside

    def field(self, key, name, fl, seen=()):
        n = self.tnode(key, name)
        if not n or (key, name) in seen:
            return None
        if fl in n.get("fields", {}):
            return self.walk(n["file"], n["fields"][fl])
        for b in n.get("embeds", []):
            v = self.named(n["file"], b)
            if v and v[0] == "type":
                if v[2] == fl:
                    return v
                r = self.field(v[1], v[2], fl, tuple(seen) + ((key, name),))
                if r:
                    return r
            elif b.split(".")[-1] == fl:
                return EXT
        return None

    def walk(self, f, path):
        return self.once(("walk", self.key(f) if path.startswith("(") and not f.endswith(".go") else f, path), lambda: self._walk(f, path))

    def _walk(self, f, path):
        if path.startswith("?"):
            return None
        if path.startswith("("):
            e = close_at(path, 0)
            v, i = ("expr", f, path[1:e - 1]), e
        else:
            m = IDENT_RE.match(path)
            v, i = (self.name(f, m.group(0)), m.end()) if m else (None, 0)
        while i < len(path) and v:
            if v == EXT:
                return EXT
            if path.startswith("()", i):
                i += 2
                if v[0] == "func":
                    v = self.walk(v[1]["file"], v[1]["ret"]) if v[1].get("ret") else None
                elif v[0] == "iface":
                    n = self.tnode(v[1], v[2])
                    r = (n.get("methods", {}).get(v[3]) or [0, None, None])[2]
                    v = ("expr", n["file"], r) if r else None
                elif v[0] == "expr":
                    v = None
            elif path.startswith("[]", i):
                i += 2
                v = self.elem(v)
            elif path[i] == ".":
                m = IDENT_RE.match(path, i + 1)
                if not m:
                    return None
                i = m.end()
                v = self.dot(v, m.group(0), path.startswith("()", i))
            else:
                return None
        return v

    def elem(self, v):
        if v[0] == "type":
            n = self.tnode(v[1], v[2])
            return self.elem(("expr", n["file"], n["under"])) if n and n.get("under", "").startswith(("[", "map[")) else None
        if v[0] != "expr":
            return None
        t = v[2].strip().strip("\"'").lstrip("*")
        m = re.match(r"^(?:\[\w*\]|map\[[^\]]*\]|\.\.\.|<-chan |chan )(.+)$", t, re.S) if v[1].endswith(".go") else \
            re.match(r"^(?:typing\.)?(?:[Ll]ist|[Ss]et|[Ii]terable|Sequence|[Tt]uple|Iterator|Array)[\[<](.+)[\]>]$|^(.+)\[\]$", t, re.S)
        if m:
            return ("expr", v[1], (split_top(m.group(1))[0] if m.group(1) else m.group(2)))
        m = re.match(r"^(?:typing\.)?(?:[Dd]ict|Mapping|Record|Map)[\[<](.+)[\]>]$", t, re.S)
        return ("expr", v[1], split_top(m.group(1))[-1]) if m else None

    def dot(self, v, name, called=False):
        if v[0] == "pkg":
            return self.member(v[1], name)
        if v[0] == "ns":
            f = self.py_file("", f"{v[1]}.{name}") or self.py_file(next(iter(self.files), ""), f"{v[1]}.{name}")
            return ("pkg", f) if f else ("ns", f"{v[1]}.{name}")
        if v[0] == "expr":
            v = self.named(v[1], v[2])
            if not v or v == EXT:
                return v
        if v[0] != "type":
            return None
        return (self.method(v[1], v[2], name) if called else None) or self.field(v[1], v[2], name) or self.method(v[1], v[2], name)

    # ── interfaces ──
    def method_set(self, key, name, depth=0):
        """{method: signature or None} of a type, with what it embeds."""
        def find():
            out = {}
            n = self.tnode(key, name)
            if n and depth < 6:
                for b in n.get("embeds", []):
                    v = self.named(n["file"], b)
                    if v and v[0] == "type":
                        out.update(self.method_set(v[1], v[2], depth + 1) or {})
                out.update({m: x[1] for m, x in n.get("methods", {}).items()})
            for m in self.members()[0].get((key, name), ()):
                r = self.syms(key, f"{name}.{m}")
                out[m] = r[0].get("sig") if r else None
            return out
        return self.once(("mset", key, name), find)

    def is_iface(self, key, name):
        n = self.tnode(key, name)
        return bool(n and (n.get("symkind") == "interface" or n.get("methods") or any(b.split(".")[-1] == "Protocol" for b in n.get("embeds", []))))

    def bases(self, key, name, depth=0):
        n = self.tnode(key, name)
        out = set()
        for b in (n or {}).get("embeds", []):
            v = self.named(n["file"], b)
            if v and v[0] == "type" and depth < 8:
                out |= {(v[1], v[2])} | self.bases(v[1], v[2], depth + 1)
        return out

    def satisfies(self, key, name, ikey, iname):
        def find():
            if (ikey, iname) in self.bases(key, name):
                return True
            n = self.tnode(ikey, iname)
            if not n or n.get("lang") in ("ts", "js") or not self.is_iface(ikey, iname):
                return False
            want, have = self.method_set(ikey, iname), self.method_set(key, name)
            return bool(want) and all(m in have and (not s or not have[m] or s == have[m]) for m, s in want.items())
        return self.once(("sat", key, name, ikey, iname), find)

    def implementers(self, key, name):
        want = self.method_set(key, name)
        if not want:
            return []
        out = set()
        for m in sorted(want)[:1]:
            for t in self.members()[1].get(m, ()):
                if t != (key, name) and self.satisfies(*t, key, name):
                    out.add(t)
        return sorted(out)

    # ── the verdict ──
    def reaches(self, e, sym):
        """"" = resolved, "I" text = through interface/base I, "?" = the name matches but the receiver is unknown, None = no."""
        f, q = e["file"], e.get("q") or ""
        lang, slang = self.lang(f), self.lang(sym["file"])
        if (lang == "js") != (slang == "js"):
            lang, slang = lang.replace("js", "ts") if lang else lang, slang.replace("js", "ts") if slang else slang
        if lang != slang:
            return None
        if lang not in RESOLVED_LANGS:
            return "?"
        parts, simple = sym["name"].split("."), sym.get("simple") or sym["name"].split(".")[-1]
        skey = self.key(sym["file"])
        cls = ".".join(parts[:-1])
        is_method = len(parts) > 1 and (sym.get("symkind") == "imethod" or bool(self.syms(skey, cls)) and self.tnode(skey, cls) is not None
                                        or slang == "go")
        if q == "" or q.startswith("="):
            if len(parts) > 1:
                return "" if not is_method and f == sym["file"] else None        # a nested function: its own file only
            v = self.name(f, q[1:] or simple)
            if v is None:
                stars = self.meta(f).get("stars", [])
                return "?" if stars and any(self.module(f, s) is None for s in stars) and lang == "py" else None
            return "" if self.same(v, sym) else None
        root = self.walk(f, q)
        if not is_method:
            if root and root[0] in ("pkg", "ns"):
                return "" if self.same(self.dot(root, simple), sym) else None
            return "" if len(parts) > 1 and root and root[0] == "type" and self.same(self.member(skey, parts[0]), sym) else None
        if root is None:
            return "?"
        if root[0] == "expr":
            root = self.named(root[1], root[2])
            if root is None:
                return "?"
        if root == EXT or root[0] != "type":
            return None
        hit = self.method(root[1], root[2], simple)
        if sym.get("symkind") == "imethod":
            same_i = hit and hit[0] == "iface" and (hit[1], hit[2]) == (skey, cls)
            return "" if same_i else None
        if hit and hit[0] == "func":
            if hit[1]["id"] == sym["id"]:
                return ""
            return root[2] if (root[1], root[2]) in self.bases(skey, cls) and slang != "go" else None
        if hit and hit[0] == "iface":
            if not self.satisfies(skey, cls, hit[1], hit[2]):
                return None
            others = len([1 for t in self.implementers(hit[1], hit[2]) if not (self.tnode(*t) or {}).get("test")]) - 1
            return f"interface {hit[2]}" + (f", which {others} other type(s) also implement" if others > 0 else "")
        if hit is None and self.field(root[1], root[2], simple) is not None:
            return None                                                             # a function-typed field
        return "?" if hit == EXT or slang != "go" and hit is None else None

    def same(self, v, sym):
        if not v:
            return False
        if v[0] == "func":
            return v[1]["id"] == sym["id"]
        return v[0] == "type" and v[1] == self.key(sym["file"]) and v[2] == sym["name"]

    def callees(self, sym):
        """Resolved in-repo calls a symbol makes: [(line, node, via)]; an interface call lists its implementations."""
        out = []
        for e in self.g.edges("src=? AND rel='calls' ORDER BY line", sym["id"]):
            f, q, simple = e["file"], e.get("q") or "", e["dst"][5:]
            if self.lang(f) not in RESOLVED_LANGS:
                continue
            v = self.name(f, q[1:] or simple) if q == "" or q.startswith("=") else None
            if v is None and q and not q.startswith("="):
                r = self.walk(f, q)
                v = self.dot(r, simple, True) if r and r != EXT else None
            if not v:
                continue
            if v[0] == "func":
                out.append((e["line"], v[1], ""))
            elif v[0] == "iface":
                for (k, t) in self.implementers(v[1], v[2]):
                    m = self.method(k, t, v[3])
                    if m and m[0] == "func":
                        out.append((e["line"], m[1], v[2]))
        return out


def resolver(g):
    if "resolver" not in g.cache:
        g.cache["resolver"] = Resolver(g)
    return g.cache["resolver"]


def call_sites(g, sym, refs=True):
    """[{caller node, lines, via, how}] for one symbol; how: "" resolved · "?" the name matches, receiver type unknown."""
    c = g.cache.setdefault("sites", {})
    if (sym["id"], refs) in c:
        return c[(sym["id"], refs)]
    simple = sym.get("simple") or sym["name"].split(".")[-1]
    raw = g.cache.setdefault("callsraw", {})
    if simple not in raw:
        raw[simple] = g.edges("rel IN ('calls','refs') AND dst=? ORDER BY file, line", f"name:{simple}")
    R, by = resolver(g), {}
    for e in raw[simple]:
        if e["src"] == sym["id"] or (e["rel"] == "refs" and not refs):
            continue
        v = R.reaches(e, sym)
        if v is None or (v == "?" and e["rel"] == "refs"):
            continue
        d = by.setdefault((e["src"], v == "?"), {"src": e["src"], "file": e["file"], "lines": [], "via": set(), "how": "?" if v == "?" else "", "ref": True})
        if e["line"] not in d["lines"]:
            d["lines"].append(e["line"])
        if v and v != "?":
            d["via"].add(v)
        d["ref"] = d["ref"] and e["rel"] == "refs"
    solid = {s for (s, maybe) in by if not maybe}
    out = [d for (s, maybe), d in by.items() if not (maybe and s in solid)]
    nodes = g.cache.setdefault("nodebyid", {})
    for d in out:
        if d["src"] not in nodes:
            n = g.nodes("id=? ORDER BY line LIMIT 1", d["src"])
            nodes[d["src"]] = n[0] if n else {"id": d["src"], "file": d["file"], "name": d["file"], "line": d["lines"][0], "end_line": d["lines"][0]}
        d["node"] = nodes[d["src"]]
        d["test"] = bool(d["node"].get("test"))
    c[(sym["id"], refs)] = sorted(out, key=lambda d: (d["file"], d["lines"][0]))
    return c[(sym["id"], refs)]


def site_str(d):
    n = d["node"]
    who = n["name"] if n.get("kind") == "symbol" else "(top level)"
    tag = (f" (via {'; '.join(sorted(d['via']))})" if d["via"] else "") + (" (passed as a value)" if d["ref"] else "")
    return f"{d['file']}:{','.join(str(x) for x in d['lines'])} {who}{tag}"


def callers_of(g, sym, maybe=True):
    """Caller symbols (and files, for top-level calls). Name-only matches come last and only when `maybe`."""
    ds = [d for d in call_sites(g, sym) if maybe or not d["how"]]
    return [d["node"] for d in sorted(ds, key=lambda d: d["how"])]


def importers_of(g, file):
    """Files that import `file`'s module or package (Go: also the files of the same package)."""
    c = g.cache.setdefault("importers", {})
    if file not in c:
        c[file] = _importers_of(g, file)
    return c[file]


def import_index(g):
    """{imported file (Go: directory): {importing files}} for the whole repo, computed once per query."""
    if "impidx" not in g.cache:
        R, out = resolver(g), {}
        for e in g.edges("rel='imports'"):
            lang, spec_ = e["dst"].split(":", 2)[1:]
            t = R.go_dir(spec_) if lang == "go" else R.py_file(e["file"], spec_) if lang == "py" else \
                R.ts_file(e["file"], spec_) if lang in ("ts", "js") else None
            if t is not None:
                out.setdefault(t, set()).add(e["file"])
        g.cache["impidx"] = out
    return g.cache["impidx"]


def _importers_of(g, file):
    d = os.path.dirname(file)
    if file.endswith(".go"):                       # same-package files see each other without imports
        out = set(import_index(g).get(d, ())) | {f for f in resolver(g).dirs.get(d, ()) if f.endswith(".go")}
    else:
        out = set(import_index(g).get(file, ()))
    return sorted(out - {file})


def endpoints_of_symbol(g, sym):
    """Routes whose handler name is this symbol's: in its own file, or in a route file that defines no
    symbol of that name (then the handler must live elsewhere — name-resolved, rung 1)."""
    if "routes" not in g.cache:
        by_handler = {}
        for e in g.edges("rel='route'"):
            by_handler.setdefault(e.get("handler"), []).append((e["file"], e["dst"]))
        g.cache["routes"] = by_handler
        fs = set()
        for f, attrs in g.q("SELECT file, attrs FROM nodes WHERE kind='symbol'"):
            fs.add((f, json.loads(attrs or "{}").get("simple")))
        g.cache["file_simple"] = fs
    if sym.get("kind") == "file":
        return []
    simple = sym.get("simple") or sym["name"].split(".")[-1]
    out = set()
    for f, ep in g.cache["routes"].get(simple, ()):
        if f == sym["file"] or (f, simple) not in g.cache["file_simple"]:
            out.add(ep)
    return sorted(out)


def tc_of_tests(g, test_files):
    out = set()
    for f in test_files:
        for t in g.nodes("kind='test' AND file=?", f):
            out |= set(t.get("ids") or [])
    return sorted(out)


def enclosing_secs(g, file, line):
    return [n["id"] for n in g.nodes("kind='section' AND file=? AND line<=? AND end_line>=?", file, line, line)]


def reqs_of_tc_row(g, r):
    """Row-level FR refs win; else every FR its section or an enclosing section (e.g. the spec title) names."""
    if r.get("reqs"):
        return set(r["reqs"]), "row"
    out = set()
    for sid in enclosing_secs(g, r["file"], r["line"]):
        out |= {e["dst"][4:] for e in g.edges("src=? AND rel='mentions_req'", sid) if e["line"] == int(sid.rsplit("#L", 1)[1]) or sid == r.get("sec")}
    return out, "section"


def reqs_of_tcs(g, tcs):
    out = set()
    for t in tcs:
        for r in g.nodes("kind='tc' AND name=?", t):
            out |= reqs_of_tc_row(g, r)[0]
    return sorted(out)


def iface_methods(g, t):
    """`Iface.Method` has no definition of its own: a symbol made from the interface's method list."""
    if t.count(".") < 1:
        return []
    cls, m = t.rsplit(".", 1)
    out = []
    for n in g.nodes("kind='symbol' AND name=? ORDER BY file", cls.split(".")[-1]):
        if m in (n.get("methods") or {}):
            ln = n["methods"][m][0]
            out.append({**{k: n.get(k) for k in ("kind", "file", "phase", "test")}, "id": f"sym:{n['file']}#{n['name']}.{m}",
                        "name": f"{n['name']}.{m}", "simple": m, "symkind": "imethod", "line": ln, "end_line": ln})
    return out


def qualified(g, t):
    """`pkg.Func`, `module.func` or `pkg.Type.Method`: the name, in the package or module the prefix names."""
    p = t.split(".")
    for k in range(1, len(p)):
        rows = [s for s in g.nodes("kind='symbol' AND name=? ORDER BY file", ".".join(p[k:]))
                if (os.path.dirname(s["file"]) if s["file"].endswith(".go") else os.path.splitext(s["file"])[0]).endswith("/".join(p[:k]))]
        if rows:
            return rows
    return []


def resolve_target(g, target):
    """file path | sym id | Qual.name | name → (kind, [nodes])."""
    t = target.strip()
    if t.startswith("sym:"):
        return "symbol", g.nodes("id=?", t)
    if os.path.exists(os.path.join(g.root, t)) or g.q("SELECT 1 FROM files WHERE path=?", t):
        return "file", [{"id": f"file:{t}", "file": t, "name": t}]
    if "#" in t:
        return "symbol", g.nodes("id=?", f"sym:{t}")
    syms = g.nodes("kind='symbol' AND name=? ORDER BY file", t) or iface_methods(g, t) or qualified(g, t) or \
        [s for s in g.nodes("kind='symbol' AND id LIKE ? ORDER BY file", f"%#%{t.split('.')[-1]}") if s.get("simple") == t.split(".")[-1]]
    return "symbol", syms


def impact_of(g, syms, files, depth=3, whole_file=True):
    """Resolved callers hop by hop. Name-only matches (receiver type unknown) are followed too, but reported apart: they
    widen the tests to run, never the list of what is known to be affected."""
    start = {s["id"] for s in syms}
    seen, solid, hops, frontier = {s["id"]: s for s in syms}, set(start), [], [(s, True) for s in syms]
    maybe = {}
    for _ in range(depth):
        nxt, rows = {}, {}
        for s, sure in frontier:
            if s.get("kind") == "file":
                continue
            for d in call_sites(g, s):
                ok, n = sure and not d["how"], d["node"]
                if ok and n["id"] not in solid:
                    solid.add(n["id"])
                    seen[n["id"]] = n
                    maybe.pop(n["id"], None)
                    nxt[n["id"]] = (n, True)
                    rows[n["id"]] = f"{site_str(d)} → {s['name']}"
                elif not ok and n["id"] not in seen:
                    seen[n["id"]] = n
                    maybe[n["id"]] = n
                    nxt.setdefault(n["id"], (n, False))
        hops.append([(seen[k], v) for k, v in rows.items()])
        frontier = list(nxt.values())
    importer_files = set()
    for f in files:
        importer_files |= set(importers_of(g, f))
    known = [seen[i] for i in sorted(solid)]
    is_test = lambda f: bool(g.q("SELECT 1 FROM files WHERE path=? AND kind='test'", f))
    eps = sorted({e for s in known for e in endpoints_of_symbol(g, s)})
    more = sorted({e for s in maybe.values() for e in endpoints_of_symbol(g, s)} - set(eps))
    screens = sorted({e["src"] for ep in eps for e in g.edges("rel='binds' AND dst=?", ep)})
    fe = sorted({e["src"] for ep in eps for e in g.edges("rel='calls_endpoint' AND dst=?", ep)})
    direct = sorted({s["file"] for s in seen.values() if s.get("test")})      # tests that call it come first, then tests that import it
    beside = {os.path.dirname(f) for f in files}
    importing = {f for f in list(importer_files) + list(files) if is_test(f)} - set(direct)
    test_files = direct + sorted(f for f in importing if whole_file or os.path.dirname(f) in beside and not f.endswith(".go"))
    tcs = tc_of_tests(g, test_files)
    made = {r[0] for r in g.q("SELECT DISTINCT dst FROM edges WHERE rel IN ('creates','maps_table')")}
    tables = sorted({e["dst"][6:] for s in known for e in g.edges("src=? AND rel IN ('reads','writes')", s["id"]) if not made or e["dst"] in made})
    out = {"changed": sorted(start)}
    for i, h in enumerate(hops, 1):
        prod = [v for n, v in h if not n.get("test")]
        if prod or i == 1:
            out[f"hop_{i}"] = prod
    out.update({"affected_symbols": len(solid) - len(start), "endpoints": [e[3:] for e in eps],
                "tables": tables, "screens_binding": screens, "frontend_callers": fe, "tests_calling_it": len(direct), "tests_to_run": test_files, "tc_ids": tcs,
                "requirements": reqs_of_tcs(g, tcs), **({"importer_files": sorted(f for f in importer_files if f not in test_files)} if whole_file else
                   {"files_importing_its_module": len(importer_files), "tests_importing_its_module": len(importing)})})
    if maybe:
        out["possible_only"] = {"symbols": len(maybe), "nearest": [f"{n['file']}:{n['line']} {n['name']}" for n in maybe.values() if not n.get("test") and n.get("kind") == "symbol"][:8],
                                "endpoints": [e[3:] for e in more][:8], "why": "same method name, receiver type not visible to the index"}
    return out


def cmd_impact(g, a):
    kind, ns = resolve_target(g, a.target)
    if not ns:
        return {"target": a.target, "error": "not found (give a repo path, sym:<file>#<Qual.name>, or a symbol name)"}
    if kind == "file":
        syms = g.nodes("kind='symbol' AND file=? ORDER BY line", ns[0]["file"])
        return {"target": a.target, **impact_of(g, syms, [ns[0]["file"]])}
    return {"target": a.target, **impact_of(g, ns, sorted({s["file"] for s in ns}), whole_file=False)}


def type_refs(g, s):
    """Lines that name a type, in the files that can see it."""
    R, name, out = resolver(g), s["name"], []
    files = set(importers_of(g, s["file"])) | {s["file"]}
    for f in sorted(files):
        lang = CODE_EXT.get(os.path.splitext(f)[1])
        t = blank(lang, read_text(os.path.join(g.root, f)))
        same = R.key(f) == R.key(s["file"])
        rx = re.compile((r"(?<![\w.])" if same or lang != "go" else r"(?<=\.)") + re.escape(name) + r"\b")
        ls = [i for i, l in enumerate(t.split("\n"), 1) if rx.search(l) and not (f == s["file"] and i == s["line"])]
        if ls:
            out.append(f"{f}:{','.join(map(str, ls[:12]))}" + (f" (+{len(ls) - 12})" if len(ls) > 12 else ""))
    return out


def symbol_consumers(g, s):
    ds = call_sites(g, s)
    sure, maybe = [d for d in ds if not d["how"]], [d for d in ds if d["how"]]
    eps = endpoints_of_symbol(g, s)
    row = {"symbol": s["id"], "span": f"{s['file']}:{s['line']}-{s['end_line']}",
           "callers": [site_str(d) for d in sure if not d["test"]], "test_callers": [site_str(d) for d in sure if d["test"]]}
    if s.get("symkind") in ("class", "struct", "interface", "type"):
        R = resolver(g)
        key = R.key(s["file"])
        if R.is_iface(key, s["name"]):
            row["implemented_by"] = [f"{(R.tnode(*t) or {}).get('file', t[0])}#{t[1]}" for t in R.implementers(key, s["name"])]
            row["method_calls"] = [f"{m['simple']}: " + ("; ".join(site_str(d) for d in call_sites(g, m) if not d["how"] and not d["test"]) or "none")
                                   for n in sorted(s.get("methods") or {}) for m in iface_methods(g, f"{s['name']}.{n}") if m["file"] == s["file"]]
        row["named_at"] = type_refs(g, s)
    if maybe:
        row["possible_callers"] = [site_str(d) for d in maybe]
        row["possible_note"] = "same method name, receiver type not visible to the index: check these before counting them"
    fe = sorted({x["src"] for e in eps for x in g.edges("rel='calls_endpoint' AND dst=?", e)})
    scr = sorted({x["src"] for e in eps for x in g.edges("rel='binds' AND dst=?", e)})
    row.update({k: v for k, v in (("endpoints", [e[3:] for e in eps]), ("frontend_callers", fe), ("screen_bindings", scr)) if v})
    if CODE_EXT.get(os.path.splitext(s["file"])[1]) not in RESOLVED_LANGS:
        row["confidence"] = "name"
    return row


def flow_of(g, sym, depth=5, budget=60):
    """The calls a symbol makes, downward to the tables: branches that reach a table in full, the rest by name."""
    R, seen = resolver(g), set()

    def tables(n):
        out = []
        for e in g.edges("src=? AND rel IN ('reads','writes') ORDER BY line", n["id"]):
            x = f"{e['rel']} {e['dst'][6:]}:{e['line']}"
            if g.q("SELECT 1 FROM edges WHERE dst=? AND rel IN ('creates','maps_table') LIMIT 1", e["dst"]) and x not in out:
                out.append(x)
        return out

    def visit(n, d):
        seen.add(n["id"])
        kids, plain, got = [], [], tables(n)
        for (ln, c, via) in R.callees(n) if d < depth else []:
            if c["id"] in seen or c.get("test") and not n.get("test"):
                continue
            sub = visit(c, d + 1)
            (kids if sub[1] else plain).append((ln, c, via, sub))
        return kids, bool(got or kids), got, plain

    lines = []

    def show(n, v, d, at, via):
        if len(lines) >= budget:
            return
        lines.append("  " * d + f"{n['name']} {n['file']}:{n['line']}-{n['end_line']}" + (f" (called at line {at}{', via ' + via if via else ''})" if at else "")
                     + (f" [{', '.join(v[2])}]" if v[2] else ""))
        if v[3] and d < 3:
            lines.append("  " * (d + 1) + "also calls: " + ", ".join(f"{c['name']}:{ln}" for ln, c, _v, _s in v[3][:12]) + (" …" if len(v[3]) > 12 else ""))
        for (ln, c, vi, sub) in v[0]:
            show(c, sub, d + 1, ln, vi)

    show(sym, visit(sym, 0), 0, None, "")
    return lines


def cmd_flow(g, a):
    """Route → handler → … → tables, or the same downward from any symbol."""
    t = a.target.strip()
    m = re.match(r"^(GET|POST|PUT|PATCH|DELETE)\s+(/\S*)$", t, re.I)
    if m:
        hs = handlers_for(g, ep_id(m.group(1), m.group(2)))
        if not hs:
            return {"target": t, "error": "no route found"}
        out = []
        for h in hs[:3]:
            n = g.nodes("id=?", h["handler"]) if h.get("span") else []
            out.append({"route_at": h["route_at"], "handler": h["handler"], "flow": flow_of(g, n[0]) if n else []})
        return {"target": t, "flows": out}
    kind, ns = resolve_target(g, t)
    ns = [n for n in ns if n.get("kind") == "symbol"]
    if kind == "file" or not ns:
        return {"target": t, "error": "give a symbol or \"METHOD /path\""}
    return {"target": t, "matches": len(ns), "flows": [{"flow": flow_of(g, n)} for n in ns[:3]]}


def consumers_one(g, target):
    t = target.strip()
    m = re.match(r"^(GET|POST|PUT|PATCH|DELETE)\s+(/\S*)$", t, re.I)
    if m:
        e = ep_id(m.group(1), m.group(2))
        return {"endpoint": e[3:], "declared_in": [f"{d['file']}:{d['line']}" for d in g.edges("rel='declares' AND dst=?", e)],
                "handlers": handlers_for(g, e),
                "frontend_callers": [f"{x['src']} @{x['file']}:{x['line']}" for x in g.edges("rel='calls_endpoint' AND dst=?", e)],
                "screen_bindings": [{"screen": x["src"], "component": x.get("component"), "field": x.get("field"), "shape": x.get("shape"),
                                     "at": f"{x['file']}:{x['line']}"} for x in g.edges("rel='binds' AND dst=?", e)],
                "tc_rows": sorted({f"{x['src'].split('/', 1)[1]} (phase {x['src'][3:].split('/')[0]})" for x in g.edges("rel='exercises_ep' AND dst=?", e)})}
    if t.startswith("table:"):
        tb = f"table:{t[6:].lower()}"
        return {"table": tb[6:], "created_by": [f"{x['file']}:{x['line']}" for x in g.edges("rel IN ('creates','maps_table') AND dst=?", tb)],
                "altered_by": [f"{x['file']}:{x['line']}" for x in g.edges("rel='alters' AND dst=?", tb)],
                "readers": sorted({x["src"] for x in g.edges("rel='reads' AND dst=?", tb)}),
                "writers": sorted({x["src"] for x in g.edges("rel='writes' AND dst=?", tb)})}
    kind, ns = resolve_target(g, t)
    if not ns:
        return {"target": t, "error": "not found"}
    out = []
    for s in ns[:5]:
        if kind == "file":
            out.append({"file": s["file"], "importers": importers_of(g, s["file"])})
            continue
        out.append(symbol_consumers(g, s))
    return {"target": t, "matches": len(ns), "consumers": out}


def phase_introduced(g, file):
    """Earliest phase-N-complete tag that already contains the file (None = not in any gated phase)."""
    if "tagfiles" not in g.cache:
        tf = {}
        for t in (git(g.root, "tag", "--list", "phase-*-complete") or "").split():
            m = re.match(r"phase-(\d+)-complete$", t)
            if m:
                tf[int(m.group(1))] = set((git(g.root, "ls-tree", "-r", "--name-only", t) or "").splitlines())
        g.cache["tagfiles"] = tf
    hits = [n for n, files in g.cache["tagfiles"].items() if file in files]
    return min(hits) if hits else None


def git_show_many(root, rev, files):
    """{file: text or None} for `rev:file` of many files in one `git cat-file --batch` process."""
    out = {}
    if not files:
        return out
    try:
        p = subprocess.Popen(["git", "-C", root, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        data, _ = p.communicate("".join(f"{rev}:{f}\n" for f in files).encode())
    except OSError:
        return {f: None for f in files}
    pos = 0
    for f in files:
        nl = data.find(b"\n", pos)
        head = data[pos:nl].decode(errors="replace").split()
        pos = nl + 1
        if len(head) == 3 and head[1] == "blob":
            size = int(head[2])
            out[f] = data[pos:pos + size].decode("utf-8", errors="replace")
            pos += size + 1
        else:
            out[f] = None
    return out


def cmd_consumers(g, a):
    if not a.changed_since:
        if not a.target:
            return {"error": "give a target or --changed-since SHA"}
        if ";" in a.target:                                # several names in one call, like find
            return {x: consumers_one(g, x) for x in [x.strip() for x in a.target.split(";")][:12] if x}
        return consumers_one(g, a.target)
    files, deleted = changed_since(g, a.changed_since)
    if files is None:
        return {"error": f"git diff against {a.changed_since} failed"}
    syms = changed_symbols(g, {f: r for f, r in files.items() if not g.q("SELECT 1 FROM files WHERE path=? AND kind='test'", f)})
    changed_files = set(files)
    old_defs = {}
    for f, old in git_show_many(g.root, a.changed_since, sorted({s["file"] for s in syms})).items():
        lang = CODE_EXT.get(os.path.splitext(f)[1])
        old_defs[f] = {d_[1] for d_ in DEFS.get(lang, lambda _l: [])(old.split("\n"))} if old is not None else set()
    rows = []
    for s in syms:
        if re.fullmatch(r"__\w+__", s.get("simple") or ""):
            continue                                  # dunders resolve by name to every class: noise at rung 1
        ds = [d for d in call_sites(g, s) if d["file"] not in changed_files]
        ext, poss = [d for d in ds if not d["how"]], [d for d in ds if d["how"]]
        imps = [f for f in importers_of(g, s["file"]) if f not in changed_files]
        eps = endpoints_of_symbol(g, s)
        fe = sorted({x["src"] for e in eps for x in g.edges("rel='calls_endpoint' AND dst=?", e)})
        scr = sorted({x["src"] for e in eps for x in g.edges("rel='binds' AND dst=?", e)})
        if not (ext or poss or eps or fe or scr):
            continue
        rows.append({"changed": s["id"], "span": f"{s['file']}:{s['line']}-{s['end_line']}",
                     "existed_at_base": s["name"] in old_defs.get(s["file"], set()),
                     "file_in_gated_phase": phase_introduced(g, s["file"]), "endpoints": [e[3:] for e in eps],
                     "external_callers": [site_str(d) for d in ext][:15],
                     **({"possible_callers": [site_str(d) for d in poss][:8]} if poss else {}),
                     "importer_files_outside_change": imps[:15], "frontend_callers": fe, "screen_bindings": scr})
    contracts = []
    for f in sorted(files):
        if re.search(r"docs/design/phases/\d+/.*(contracts?|\.wireframe|\.ui-spec)", f):
            contracts.append(f)
    tables = sorted({e["dst"][6:] for f in files for e in g.edges("file=? AND rel IN ('creates','alters')", f)})
    rows.sort(key=lambda r: (not r["existed_at_base"], -(len(r["external_callers"]) + len(r["endpoints"]) + len(r["frontend_callers"]))))
    return {"since": a.changed_since, "changed_files": len(files), "deleted_files": deleted, "changed_symbols": len(syms),
            "with_consumers": rows, "migrations_touch_tables": [consumers_one(g, f"table:{t}") for t in tables][:10],
            "note": "external_callers are resolved through imports and types; possible_callers match by method name only: check them."}


def cmd_diff_context(g, a):
    phase = int(a.phase) if a.phase is not None else None
    base = a.base or default_base(g, phase)
    files, deleted = changed_since(g, base)
    if files is None:
        return {"error": f"git diff against {base} failed (give --base SHA)"}
    syms = changed_symbols(g, files)
    sym_rows = []
    for s in syms:
        eps = endpoints_of_symbol(g, s)
        tables = sorted({e["dst"][6:] for e in g.edges("src=? AND rel IN ('reads','writes')", s["id"])})
        sym_rows.append({"symbol": s["name"], "span": f"{s['file']}:{s['line']}-{s['end_line']}",
                         **({"test": True} if s.get("test") else {}), "endpoints": [e[3:] for e in eps], "tables": tables})
    # spec sections governing the change: sections that mention a touched endpoint
    eps = sorted({e for r in sym_rows for e in r["endpoints"]})
    sids = set()
    for e in eps:
        for x in g.edges("rel IN ('mentions_ep') AND dst=?", f"ep:{e}"):
            if phase is None or x["file"].startswith(f"docs/design/phases/{phase}/"):
                sids.add(x["src"])
        for x in g.edges("rel='declares' AND dst=?", f"ep:{e}"):
            n = g.nodes("kind='section' AND file=? AND line<=? AND end_line>=? ORDER BY line DESC", x["file"], x["line"], x["line"])
            if n:
                sids.add(n[0]["id"])
    test_files = sorted(f for f in files if g.q("SELECT 1 FROM files WHERE path=? AND kind='test'", f))
    tcs = tc_of_tests(g, test_files)
    other = sorted(f for f in files if not g.q("SELECT 1 FROM files WHERE path=? AND kind IN ('code','test')", f))
    return {"base": base, "head": g.meta("head"), "changed_code_files": sorted(f for f in files if f not in other),
            "other_changed_files": other, "deleted_files": deleted, "changed_symbols": sym_rows,
            "endpoints_touched": eps, "tc_ids_in_changed_tests": tcs, "requirements": reqs_of_tcs(g, tcs),
            "spec_sections_to_read": section_rows(g, sids),
            "note": "Review the changed spans (read each file:start-end), then the listed spec sections. "
                    "`consumers --changed-since <base>` lists who depends on each changed symbol."}


def cmd_trace(g, a):
    t = a.id.strip()
    if t.startswith("TC-"):
        rows = g.nodes("kind='tc' AND name=? ORDER BY phase, file, line", t)
        tests = tests_for(g, t)
        return {"tc": t, "defined_in": [{"phase": r["phase"], "spec": f"{r['file']}:{r['line']}", "priority": r.get("priority"),
                                         "tier": r.get("tier"), "section": r.get("section"), **({"from_range": True} if r.get("from_range") else {})} for r in rows],
                "tests": [{"test": x["name"], "at": f"{x['file']}:{x['line']}", "skipped": x.get("skipped")} for x in tests],
                "results": [{"sidecar": e["src"][8:], "verdict": e.get("verdict")} for e in g.edges("rel='result' AND dst=?", f"tcid:{t}")],
                "requirements": reqs_of_tcs(g, [t]),
                "mentioned_in": sorted({f"{e['file']}:{e['line']}" for e in g.edges("rel='mentions_tc' AND dst=?", f"tcid:{t}")})[:10]}
    rid = f"req:{t}"
    req = g.nodes("id=?", rid)
    phases = sorted({e["dst"][6:] for e in g.edges("src=? AND rel='assigned_to'", rid)}, key=lambda x: int(x) if x.isdigit() else 0)
    secs = sorted({e["src"] for e in g.edges("rel='mentions_req' AND dst=?", rid) if e["src"].startswith("sec:")})
    tcs = {}
    files_mentioning = {e["file"] for e in g.edges("rel='mentions_req' AND dst=?", rid)}
    for r in g.nodes("kind='tc' ORDER BY phase, name"):
        if t in (r.get("reqs") or []) or (not r.get("reqs") and r["file"] in files_mentioning and t in reqs_of_tc_row(g, r)[0]):
            tcs.setdefault(r["name"], r)
    tc_rows = []
    for name, r in sorted(tcs.items()):
        tests = tests_for(g, name)
        tc_rows.append({"tc": name, "phase": r["phase"], "priority": r.get("priority"), "tier": r.get("tier"),
                        "link": reqs_of_tc_row(g, r)[1], "tests": len([x for x in tests if not x.get("skipped")]),
                        "result": results_for(g, name)})
    eps = set()
    for sn in g.nodes("kind='section' AND id IN (%s)" % ",".join("?" * len(secs)), *secs) if secs else []:
        eps |= {e["dst"] for e in g.edges("rel='mentions_ep' AND file=? AND line>=? AND line<=?", sn["file"], sn["line"], sn["end_line"])}
    eps = sorted(eps)
    return {"req": t, "text": req[0].get("text") if req else None, "moscow": req[0].get("moscow") if req else None,
            "defined_at": f"{req[0]['file']}:{req[0]['line']}" if req else None,
            "sources": [{"doc": e["dst"][5:], **({"section": e["section"]} if e.get("section") else {}),
                         "exists": bool(g.nodes("id=?", e["dst"]))} for e in g.edges("src=? AND rel='derived_from'", rid)],
            "phases": phases,
            "workflows": [e["src"] for e in g.edges("rel='exercises' AND dst=?", rid)],
            "spec_sections": section_rows(g, secs), "tc": tc_rows,
            "endpoints": [{"endpoint": e[3:], "handlers": [h.get("handler") for h in handlers_for(g, e)]} for e in eps]}


def cmd_orphans(g, a):
    phase = int(a.phase) if a.phase is not None else None
    ph = " AND phase=?" if phase is not None else ""
    pa = [phase] if phase is not None else []
    declared = sorted({r[0] for r in g.q("SELECT DISTINCT id FROM nodes WHERE kind='endpoint'" + ph, *pa)})
    no_handler = [e[3:] for e in declared if not handlers_for(g, e)]
    routes = sorted({(e["dst"], e["file"], e["line"]) for e in g.edges("rel='route'")})
    all_declared = {r[0] for r in g.q("SELECT DISTINCT id FROM nodes WHERE kind='endpoint'")}
    def declared_match(ep):
        if ep in all_declared:
            return True
        meth, path = ep[3:].split(" ", 1)
        return any(d[3:].split(" ", 1)[0] in (meth, "ANY") and (path.endswith(d[3:].split(" ", 1)[1]) or d[3:].split(" ", 1)[1].endswith(path))
                   for d in all_declared) if meth != "ANY" else any(d.endswith(path) for d in all_declared)
    no_contract = [f"{e[3:]} @{f}:{l}" for e, f, l in routes if not declared_match(e)] if all_declared else []
    reqs = g.nodes("kind='req' ORDER BY name")
    req_ids = sorted({r["name"] for r in reqs})
    covered = {e["dst"][4:] for e in g.edges("rel IN ('covers','mentions_req')") if e["file"].startswith("docs/design/phases/")}
    tc_reqs = {x for r in g.nodes("kind='tc'") for x in (r.get("reqs") or [])}
    assigned = {e["src"][4:] for e in g.edges("rel='assigned_to'")}
    fr_no_spec = [r for r in req_ids if r not in covered and r.startswith("FR")]
    in_phase = {e["src"][4:] for e in g.edges("rel='assigned_to' AND dst=?", f"phase:{phase}")} if phase is not None else assigned
    fr_no_tc = [r for r in sorted(in_phase) if r.startswith("FR") and r not in tc_reqs]
    defined = {r[0] for r in g.q("SELECT DISTINCT name FROM nodes WHERE kind='tc'")}
    unknown = sorted({(i, t["file"]) for t in g.nodes("kind='test'") for i in (t.get("ids") or []) if i not in defined})
    # IDs a phase's specs mention (EARS, prose) that no phase inventories: a test case with no row/priority
    unlisted = []
    for e in g.edges("rel='mentions_tc'" + (" AND file LIKE ?" if phase is not None else ""), *([f"docs/design/phases/{phase}/%"] if phase is not None else [])):
        tid = e["dst"][5:]
        if tid not in defined and not e.get("deferred"):
            unlisted.append(f"{tid} @{e['file']}:{e['line']}")
    screens = g.nodes("kind='screen'" + ph, *pa)
    pages = g.nodes("kind='page'")
    baselined = {norm_path(p["route"]) for p in pages if p.get("route")}
    routes_ui = {e["src"][6:] for e in g.edges("rel='renders'")}
    scr_no_baseline = [f"{s['name']} ({s.get('route')})" for s in screens if pages and s.get("route") and norm_path(s["route"]) not in baselined]
    scr_no_route = [f"{s['name']} ({s.get('route') or 'no route in spec'})" for s in screens
                    if routes_ui and (not s.get("route") or norm_path(s["route"]) not in routes_ui)]
    # requirements/ ↔ BRD, from the BRD's Source column / `Source:` lines (only once the BRD cites any source)
    rdocs = {r["id"] for r in g.nodes("kind='requirement_doc'")}
    derived = g.edges("rel='derived_from'")
    cited = {e["dst"] for e in derived}
    sourced = {e["src"][4:] for e in derived}
    src_unused = sorted(d[5:] for d in rdocs - cited) if derived else []
    fr_no_source = [r for r in req_ids if r.startswith("FR") and r not in sourced] if derived else []
    src_missing = sorted({f"{e['dst'][5:]} (cited by {e['src'][4:]})" for e in derived if e["dst"] not in rdocs})
    return {"phase": phase, "endpoints_without_handler": no_handler, "handlers_without_contract": no_contract,
            "frs_without_spec": fr_no_spec, "frs_in_scope_without_tc": fr_no_tc,
            "requirement_docs_no_fr_cites": src_unused, "frs_without_source": fr_no_source,
            "sources_cited_but_missing": src_missing,
            "tests_naming_undefined_tc": [f"{i} @{f}" for i, f in unknown],
            "tc_mentioned_never_listed": sorted(set(unlisted)),
            "screens_without_stitch_baseline": scr_no_baseline, "screens_without_code_route": scr_no_route,
            "note": "rung-1 regex extraction: confirm a code-side orphan by reading the file before acting."}


def cmd_unlocked(g, a):
    phase = int(a.phase)
    wfs = g.nodes("kind='workflow' AND phase<=? ORDER BY phase, line", phase)
    e2e = [r for r in g.nodes("kind='tc' AND phase=? ORDER BY name", phase) if r.get("tier") == "e2e" or r.get("category") == "E2E"]
    specs = sorted({t["file"] for t in g.nodes("kind='test'") if re.search(r"(^|/)(e2e|playwright|cypress|\.maestro)(/|$)|\.e2e\.|\.spec\.[jt]sx?$", t["file"])
                    and not t["file"].startswith("tests/acceptance/")})
    return {"phase": phase,
            "this_phase": [{"id": w["name"], "text": w.get("text"), "at": f"{w['file']}:{w['line']}",
                            "frs": [e["dst"][4:] for e in g.edges("src=? AND rel='exercises'", w["id"])]} for w in wfs if w["phase"] == phase],
            "regression": [{"id": w["name"], "phase": w["phase"], "text": w.get("text")} for w in wfs if w["phase"] != phase],
            "e2e_tc_rows": [{"tc": r["name"], "priority": r.get("priority"), "spec": f"{r['file']}:{r['line']}", "desc": r.get("desc", "")[:80]} for r in e2e],
            "committed_e2e_spec_files": specs,
            "manifest_field": [w["name"] for w in wfs if w["phase"] == phase],
            "note": "Scope = this_phase workflows + e2e_tc_rows; regression = earlier phases' workflows and committed e2e specs. Never invent scenarios."}


def cmd_gate(g, a):
    phase = int(a.phase)
    results = a.results if a.results else discover_results(g, phase)
    inv = tc_inventory(g, phase, results=results, diff_base=a.diff_base, gate_mode=True)
    out = {"phase": phase, "tc": inv}
    blk = ["TC: " + b for b in blocking_lines(inv)]
    if not a.tc_only:
        rs = roster_summary(g, phase)
        ev = evidence_summary(g, phase)
        out.update({"roster": rs, "evidence": ev})
        if not rs["roster_present"]:
            blk.append(f"ROSTER: agent_state/phases/{phase}/roster.json missing")
        blk += [f"ROSTER: {x} never completed" for x in rs["missing"]]
        blk += [f"ROSTER: {x} failed with no later completion" for x in rs["dangling_failed"]]
        for s in ev["sidecars"]:
            if s["verdict"] != "PASS" or (s.get("failed") or 0) > 0 or (s.get("flaky") or 0) > 0:
                blk.append(f"EVIDENCE: {s['file']} verdict {s['verdict']} failed={s.get('failed')} flaky={s.get('flaky')}")
            if s["stale"]:
                blk.append(f"EVIDENCE: {s['file']} is STALE (code_sha is not the current code commit)")
        for r in ev["reconcilers"]:
            if r["blocking"] is None:
                blk.append(f"RECONCILE: {r['file']} has no 'BLOCKING:N WARNING:N INFO:N' line")
            elif r["blocking"] > 0:
                blk.append(f"RECONCILE: {r['file']} BLOCKING:{r['blocking']}")
    out["blocking"] = blk
    out["warnings"] = ["TC: " + w for w in warning_lines(inv)]
    out["warning_count"] = inv["warning_count"]
    out["policy"] = inv["policy"]
    out["verdict"] = "PASS" if not blk else "FAIL"
    dest = a.out or os.path.join(g.dir, f"tc-gate-phase-{phase}.json")
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with open(dest, "w") as f:
        json.dump(inv if a.tc_only else out, f, indent=1)
    summ = {"phase": phase, "verdict": out["verdict"], "tc": {"verdict": inv["verdict"], "covered": f"{inv['passed']}/{inv['total']}",
            "mode": inv["mode"], "missing": len(inv["missing"]), "failing": len(inv["failing"]),
            "range_expanded": len(inv["graph"]["range_expanded_ids"]), "warning_count": inv["warning_count"],
            "warnings": {w["check"]: w["count"] for w in inv["warnings"]}}, "blocking": blk,
            "warnings": out["warnings"], "policy": inv["policy"], "detail": dest}
    with open(os.path.join(g.dir, f"summary-phase-{phase}.json"), "w") as f:
        json.dump(summ, f, indent=1)
    out["detail"] = os.path.relpath(dest, g.root) if dest.startswith(g.root) else dest
    return out


def cmd_warnings(g, a):
    """D-002 alignment tracker: per phase, the warn-mode findings that would block under strict, and whether the
    phase is ready for `policy --strict`. Reads the same inputs the gate does (reports/ sidecars, base_sha)."""
    pol = load_gate_policy(g.root)
    # every phase the TC gate applies to (verify-gate (h) skips a phase with no docs/design/phases/N/)
    phases = [int(a.phase)] if a.phase else \
        [p for p in g.phases() if os.path.isdir(os.path.join(g.root, "docs", "design", "phases", str(p)))]
    rows, total = [], 0
    for p in phases:
        inv = tc_inventory(g, p, results=discover_results(g, p), gate_mode=True, policy=pol)
        n_blk = len(blocking_lines(inv))
        total += inv["warning_count"]
        rows.append({"phase": p, "tc_verdict": inv["verdict"], "blocking_now": n_blk, "warning_count": inv["warning_count"],
                     "warnings": {w["check"]: w["count"] for w in inv["warnings"]},
                     "ready_for_strict": inv["warning_count"] == 0,
                     "items": {w["check"]: w["items"] for w in inv["warnings"]}})
    return {"policy": {"strict_checks": sorted(pol["strict"]), "source": pol["source"], **({"error": pol["error"]} if pol["error"] else {})},
            "total_warnings": total, "phases": rows,
            "fixes": {k: v[1] for k, v in TC_GATE_CHECKS.items()},
            "enforce": "sdlc-graph.py policy --strict (all) | --strict-check CHECK (one at a time) — writes " + GATE_POLICY_FILE}


def cmd_policy(root, a):
    """Show or set the project's TC gate policy (agent_state/config/gate-policy.json, D-002)."""
    path = os.path.join(root, GATE_POLICY_FILE)
    if a.strict or a.warn or a.strict_check or a.warn_check:
        try:
            doc = json.load(open(path)) if os.path.exists(path) else {}
            if not isinstance(doc, dict):
                raise ValueError("top level must be an object")
        except (OSError, ValueError) as e:
            return {"_line": f"sdlc-graph policy: {path} is unreadable ({e}) — fix or delete it first", "_rc": 2}
        tc = doc.get("tc_gate") if isinstance(doc.get("tc_gate"), dict) else {}
        checks = set(tc.get("strict_checks") or []) & set(TC_GATE_CHECKS)
        for c in (a.strict_check or []) + (a.warn_check or []):
            if c not in TC_GATE_CHECKS:
                return {"_line": f"sdlc-graph policy: unknown check {c} (known: {', '.join(TC_GATE_CHECKS)})", "_rc": 2}
        if a.strict:
            tc = {"strict": True, "strict_checks": sorted(TC_GATE_CHECKS)}
        elif a.warn:
            tc = {"strict": False, "strict_checks": []}
        else:
            if tc.get("strict") is True:
                checks = set(TC_GATE_CHECKS)
            checks = (checks | set(a.strict_check or [])) - set(a.warn_check or [])
            tc = {"strict": checks == set(TC_GATE_CHECKS), "strict_checks": sorted(checks)}
        doc["tc_gate"] = tc
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(doc, f, indent=2)
            f.write("\n")
    pol = load_gate_policy(root)
    return {"file": GATE_POLICY_FILE, "source": pol["source"], **({"error": pol["error"]} if pol["error"] else {}),
            "checks": {k: ("BLOCK" if k in pol["strict"] else "WARN") + " — " + v[0] for k, v in TC_GATE_CHECKS.items()},
            "always_blocks": "everything tc-inventory.py blocks on: uncovered/failing HIGH+MEDIUM IDs, comment-only and "
                             "skipped-only coverage, cross-phase and in-phase duplicates, range annotations in tests, "
                             "unacknowledged test weakening, unreadable sidecars, a phase with no TC rows",
            "decision": "D-002 (docs/DECISIONS.md)"}


def cmd_repomap(g, a):
    files = sorted(r[0] for r in g.q("SELECT path FROM files WHERE kind='code'"))
    fset = set(files)
    adj = {f: set() for f in files}
    simple_def = {}
    for s in g.nodes("kind='symbol'"):
        simple_def.setdefault(s.get("simple") or s["name"], set()).add(s["file"])
    for e in g.edges("rel='calls'"):
        src_f = e["file"]
        if src_f not in adj:
            continue
        for b in simple_def.get(e["dst"][5:], ()):
            if b != src_f and b in adj and len(simple_def[e["dst"][5:]]) <= 3:
                adj[src_f].add(b)
    for f in files:
        for imp in importers_of(g, f):
            if imp in fset and imp != f:
                adj[imp].add(f)
    focus = {x.strip() for x in (a.focus or "").split(",") if x.strip()}
    pers = {f: (50.0 if f in focus or any(f.startswith(x.rstrip("/") + "/") for x in focus) else 1.0) for f in files}
    tot = sum(pers.values()) or 1.0
    pers = {f: v / tot for f, v in pers.items()}
    pr = dict(pers)
    for _ in range(40):
        nxt = {f: 0.15 * pers[f] for f in files}
        dangling = sum(pr[f] for f in files if not adj[f])
        for f in files:
            outs = adj[f]
            for o_ in outs:
                nxt[o_] += 0.85 * pr[f] / len(outs)
        for f in files:
            nxt[f] += 0.85 * dangling * pers[f]
        pr = nxt
    ranked = sorted(pr.items(), key=lambda x: (-x[1], x[0]))
    rows = []
    for f, s in ranked:
        syms = [x["name"] for x in g.nodes("kind='symbol' AND file=? ORDER BY line", f)]
        eps = [e["dst"][3:] for e in g.edges("rel='route' AND file=?", f)]
        rows.append({"file": f, "rank": round(s * 1000, 3), "symbols": syms[:6] + ([f"+{len(syms) - 6}"] if len(syms) > 6 else []),
                     **({"routes": eps[:4]} if eps else {})})
    return {"files": len(files), "focus": sorted(focus), "ranked": rows}


def cmd_stats(g, a):
    return {"root": g.root, "graph": g.path, "head": g.meta("head"), "built_at": g.meta("built_at"),
            "files": dict(g.q("SELECT kind, count(*) FROM files GROUP BY kind ORDER BY kind")),
            "nodes": dict(g.q("SELECT kind, count(*) FROM nodes GROUP BY kind ORDER BY kind")),
            "edges": dict(g.q("SELECT rel, count(*) FROM edges GROUP BY rel ORDER BY rel")),
            "phases": g.phases()}


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# Interactive questions: find / status (the main session), behind graph-policy.json "interactive"
# ═══════════════════════════════════════════════════════════════════════════════════════════════
GRAPH_POLICY_FILE = os.path.join("agent_state", "config", "graph-policy.json")
# The shipped default, decided by measurement (scripts/eval-question-tokens.py, docs/evals/graph-find/README.md):
# on a 21-question A/B (bigapp, claude-opus-5-5, 2 reps) find/status RAISED the median tokens per question by 32% at
# equal accuracy, missing the >=20% saving bar, so `status` ships OFF; a project opts in with
# `sdlc-graph.py interactive on` (or SDLC_GRAPH_INTERACTIVE=1). `find` is ON unless switched off: that A/B measured the main
# session's one-off questions, while half of a planning run's index misses were agents grepping the documents for lack of it.
INTERACTIVE_DEFAULT = False
INTERACTIVE_RC = 5          # distinct exit code: "the capability is switched off, explore normally"
INTERACTIVE_CMDS = ("find", "ask", "status")


def interactive_policy(root):
    """(enabled, source). env SDLC_GRAPH_INTERACTIVE=0|1 (one run) > graph-policy.json {"interactive": bool} > default.
    An unreadable file, or a non-boolean value, falls back to the default and says so."""
    env = (os.environ.get("SDLC_GRAPH_INTERACTIVE") or "").strip().lower()
    if env in ("1", "true", "on", "yes"):
        return True, "env SDLC_GRAPH_INTERACTIVE=1"
    if env in ("0", "false", "off", "no"):
        return False, "env SDLC_GRAPH_INTERACTIVE=0"
    path = os.path.join(root, GRAPH_POLICY_FILE)
    if os.path.exists(path):
        try:
            v = json.load(open(path)).get("interactive")
            if isinstance(v, bool):
                return v, GRAPH_POLICY_FILE
            return INTERACTIVE_DEFAULT, f"default ({GRAPH_POLICY_FILE} has no boolean \"interactive\")"
        except (OSError, ValueError, AttributeError) as e:
            return INTERACTIVE_DEFAULT, f"default ({GRAPH_POLICY_FILE} unreadable: {e})"
    return INTERACTIVE_DEFAULT, "default"


# The project's index setting: on | off | auto. "off" stops the look-ups, the briefs and the instructions to use them
# (agent-brief.py, agent-budget.py, inject-project-facts.sh ask `sdlc-graph.py index`). The traceability commands (tc, trace,
# orphans, unlocked, gate, warnings, split, build) work at every setting: the gate is a process step, not a look-up.
INDEX_DEFAULT = "auto"
INDEX_OFF_CMDS = ("find", "status", "consumers", "impact", "flow", "context", "brief", "diff-context", "repomap")


def index_policy(root):
    """(setting, in use, source). env SDLC_INDEX (one run) > graph-policy.json {"index": ...} > auto. auto = in use: no size at
    which a project does better without it has been measured. Anything unreadable or unknown counts as auto."""
    env = (os.environ.get("SDLC_INDEX") or "").strip().lower()
    env = {"0": "off", "1": "on"}.get(env, env)
    if env in ("on", "off", "auto"):
        return env, env != "off", f"env SDLC_INDEX={env}"
    try:
        with open(os.path.join(root, GRAPH_POLICY_FILE)) as f:
            v = json.load(f).get("index")
    except (OSError, ValueError, AttributeError):
        v = None
    if v in ("on", "off", "auto"):
        return v, v != "off", GRAPH_POLICY_FILE
    return INDEX_DEFAULT, True, "default"


def set_policy(root, key, value):
    """Write one key of graph-policy.json, keeping the others; the error text if the file can't be read."""
    path = os.path.join(root, GRAPH_POLICY_FILE)
    try:
        doc = json.load(open(path)) if os.path.exists(path) else {}
        if not isinstance(doc, dict):
            raise ValueError("top level must be an object")
    except (OSError, ValueError) as e:
        return f"{path} is unreadable ({e}) — fix or delete it first"
    doc[key] = value
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")
    return ""


def cmd_index(root, a):
    err = set_policy(root, "index", a.state) if a.state else ""
    if err:
        return {"_line": f"sdlc-graph index: {err}", "_rc": 2}
    setting, on, src = index_policy(root)
    return {"_line": f"index: {'on' if on else 'off'} (setting {setting}, from {src}); traceability and the gate work at every setting", "_rc": 0}


def cmd_interactive(root, a):
    if a.state:
        err = set_policy(root, "interactive", a.state == "on")
        if err:
            return {"_line": f"sdlc-graph interactive: {err}", "_rc": 2}
    on, src = interactive_policy(root)
    return {"_line": f"interactive graph (find/status): {'on' if on else 'off'} — from {src}; default: find on, status off; "
                     f"pipeline commands are unaffected", "_rc": 0}


STOPWORDS = set("""a an the of in on at to for from by with and or not no is are was were be been being do does did
have has had it its this that these those there here what which who whom whose where when why how whether any all
some each every our we us you your i me my they them their he she his her can could should would will shall may
might must about into over under than then so if as up out also just only show tell list find give explain please
get got let lets which's what's where's how's why's vs via per one two etc ok yes still currently right now
know want need see look""".split())
QKIND_ALIASES = {"docs": {"spec", "screen", "phasedoc", "brd", "ledger", "doc", "note"},
                 "code": {"symbol", "route", "table"}, "tests": {"test"}, "reports": {"report", "manifest"}}


def query_refs(q):
    """IDs and targets named in a question, in order: (kind, canonical, as written)."""
    out, seen = [], set()

    def add(k, c, raw):
        if (k, c) not in seen:
            seen.add((k, c))
            out.append((k, c, raw))
    for m in EP_RE.finditer(q):
        add("ep", ep_id(m.group(1), m.group(2)), m.group(0))
    for m in REQ_RE.finditer(q):
        add("req", m.group(1), m.group(1))
    for m in re.finditer(r"(?<![A-Za-z0-9])TC-([A-Z0-9]+)-(\d+)(?![0-9])", q):
        add("tc", f"TC-{m.group(1)}-{m.group(2)}", m.group(0))
    for m in DEC_RE.finditer(q):
        add("ledger", f"D-{int(m.group(1))}", m.group(0))
    for m in FACT_RE.finditer(q):
        add("ledger", f"F-{int(m.group(1))}", m.group(0))
    for m in ADR_RE.finditer(q):
        add("ledger", f"{m.group(1)}-{int(m.group(2))}", m.group(0))
    for m in re.finditer(r"\bphase\s*#?\s*(\d{1,2})\b", q, re.I):
        add("phase", int(m.group(1)), m.group(0))
    for m in re.finditer(r"\btable\s+[`\"']?([a-z_][a-z0-9_]*)", q, re.I):
        add("table", m.group(1).lower(), m.group(0))
    for m in re.finditer(r"[`\"']?((?:[\w.-]+/)+[\w.-]+\.\w{1,5}|[\w-]+\.(?:py|go|ts|tsx|js|jsx|java|kt|rs|sql|md|json|yaml|yml))[`\"']?", q):
        add("file", m.group(1), m.group(1))
    for m in re.finditer(r"`([A-Za-z_][\w.]*)(?:\(\))?`|\b([A-Za-z_]\w*_\w+|[a-z]+[A-Z]\w*|[A-Z][a-z0-9]+[A-Z]\w*)(?:\(\))?", q):
        name = m.group(1) or m.group(2)
        if name and not REQ_RE.fullmatch(name) and not name.startswith("TC_"):
            add("symbol", name, name)
    return out


def query_terms(q, refs):
    t = q
    for (_k, _c, raw) in refs:
        if _k in ("ep", "req", "tc", "ledger", "file"):
            t = t.replace(raw, " ")
    words = []
    for w in re.findall(r"[A-Za-z0-9_]+", words_of(t)):
        lw = w.lower()
        if len(lw) < 2 or lw in STOPWORDS or lw.isdigit() and len(lw) < 2:
            continue
        if lw not in words:
            words.append(lw)
    return words[:16]


def span(r):
    return f"{r['file']}:{r['start']}" + (f"-{r['end_']}" if r["end_"] and r["end_"] != r["start"] else "")


def doc_rows(g, where, *args):
    cols = ("id", "file", "kind", "phase", "start", "end_", "title", "summary")
    return [dict(zip(cols, r)) for r in g.q(f"SELECT {', '.join(cols)} FROM docs WHERE {where}", *args)]


def req_brief(g, rid):
    """FR-x → phases, TC rows, with tests, results — one short string."""
    cache = g.cache.setdefault("req_brief", {})
    if rid in cache:
        return cache[rid]
    phases = sorted({int(e["dst"][6:]) for e in g.edges("src=? AND rel='assigned_to'", f"req:{rid}") if e["dst"][6:].isdigit()})
    tcs = sorted({e["src"].split("/", 1)[1] for e in g.edges("rel='verifies_req' AND dst=?", f"req:{rid}")})
    with_tests = sum(1 for t in tcs if g.q("SELECT 1 FROM edges WHERE rel='verifies' AND dst=? LIMIT 1", f"tcid:{t}"))
    s = f"{rid}: phase {','.join(map(str, phases)) or '?'}; {len(tcs)} TC row(s) cite it ({with_tests} with tests)"
    cache[rid] = s
    return s


def neighbours(g, r):
    """The graph around one hit, as a short string."""
    k = r["kind"]
    out = []
    if k in ("spec", "screen", "phasedoc", "brd", "ledger", "doc", "note", "report"):
        refs = [x[0] for x in g.q("SELECT ref FROM docids WHERE doc=? ORDER BY def DESC, ref", r["id"])]
        reqs = [x for x in refs if REQ_RE.fullmatch(x)]
        tcs = [x for x in refs if x.startswith("TC-")]
        eps = [x for x in refs if x.startswith("ep:")]
        decs = [x for x in refs if re.fullmatch(r"(D|F|AD|ADR)-\d+", x)]
        if reqs:
            out.append("; ".join(req_brief(g, x) for x in reqs[:2]) + (f" (+{len(reqs) - 2} FR)" if len(reqs) > 2 else ""))
        if tcs:
            out.append(f"{len(tcs)} TC ids")
        for e in eps[:2]:
            h = handlers_for(g, e)
            out.append(f"{e[3:]} → " + (h[0]["span"] or h[0]["handler"] if h else "no handler found"))
        if decs:
            out.append("cites " + ", ".join(decs[:4]))
    elif k == "symbol":
        sym = g.nodes("kind='symbol' AND file=? AND line=? AND name=?", r["file"], r["start"], r["title"])
        if sym:
            out.append(f"{len(callers_of(g, sym[0], maybe=False))} caller(s)")
            eps = endpoints_of_symbol(g, sym[0])
            if eps:
                out.append("serves " + ", ".join(e[3:] for e in eps[:3]))
    elif k == "route":
        h = handlers_for(g, f"ep:{r['title']}")
        if h and h[0]["span"]:
            out.append("handler " + h[0]["span"])
        decl = g.edges("rel='declares' AND dst=?", f"ep:{r['title']}")
        if decl:
            out.append(f"declared {decl[0]['file']}:{decl[0]['line']}")
    elif k == "test":
        ids = [x[0] for x in g.q("SELECT ref FROM docids WHERE doc=?", r["id"])]
        res = [f"{i} {results_for(g, i) or 'no result'}" for i in ids[:3]]
        if res:
            out.append("; ".join(res))
    elif k == "table":
        t = r["title"][6:]
        rd = len({x["src"] for x in g.edges("rel='reads' AND dst=?", f"table:{t}")})
        wr = len({x["src"] for x in g.edges("rel='writes' AND dst=?", f"table:{t}")})
        out.append(f"{rd} reader / {wr} writer symbol(s)")
    return " | ".join(out)


def exact_lines(g, kind, canon, raw):
    """Exact resolution of one ID/target named in the question → list of short strings."""
    if kind == "req":
        t = cmd_trace(g, argparse.Namespace(id=canon))
        if not t.get("defined_at") and not t.get("tc") and not t.get("spec_sections"):
            return [f"{canon}: not defined in docs/BRD.md and named by no spec"]
        if not t.get("defined_at"):     # e.g. an FR under a BRD "amendment" heading (the graph skips those sections)
            d = doc_rows(g, "kind='brd' AND id IN (SELECT doc FROM docids WHERE ref=? AND def=1) ORDER BY start LIMIT 1", canon)
            if d:
                t["defined_at"], t["text"] = span(d[0]), d[0]["summary"]
        tc = t.get("tc") or []
        with_tests = sum(1 for x in tc if x.get("tests"))
        res = {}
        for x in tc:
            res[x.get("result") or "no result"] = res.get(x.get("result") or "no result", 0) + 1
        lines = [f"{canon}{' [' + t['moscow'].upper() + ']' if t.get('moscow') else ''} defined {t.get('defined_at') or '?'} — {(t.get('text') or '')[:150]}",
                 f"  phases {', '.join(t.get('phases') or []) or '?'}; spec sections: "
                 + ", ".join(f"{s['where']}" for s in (t.get("spec_sections") or [])[:5])
                 + (f" (+{len(t['spec_sections']) - 5})" if len(t.get("spec_sections") or []) > 5 else ""),
                 f"  {len(tc)} TC rows (row-cited or in its spec sections), {with_tests} with tests; results " + ", ".join(f"{k} {v}" for k, v in sorted(res.items()))]
        eps = t.get("endpoints") or []
        if eps:
            lines.append("  endpoints: " + "; ".join(f"{e['endpoint']} → {', '.join(h for h in e['handlers'] if h) or 'no handler'}" for e in eps[:4])
                         + (f" (+{len(eps) - 4})" if len(eps) > 4 else ""))
        return lines
    if kind == "tc":
        t = cmd_trace(g, argparse.Namespace(id=canon))
        if not t.get("defined_in") and not t.get("tests"):
            return [f"{canon}: no spec row and no test names it"]
        d = t["defined_in"][0] if t.get("defined_in") else {}
        res = sorted({x.get("verdict") for x in t.get("results") or [] if x.get("verdict")})
        return [f"{canon} phase {d.get('phase', '?')} {d.get('priority', '?')} {d.get('tier') or ''} row {d.get('spec', '?')} ({d.get('section', '')[:60]})"
                + (f" [also phase {', '.join(str(x['phase']) for x in t['defined_in'][1:])}]" if len(t.get("defined_in") or []) > 1 else ""),
                f"  tests: " + (", ".join(x["at"] for x in t.get("tests", [])[:4]) or "none")
                + f"; results: {', '.join(res) or 'none'}; FRs: {', '.join(t.get('requirements') or []) or '?'}"]
    if kind == "ledger":
        rows = doc_rows(g, "id IN (SELECT doc FROM docids WHERE ref=? AND def=1) ORDER BY CASE kind WHEN 'ledger' THEN 0 "
                           "WHEN 'doc' THEN 1 ELSE 2 END, file, start", canon)
        if rows:
            return [f"{raw}: {span(r)} — {r['summary'][:200]}" for r in rows[:3]] + \
                   ([f"  (+{len(rows) - 3} more definitions)"] if len(rows) > 3 else [])
        rows = doc_rows(g, "id IN (SELECT doc FROM docids WHERE ref=?) ORDER BY file, start", canon)
        return [f"{raw}: no heading defines it; mentioned at " + ", ".join(span(r) for r in rows[:5]) if rows else f"{raw}: not found"]
    if kind == "ep":
        c = consumers_one(g, raw)
        hs = c.get("handlers") or []
        return [f"{c['endpoint']}: declared {', '.join(c.get('declared_in') or []) or 'in no contract'}; handler "
                + (", ".join(f"{h['handler'].split('#')[-1]} {h['span'] or h['route_at']}" for h in hs[:3]) or "none found"),
                f"  TC rows {len(c.get('tc_rows') or [])}; screens {', '.join(x['screen'] for x in c.get('screen_bindings') or []) or 'none'}; "
                f"frontend callers {len(c.get('frontend_callers') or [])}"]
    if kind == "table":
        c = consumers_one(g, f"table:{canon}")
        if not c.get("created_by") and not c.get("readers") and not c.get("writers"):
            return []
        return [f"table {canon}: created {', '.join(c['created_by'][:2]) or '?'}; altered by {len(c['altered_by'])} migration(s)",
                f"  readers {len(c['readers'])}: " + ", ".join(x[4:] for x in c["readers"][:6]) + (" …" if len(c["readers"]) > 6 else ""),
                f"  writers {len(c['writers'])}: " + ", ".join(x[4:] for x in c["writers"][:6]) + (" …" if len(c["writers"]) > 6 else "")]
    if kind == "file":
        f = canon.strip("./")
        hit = g.q("SELECT path, kind FROM files WHERE path=?", f) or g.q("SELECT path, kind FROM files WHERE path LIKE ? ORDER BY length(path) LIMIT 2", f"%/{f}")
        if not hit:
            return []
        f, fk = hit[0]
        syms = g.nodes("kind='symbol' AND file=? ORDER BY line", f)
        routes = [e["dst"][3:] for e in g.edges("rel='route' AND file=?", f)]
        imps = importers_of(g, f) if fk in ("code", "test") else []
        return [f"{f} ({fk}): {len(syms)} symbols" + (": " + ", ".join(f"{s['name']}:{s['line']}" for s in syms[:8]) if syms else "")
                + (f"; routes {', '.join(routes[:4])}" if routes else "") + (f"; {len(imps)} importer(s)" if fk in ("code", "test") else "")]
    if kind == "symbol":
        _k, ns = resolve_target(g, canon)
        ns = [n for n in ns if n.get("kind") == "symbol"]
        if not ns:
            return []
        out = []
        for s in ns[:3]:
            eps = endpoints_of_symbol(g, s)
            out.append(f"{s['name']} {s['file']}:{s['line']}-{s['end_line']} — {len(callers_of(g, s, maybe=False))} caller(s)"
                       + (f"; serves {', '.join(e[3:] for e in eps[:3])}" if eps else ""))
        if len(ns) > 3:
            out.append(f"  (+{len(ns) - 3} more definitions named {canon})")
        return out
    if kind == "phase":
        return status_phase_lines(g, canon, brief=True)
    return []


DOC_KIND_ORDER = {"brd": 0, "ledger": 0, "spec": 1, "screen": 1, "phasedoc": 2, "doc": 2, "route": 2, "table": 2,
                  "symbol": 3, "manifest": 3, "report": 4, "note": 4, "test": 5}


def fts_hits(g, terms, kinds, top, exclude=(), refs=()):
    """Rows that mention an ID the question names come first (definitions, then by term matches and kind), then
    bm25 text hits re-ranked by how many distinct question terms they contain."""
    cols = "d.id, d.file, d.kind, d.phase, d.start, d.end_, d.title, d.summary, d.body"
    names = ("id", "file", "kind", "phase", "start", "end_", "title", "summary", "body", "bm25")
    stems = [t[:max(4, len(t) - 3)] if len(t) > 5 else t for t in terms]
    pool = []
    if refs:
        qm = ",".join("?" * len(refs))
        rows = g.q(f"SELECT {cols}, max(x.def) FROM docids x JOIN docs d ON d.id = x.doc WHERE x.ref IN ({qm}) "
                   f"GROUP BY d.id LIMIT 3000", *refs)
        for r in rows:
            d = dict(zip(names, r))
            if kinds and d["kind"] not in kinds:
                continue
            hay = (d["title"] + " " + d["body"]).lower()
            pool.append((-(d["bm25"] or 0), -sum(1 for t in stems if t in hay), DOC_KIND_ORDER.get(d["kind"], 6),
                         d["file"], d["start"], d))
        pool.sort(key=lambda x: x[:5])
    if not terms or (pool and len(terms) <= 2):     # an ID question with a word or two: its own rows are the answer
        return pick_hits([x[-1] for x in pool], top, exclude)
    if g.fts5:
        match = " OR ".join('"' + t.replace('"', "") + '"' for t in terms)
        rows = g.q(f"SELECT {cols}, bm25(fts, 6.0, 1.0) AS s FROM fts JOIN docs d ON d.id = fts.rowid "
                   f"WHERE fts MATCH ? ORDER BY s LIMIT 400", match)
    else:                                           # no FTS5: LIKE + term count (slower, same output shape)
        like = " OR ".join(["(d.title LIKE ? OR d.body LIKE ?)"] * len(terms))
        args = [x for t in terms for x in (f"%{t}%", f"%{t}%")]
        rows = [r + (0.0,) for r in g.q(f"SELECT {cols} FROM docs d WHERE {like} LIMIT 4000", *args)]
    scored = []
    for r in rows:
        d = dict(zip(names, r))
        if kinds and d["kind"] not in kinds:
            continue
        hay = (d["title"] + " " + d["body"]).lower()
        hay_t = d["title"].lower()
        matched = sum(1 for t in stems if t in hay)
        in_title = sum(1 for t in stems if t in hay_t)
        scored.append((-matched, -in_title, d["bm25"], d["file"], d["start"], d))
    scored.sort(key=lambda x: x[:5])
    ref_cap = max(1, (top + 1) // 2) if scored else top      # leave room for text hits when the question has words
    first = pick_hits([x[-1] for x in pool], ref_cap, exclude)
    return first + pick_hits([x[-1] for x in scored], top - len(first), exclude, seed=first)


def pick_hits(cands, top, exclude=(), seed=None):
    out, per_file = list(seed or []), {}
    for o in out:
        per_file[o["file"]] = per_file.get(o["file"], 0) + 1
    base = len(out)
    for d in cands:
        if (d["file"], d["start"]) in exclude:
            continue
        if any(o["file"] == d["file"] and not (d["end_"] < o["start"] or d["start"] > o["end_"]) for o in out):
            continue                                # dedup overlapping spans of one file
        if per_file.get(d["file"], 0) >= 2:
            continue
        per_file[d["file"]] = per_file.get(d["file"], 0) + 1
        out.append(d)
        if len(out) - base >= top:
            break
    return out[base:]


def cmd_find(g, a):
    q = " ".join(a.question).strip()
    if ";" in q:                                           # several searches in one call
        out = {}
        for x in [x.strip() for x in q.split(";") if x.strip()][:8]:
            r = cmd_find(g, argparse.Namespace(**{**vars(a), "question": [x], "top": min(a.top, 5)}))
            out[f"find {x}"] = (r.get("exact") or []) + (r.get("hits") or [])
        return out or {"_line": "sdlc-graph find: nothing between the semicolons", "_rc": 2}
    if not q:
        return {"_line": "sdlc-graph find: give a question, IDs, an endpoint, a file or a symbol", "_rc": 2}
    refs = query_refs(q)
    exact, used = [], []
    for (k, c, raw) in refs[:8]:
        lines = exact_lines(g, k, c, raw)
        if lines:
            exact += lines
            used.append(raw if k != "phase" else f"phase {c}")
    kinds = set()
    for k in (a.kind or "").split(","):
        k = k.strip()
        if k:
            kinds |= QKIND_ALIASES.get(k, {k})
    terms = query_terms(q, refs)
    keys = []
    for (k, c, raw) in refs:
        keys.append({"table": f"table:{c}", "symbol": f"sym:{str(c).lower()}"}.get(k, c) if k != "phase" else None)
    hits = fts_hits(g, terms, kinds, a.top, refs=[k for k in keys if k])
    out = {"find": q, "resolved": used or "none", "terms": " ".join(terms) or "none"}
    if exact:
        out["exact"] = exact
    out["hits"] = [f"[{h['kind']}{' p' + str(h['phase']) if h['phase'] is not None else ''}] {span(h)} — {h['summary'][:170]}"
                   + (f" || {nb}" if (nb := neighbours(g, h)) else "") for h in hits] or ["no text hits"]
    out["next"] = ("open ONLY these spans (Read with offset/limit); drill in with `trace <FR|TC>`, `consumers <target>`, "
                   "`impact <file|symbol>`, `status --phase N`. Nothing relevant here → explore normally.")
    return out


def phase_list(g):
    ps = set(g.phases())
    for d in ("docs/design/phases", "agent_state/phases"):
        p = os.path.join(g.root, d)
        if os.path.isdir(p):
            ps |= {int(x) for x in os.listdir(p) if x.isdigit()}
    return sorted(ps)


def phase_gate_state(g, p):
    gate = g.nodes("kind='phase_gate' AND phase=?", p)
    man = g.nodes("kind='manifest' AND phase=?", p)
    m = man[0] if man else {}
    if gate:
        return "PASSED (gate.passed)", m
    if m.get("gate_passed") is True:
        return "PASSED (manifest)", m
    if m.get("gate_state"):
        return m["gate_state"], m
    return ("not gated" if man else "no manifest"), m


def phase_title(g, p, m):
    n = g.nodes("kind='phase' AND phase=?", p)
    return (n[0]["name"] if n else m.get("goal") or "")[:80]


def status_phase_lines(g, p, brief=False):
    state, m = phase_gate_state(g, p)
    rs = roster_summary(g, p)
    has_specs = bool(g.q("SELECT 1 FROM nodes WHERE kind='tc' AND phase=? LIMIT 1", p))
    tcs = ""
    inv = None
    if has_specs:
        res = discover_results(g, p)
        inv = tc_inventory(g, p, results=res or None)
        tcs = (f"TC (graph gate view) {inv['passed']}/{inv['total']} HIGH+MEDIUM covered ({inv['mode']} mode), missing {len(inv['missing'])}, "
               f"failing {len(inv['failing'])}, D-002 warnings {inv['warning_count']}")
    roster = (f"roster {len(rs['required']) - len(rs['missing'])}/{len(rs['required'])} completed" if rs["roster_present"]
              else "no roster.json")
    plan = g.nodes("kind='phase' AND phase=?", p)
    head = (f"phase {p}" + (f" — {phase_title(g, p, m)}" if phase_title(g, p, m) else "") + f": gate {state}" + (f" (manifest status {m['status']})" if m.get("status") else "")
            + f"; {roster}" + (f"; {tcs}" if tcs else "; no TC rows") + (f"; plan {plan[0]['file']}" if plan else ""))
    if brief:
        return [head]
    lines = [head]
    if rs["missing"]:
        lines.append("  roster missing: " + ", ".join(rs["missing"][:12]) + (" …" if len(rs["missing"]) > 12 else ""))
    if rs["dangling_failed"]:
        lines.append("  failed, never re-completed: " + ", ".join(rs["dangling_failed"][:8]))
    if inv:
        if inv["missing"]:
            lines.append("  uncovered HIGH/MEDIUM: " + ", ".join(inv["missing"][:10]) + (f" (+{len(inv['missing']) - 10})" if len(inv["missing"]) > 10 else ""))
        if inv["failing"]:
            lines.append("  failing: " + ", ".join(inv["failing"][:10]))
        for w in inv["warnings"]:
            lines.append(f"  warning [{w['check']}] {w['count']}: {w['what']}")
    ev = evidence_summary(g, p)
    blk = [f"{r['file']} BLOCKING:{r['blocking']}" for r in ev["reconcilers"] if r["blocking"]]
    blk += [f"{s['file']} verdict {s['verdict']}" for s in ev["sidecars"] if s["verdict"] not in ("PASS", None)]
    if blk:
        lines.append("  blocking findings: " + "; ".join(blk[:8]) + (f" (+{len(blk) - 8})" if len(blk) > 8 else ""))
    if m.get("gate_state") and not g.nodes("kind='phase_gate' AND phase=?", p):
        r = doc_rows(g, "kind='manifest' AND phase=?", p)
        if r:
            lines.append(f"  manifest: {span(r[0])} — {r[0]['summary'][:200]}")
    return lines


def last_deploy(root):
    out = []
    p = os.path.join(root, "agent_state", "deploy", "last-deploy-status.json")
    if os.path.exists(p):
        try:
            j = json.load(open(p))
            out.append("last deploy: " + ", ".join(f"{k}={j[k]}" for k in ("target", "env", "status", "verdict", "healthy", "sha", "image", "ts", "at")
                                                    if k in j and isinstance(j[k], (str, int, bool)))[:300])
        except (OSError, ValueError):
            out.append("last deploy: agent_state/deploy/last-deploy-status.json unreadable")
    d = os.path.join(root, "agent_state", "deploy")
    if os.path.isdir(d):
        for env in sorted(os.listdir(d)):
            h = os.path.join(d, env, "history.jsonl")
            if os.path.isfile(h):
                ls = [l for l in open(h, errors="replace").read().splitlines() if l.strip()]
                if ls:
                    out.append(f"{env} deploys: {len(ls)}; last {ls[-1][:200]}")
    return out or ["no deploy record (agent_state/deploy/)"]


def cmd_status(g, a):
    if a.phase is not None:
        p = int(a.phase)
        return {"status": f"phase {p}", "phase": status_phase_lines(g, p), "deploy": last_deploy(g.root),
                "next": "spans: `find \"phase N <topic>\"`; TC rows: `tc --phase N --status missing`; gate detail: `gate --phase N --summary`"}
    phases = phase_list(g)
    rows, current = [], None
    for p in phases:
        state, _m = phase_gate_state(g, p)
        planned = bool(g.nodes("kind='phase' AND phase=?", p)) or bool(_m)
        if current is None and planned and not state.startswith("PASSED") and state not in ("NOT_APPLICABLE",) \
                and (_m.get("status") or "").upper() not in ("CLOSED", "CLOSED_AS_WORKSTREAM", "STUB", "CANCELLED"):
            current = p
        rows += status_phase_lines(g, p, brief=True)
    decs = {r[0] for r in g.q("SELECT DISTINCT x.ref FROM docids x JOIN docs d ON d.id = x.doc "
                              "WHERE d.kind='ledger' AND x.def=1 AND x.ref LIKE 'D-%'")}
    facts = {r[0] for r in g.q("SELECT DISTINCT x.ref FROM docids x JOIN docs d ON d.id = x.doc "
                               "WHERE d.kind='ledger' AND x.def=1 AND x.ref LIKE 'F-%'")}
    head = (g.meta("head") or "")[:10]
    return {"status": f"{os.path.basename(g.root)} @ {head} (graph built {g.meta('built_at')})",
            "current_phase": current if current is not None else "all gated",
            "phases": rows,
            "ledger": f"{len(decs)} decision heading(s) (D-n) and {len(facts)} fact heading(s) (F-n) in docs/DECISIONS.md / "
                      "docs/PROJECT_FACTS.md — `find D-n` resolves one",
            "deploy": last_deploy(g.root),
            "next": "`status --phase N` for missing roster agents, uncovered TC IDs, warnings and blocking findings"}


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# Budgeted output
# ═══════════════════════════════════════════════════════════════════════════════════════════════
def cap_lists(obj, limit, top=True):
    """--limit rows per list; a role's reading list (PROTECTED_KEYS) is never cut by --limit."""
    if isinstance(obj, dict):
        return {k: (v if top and k in PROTECTED_KEYS else cap_lists(v, limit, False)) for k, v in obj.items()}
    if isinstance(obj, list):
        if limit and len(obj) > limit:
            return [cap_lists(x, limit, False) for x in obj[:limit]] + [f"… +{len(obj) - limit} more (raise --limit)"]
        return [cap_lists(x, limit, False) for x in obj]
    return obj


def fit(obj, max_chars, fmt):
    """Halve the longest list until the rendering fits; deterministic, keeps the head of each list. Lists under a
    top-level PROTECTED_KEYS key (a role's reading list) are cut only when nothing else is left to cut."""
    s = fmt(obj)
    guard = 0
    protect = True
    while len(s) > max_chars and guard < 200:
        guard += 1
        best, best_len, best_path = None, 0, None

        def walk(o, path):
            nonlocal best, best_len, best_path
            if protect and len(path) == 1 and path[0] in PROTECTED_KEYS:
                return
            if isinstance(o, list) and len(o) > 1:
                ln = len(json.dumps(o))
                if ln > best_len:
                    best, best_len, best_path = o, ln, path
            if isinstance(o, dict):
                for k, v in o.items():
                    walk(v, path + [k])
            elif isinstance(o, list):
                for i, v in enumerate(o):
                    walk(v, path + [i])
        walk(obj, [])
        if best is None and protect:
            protect = False
            continue
        if best is None:
            break
        real = [x for x in best if not (isinstance(x, str) and x.startswith("… +"))]
        extra = sum(int(re.match(r"… \+(\d+)", x).group(1)) for x in best if isinstance(x, str) and re.match(r"… \+(\d+)", x))
        keep = max(1, min(len(real) - 1, int(len(real) * 0.8)))
        cut = len(real) - keep + extra
        best[:] = real[:keep] + [f"… +{cut} more (output capped at --max-tokens; narrow the query or raise it)"]
        s = fmt(obj)
    if len(s) > max_chars:
        s = s[:max_chars] + "\n… (truncated)"
    return s


def render(obj, ind=0):
    """Compact, line-oriented rendering: scalars and short values inline, one compact JSON per list item."""
    pad = "  " * ind
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            js = json.dumps(v, separators=(",", ":"), ensure_ascii=False)
            if not isinstance(v, (dict, list)) or len(js) <= 110 or not v or \
                    (isinstance(v, list) and all(isinstance(x, (str, int, float)) and len(str(x)) <= 40 for x in v)):
                out.append(f"{pad}{k}: {js}")
            else:
                out.append(f"{pad}{k}:")
                out.append(render(v, ind + 1))
    elif isinstance(obj, list):
        for v in obj:
            out.append(f"{pad}- " + (v if isinstance(v, str) else json.dumps(v, separators=(",", ":"), ensure_ascii=False)))
    else:
        out.append(pad + json.dumps(obj, ensure_ascii=False))
    return "\n".join(out)


def emit(obj, a):
    if not a.full:
        obj = cap_lists(obj, a.limit)
    fmt = (lambda o: json.dumps(o, separators=(",", ":"), ensure_ascii=False)) if a.json else render
    if a.full:
        print(fmt(obj))
    else:
        print(fit(obj, a.max_tokens * 4, fmt))


def default_root():
    """The checkout a command is about. A developer in its own git worktree means its own code, also when CLAUDE_PROJECT_DIR names the
    main checkout; each worktree has its own index."""
    top = d = os.getcwd()
    while True:
        if os.path.isfile(os.path.join(d, ".git")):         # a file, not a folder: a linked worktree (or a submodule)
            try:
                with open(os.path.join(d, ".git")) as f:
                    linked = re.search(r"[/\\]worktrees[/\\][^/\\]+\s*$", f.read())
            except OSError:
                linked = None
            if linked:
                return d
        if os.path.exists(os.path.join(d, ".git")) or os.path.dirname(d) == d:
            break
        d = os.path.dirname(d)
    return os.environ.get("CLAUDE_PROJECT_DIR") or top


def main(argv=None):
    def common(p, top):
        d = (lambda v: v) if top else (lambda v: argparse.SUPPRESS)      # options work before OR after the command
        p.add_argument("--root", default=d(default_root()))
        p.add_argument("--graph-dir", default=d(None), help="where graph.sqlite/graph.jsonl live (default <root>/agent_state/graph)")
        p.add_argument("--json", action="store_true", default=d(False), help="compact JSON instead of the line format")
        p.add_argument("--max-tokens", type=int, default=d(None), help="output budget in tokens (~4 chars each; default 2000, context 5000)")
        p.add_argument("--limit", type=int, default=d(60), help="max rows per list (default 60)")
        p.add_argument("--full", action="store_true", default=d(False), help="no caps")
        p.add_argument("--no-refresh", action="store_true", default=d(False), help="skip the incremental refresh before a query")

    ap = argparse.ArgumentParser(prog="sdlc-graph.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common(ap, True)
    sp = ap.add_subparsers(dest="cmd", required=True)

    def sub(name):
        p = sp.add_parser(name)
        common(p, False)
        return p
    b = sub("build"); b.add_argument("--incremental", action="store_true")
    sub("stats")
    t = sub("tc"); t.add_argument("--phase", required=True); t.add_argument("--tier"); t.add_argument("--priority")
    t.add_argument("--status", choices=["todo", "done", "missing", "failing", "all"]); t.add_argument("--results", nargs="*")
    t.add_argument("--source", action="store_true", help="source mode: ignore runner sidecars (a non-skipped test NAMED with the ID)")
    t.add_argument("--diff-base", help="also run the test-weakening check since SHA")
    t.add_argument("--spec-only", action="store_true", help="write {id: priority} (incl. range-defined IDs) to --out")
    t.add_argument("--out", help="write the full inventory JSON (tc-inventory.py's shape) here; exit 1 unless PASS")
    c = sub("context"); c.add_argument("--agent", required=True); c.add_argument("--phase", required=True)
    c = sub("split"); c.add_argument("--phase", required=True); c.add_argument("--tokens", default="80000", help="most spec text per group")
    c = sub("brief"); c.add_argument("--agents", required=True, help="comma-separated roles"); c.add_argument("--phase", required=True)
    c.add_argument("--focus", default="", help="the agent's task text: spec files and requirement IDs named in it get full text, the rest a map")
    d = sub("diff-context"); d.add_argument("--base"); d.add_argument("--phase")
    i = sub("impact"); i.add_argument("target")
    i = sub("flow"); i.add_argument("target")
    cs = sub("consumers"); cs.add_argument("target", nargs="?"); cs.add_argument("--changed-since")
    tr = sub("trace"); tr.add_argument("id")
    o = sub("orphans"); o.add_argument("--phase")
    u = sub("unlocked"); u.add_argument("--phase", required=True)
    gt = sub("gate"); gt.add_argument("--phase", required=True); gt.add_argument("--summary", action="store_true")
    gt.add_argument("--tc-only", action="store_true"); gt.add_argument("--results", nargs="*"); gt.add_argument("--diff-base")
    gt.add_argument("--out")
    r = sub("repomap"); r.add_argument("--focus")
    wn = sub("warnings"); wn.add_argument("--phase")
    po = sub("policy"); pm = po.add_mutually_exclusive_group()
    pm.add_argument("--strict", action="store_true", help="enforce all four D-002 checks")
    pm.add_argument("--warn", action="store_true", help="all four back to warnings")
    po.add_argument("--strict-check", action="append", choices=sorted(TC_GATE_CHECKS), help="enforce one check (repeatable)")
    po.add_argument("--warn-check", action="append", choices=sorted(TC_GATE_CHECKS), help="one check back to a warning")
    fd = sp.add_parser("find", aliases=["ask"]); common(fd, False)
    fd.add_argument("question", nargs="*"); fd.add_argument("--kind", help="docs,code,tests,reports or a row kind (spec, brd, symbol…)")
    fd.add_argument("--top", type=int, default=8, help="text hits to show (default 8)")
    st_ = sub("status"); st_.add_argument("--phase")
    it = sub("interactive"); it.add_argument("state", nargs="?", choices=["on", "off"])
    ix = sub("index"); ix.add_argument("state", nargs="?", choices=["on", "off", "auto"])
    a = ap.parse_args(argv)
    if a.cmd == "ask":
        a.cmd = "find"
    if a.max_tokens is None:
        a.max_tokens = {"context": 5000, "diff-context": 4000, "find": 1500}.get(a.cmd, 2000)
    if not os.path.isdir(a.root):
        print(f"sdlc-graph: no such root {a.root}", file=sys.stderr)
        return 3
    if a.cmd in ("interactive", "index"):       # no graph needed
        res = {"interactive": cmd_interactive, "index": cmd_index}[a.cmd](os.path.abspath(a.root), a)
        print(res["_line"], file=sys.stdout if res["_rc"] == 0 else sys.stderr)
        return res["_rc"]
    if a.cmd in INDEX_OFF_CMDS and not index_policy(os.path.abspath(a.root))[1]:
        print("GRAPH UNAVAILABLE: the index is switched off for this project. Read the documents and search the code directly; don't try "
              "other index commands. This is a setting, not a fault: no need to report it.")
        return INTERACTIVE_RC
    if a.cmd in INTERACTIVE_CMDS:              # checked before the graph is opened: a disabled project pays nothing
        on, src = interactive_policy(os.path.abspath(a.root))
        if not on and (a.cmd == "status" or not src.startswith("default")):      # find: only an explicit "off" stops it
            print(f"interactive graph disabled ({src}) — explore normally")
            return INTERACTIVE_RC
    if a.cmd == "policy":                       # no graph needed
        res = cmd_policy(os.path.abspath(a.root), a)
        if "_line" in res:
            print(res["_line"], file=sys.stderr)
            return res["_rc"]
        emit(res, a)
        return 2 if res.get("error") else 0
    try:
        g = Graph(a.root, a.graph_dir)
        if a.cmd == "build":
            st = g.build(incremental=a.incremental)
            print(json.dumps({**st, "graph": g.path, "nodes": g.q("SELECT count(*) FROM nodes")[0][0],
                              "edges": g.q("SELECT count(*) FROM edges")[0][0]}))
            return 0
        if a.cmd == "gate":
            g.build(incremental=False)          # the gate always reads a full rebuild
        elif not a.no_refresh:
            g.build(incremental=True, export=False)
    except (sqlite3.Error, OSError) as e:
        print(f"sdlc-graph: GRAPH UNAVAILABLE ({e}) — fall back to the pre-graph procedure and say so", file=sys.stderr)
        return 4
    fn = {"stats": cmd_stats, "tc": cmd_tc, "context": cmd_context, "brief": cmd_brief, "split": cmd_split, "diff-context": cmd_diff_context, "impact": cmd_impact, "flow": cmd_flow,
          "consumers": cmd_consumers, "trace": cmd_trace, "orphans": cmd_orphans, "unlocked": cmd_unlocked,
          "gate": cmd_gate, "repomap": cmd_repomap, "warnings": cmd_warnings, "find": cmd_find, "status": cmd_status}[a.cmd]
    if a.cmd in ("tc", "gate") and a.diff_base is not None and not a.diff_base.strip():
        print("sdlc-graph: --diff-base is empty (agent_state/phases/N/base_sha missing?) — the weakening check needs "
              "the commit the phase started from; leave the flag out only for a source-mode inventory", file=sys.stderr)
        return 2
    res = fn(g, a)
    if isinstance(res, dict) and "_line" in res:
        print(res["_line"])
        return res.get("_rc", 0)
    if a.cmd == "gate":
        if a.summary or a.tc_only:
            tc = res["tc"]
            print(f"sdlc-graph gate phase {res['phase']}: {res['verdict']} — TC {tc['verdict']} {tc['passed']}/{tc['total']} "
                  f"HIGH+MEDIUM ({tc['mode']} mode, {len(tc['results'])} sidecar(s)); missing {len(tc['missing'])}, "
                  f"failing {len(tc['failing'])}, range-expanded IDs {len(tc['graph']['range_expanded_ids'])}; "
                  f"warnings {tc['warning_count']} (D-002 warn: {', '.join(tc['policy']['warn_checks']) or 'none'}; "
                  f"policy from {tc['policy']['source']}); detail {res['detail']}")
            budget = a.max_tokens * 4
            for w in res["warnings"]:             # warnings first, one line per check, so they are never cut
                s = "WARNING: " + w
                if not a.full and len(s) > 600:
                    s = s[:560] + " … (see " + res["detail"] + ")"
                print(s)
            used = 0                              # the budget is for BLOCKING lines; warnings are <= 4 short lines
            for k, line in enumerate(res["blocking"]):
                s = "BLOCKING: " + line
                if not a.full and used + len(s) > budget:
                    print(f"BLOCKING: … +{len(res['blocking']) - k} more (see {res['detail']})")
                    break
                print(s)
                used += len(s)
            if not a.tc_only and "roster" in res:
                rs = res["roster"]
                print(f"roster: {len(rs['required']) - len(rs['missing'])}/{len(rs['required'])} required agents completed; "
                      f"evidence sidecars: {len(res['evidence']['sidecars'])}, stale "
                      f"{sum(1 for s in res['evidence']['sidecars'] if s['stale'])} (verify-gate.sh is authoritative for roster/evidence)")
        else:
            view = {k: v for k, v in res.items() if k != "tc"}
            view["tc"] = {k: res["tc"][k] for k in ("verdict", "passed", "total", "mode", "missing", "failing",
                                                   "duplicate_ids", "duplicate_in_phase", "graph")}
            emit(view, a)
        return 0 if res["verdict"] == "PASS" else 1
    emit(res, a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
