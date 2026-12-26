#!/usr/bin/env python3
"""direct-track.py: the deterministic half of the Direct track (/direct): small, low-risk phases.

  start  --phase N --answers JSON --why TEXT   decide the track; writes track.json, roster.json, base_sha
  verify --phase N                             re-run every test command, check each requirement has a passing test,
                                               and scan for secrets, insecure code and vulnerable packages
  allow  --phase N                             gate check: is this phase still allowed on the Direct track?

Direct replaces the full review floor with one reviewer, so the permission is not the model's to give:
`allow` scans what the phase actually changed and refuses sign-in, secrets, stored or customer data,
payments, database, infrastructure or CI changes, very large phases, and a review of older code.
Exit codes: 0 ok, 2 refused or failed, 3 usage or missing input.
"""
import argparse, concurrent.futures as cf, datetime, glob, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
QUESTIONS = {
    "sign_in": "sign-in, sessions, roles or permissions",
    "secrets": "passwords, tokens, keys or other secrets",
    "customer_data": "data about people or customers, or more than one tenant",
    "payments": "payments or billing",
    "database": "a database, or a change to stored data other programs rely on",
    "infrastructure": "cloud, cluster, CI or production changes",
    "public_contract": "a change to an API, event or file format others already use",
    "unclear_scope": "requirements too unclear to test without asking the owner",
}
ROSTER = ["phase_builder", "phase_reviewer", "direct_verify"]
AREAS = ["correctness", "security", "structure", "tests", "dependencies"]
MAX_LINES = 3000
EXCLUDE = [":(exclude)agent_state", ":(exclude)docs", ":(exclude).claude", ":(exclude)deploy/k8s/overlays"]
SKIP = re.compile(r"(^|/)(requirements|node_modules|dist|vendor)/|(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|go\.sum|poetry\.lock|uv\.lock|Cargo\.lock)$|\.(md|png|jpe?g|svg|ico|woff2?)$")
TESTS = re.compile(r"(^|/)(tests?|e2e|__tests__|fixtures|testdata)/|[._](test|spec)\.[a-z]+$|_test\.(go|py)$|(^|/)(test_|conftest)[^/]*\.py$")
RISK_PATHS = [
    (re.compile(r"(^|/)migrations?/|\.sql$|schema\.prisma$", re.I), "database change"),
    (re.compile(r"(^|/)(k8s|helm|charts|terraform)/|\.tf$|(^|/)deploy/", re.I), "infrastructure change"),
    (re.compile(r"^\.github/workflows/|^\.gitlab-ci|(^|/)Jenkinsfile$"), "CI change"),
]
RISK_TEXT = [
    (re.compile(r"passw(or)?d|bcrypt|argon2|jsonwebtoken|\bjwt\b|\boauth2?\b|\bopenid\b|\bsaml\b|\bcsrf\b|set-cookie|"
                r"session_?(id|token|secret)|(access|refresh|auth|bearer)_?token", re.I), "sign-in or session code"),
    (re.compile(r"api_?key|client_?secret|private_?key|secret_?key", re.I), "secrets"),
    (re.compile(r"tenant_?id|\bssn\b|date_?of_?birth", re.I), "customer or tenant data"),
    (re.compile(r"\bstripe\b|braintree|paypal|credit_?card|card_?number|\bcvv\b|\biban\b", re.I), "payments"),
    (re.compile(r"\b(create|alter|drop)\s+table\b|database/sql|\bpgx\b|psycopg|sqlalchemy|mongoose|typeorm|\bprisma\b|"
                r"\bknex\b|\bsqlite3?\b|\bredis\b|\bmongodb\b", re.I), "database access"),
]


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def git(*args):
    return sh("git", *args).stdout.strip()


def pdir(n):
    return f"agent_state/phases/{n}"


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def dump(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def code_sha():
    return git("log", "-1", "--format=%H", "--", ".", *EXCLUDE)


def start(a):
    try:
        answers = json.loads(a.answers)
        assert isinstance(answers, dict)
    except (ValueError, AssertionError):
        print("start: --answers must be a JSON object with: " + ", ".join(QUESTIONS), file=sys.stderr)
        return 3
    missing = [k for k in QUESTIONS if not isinstance(answers.get(k), bool)]
    if missing:
        for k in missing:
            print(f"start: answer {k} true or false: does the phase involve {QUESTIONS[k]}?", file=sys.stderr)
        return 3
    base = git("rev-parse", "HEAD")
    if not base:
        print("start: commit the starting point first", file=sys.stderr)
        return 3
    risks = [QUESTIONS[k] for k in QUESTIONS if answers[k]]
    track = "full" if risks else "direct"
    dump(f"{pdir(a.phase)}/track.json", {"phase": a.phase, "track": track, "answers": answers, "why": a.why, "ts": now()})
    if risks:
        print("TRACK: full. The phase involves " + "; ".join(risks))
        return 2
    dump(f"{pdir(a.phase)}/roster.json", {"phase": a.phase, "generated": now(), "required": ROSTER})
    sha = f"{pdir(a.phase)}/base_sha"
    if not os.path.exists(sha):   # a restart must not hide the work already done from `allow`
        with open(sha, "w", encoding="utf-8") as f:
            f.write(base + "\n")
    print(f"TRACK: direct. Roster: {', '.join(ROSTER)}")
    return 0


def risks_in_diff(base):
    out, lines = [], 0
    for row in git("diff", "--numstat", "--no-renames", f"{base}..HEAD", "--", ".", *EXCLUDE).splitlines():
        added, _, path = row.split("\t", 2)
        for rx, what in RISK_PATHS:
            if rx.search(path):
                out.append(f"{what}: {path}")
        if SKIP.search(path) or TESTS.search(path):
            continue
        lines += int(added) if added.isdigit() else 0
        # the file as committed, not only the added lines: editing around risky code is risky too
        for i, text in enumerate(sh("git", "show", f"HEAD:{path}").stdout.splitlines(), 1):
            hit = next((what for rx, what in RISK_TEXT if rx.search(text)), None)
            if hit:
                out.append(f"{hit}: {path}:{i}")
                break
    if lines > MAX_LINES:
        out.append(f"{lines} added source lines (limit {MAX_LINES}): split the phase or use the full track")
    return out


def allow(a):
    d, bad = pdir(a.phase), []
    t = load(f"{d}/track.json") or {}
    if t.get("track") != "direct":
        bad.append("track.json does not say direct (run direct-track.py start)")
    if any(t.get("answers", {}).get(k) is not False for k in QUESTIONS):
        bad.append("track.json does not answer every risk question with false")
    base = open(f"{d}/base_sha").read().strip() if os.path.exists(f"{d}/base_sha") else ""
    if not base or sh("git", "cat-file", "-e", base + "^{commit}").returncode:
        bad.append("base_sha is missing or unknown: can't tell what the phase changed")
    else:
        bad += risks_in_diff(base)
    r = load(f"{d}/reports/phase_review.json")
    if not r:
        bad.append("reports/phase_review.json is missing: the phase has no review")
    else:
        if r.get("reviewed_sha") != code_sha():
            bad.append(f"the review covers {str(r.get('reviewed_sha'))[:12]}, the code is now {code_sha()[:12]}: review the later changes")
        gap = [x for x in AREAS if x not in (r.get("covered") or [])]
        if gap:
            bad.append("the review does not cover: " + ", ".join(gap))
        if not isinstance(r.get("findings"), list):
            bad.append("the review has no findings list (an empty list is fine)")
    for b in bad:
        print(f"BLOCKING: direct track: {b}")
    if not bad:
        print("direct track allowed: no risk found in the changes, and the review covers the current code")
    return 2 if bad else 0


ROW = re.compile(r"^\|\s*((?:N?FR)-[A-Z0-9-]*\d+)\s*\|\s*(\d+)\s*\|\s*(test|manual)\s*\|\s*(.*?)\s*\|", re.I)


def requirements(phase):
    rows = {}
    try:
        for line in open("docs/BRD.md", encoding="utf-8"):
            m = ROW.match(line)
            if m and int(m.group(2)) <= phase:
                rows[m.group(1).upper()] = (m.group(3).lower(), m.group(4))
    except OSError:
        pass
    return rows


AUDITS = [("package-lock.json", "npm audit --audit-level=high"), ("pnpm-lock.yaml", "pnpm audit --audit-level=high"),
          ("yarn.lock", "yarn npm audit --severity high"), ("go.sum", "govulncheck ./..."), ("Cargo.lock", "cargo audit"),
          ("requirements.txt", "pip-audit -r requirements.txt"), ("uv.lock", "pip-audit"), ("poetry.lock", "pip-audit")]


def scans(d, base):
    """Fixed commands (never read from a document). A tool that is missing or can't run fails: no scan is not a clean scan."""
    out = {"scan:secrets": f'gitleaks git --no-banner --redact --report-format json --report-path "{d}/reports/gitleaks.json" --log-opts="{base}..HEAD" .'}
    rules = "--config .semgrep" if os.path.isdir(".semgrep") else "--config p/owasp-top-ten --config p/secrets"
    out["scan:code"] = (f"git diff -z --name-only --diff-filter=d {base}..HEAD -- . {' '.join(repr(x) for x in EXCLUDE)} | "
                        f'xargs -0 semgrep scan {rules} --severity ERROR --error --metrics=off --disable-version-check --json --output "{d}/reports/sast_semgrep.json"')
    out.update({f"scan:packages:{f}": c for f, c in AUDITS if os.path.exists(f)})
    return out


def verify(a):
    d = pdir(a.phase)
    cfg = load("agent_state/config/verify-commands.json")
    if not cfg:
        print("verify: agent_state/config/verify-commands.json is missing (commands-table.py writes it)", file=sys.stderr)
        return 3
    cmds, limit = dict(cfg.get("commands", {})), int(cfg.get("timeout_seconds", 900))
    base = open(f"{d}/base_sha").read().strip() if os.path.exists(f"{d}/base_sha") else ""
    if not re.fullmatch(r"[0-9a-f]{40}", base):
        print(f"verify: {d}/base_sha is missing (direct-track.py start writes it)", file=sys.stderr)
        return 3
    os.makedirs(f"{d}/reports", exist_ok=True)
    checks = scans(d, base)
    cmds.update(checks)
    shutil.rmtree(f"{d}/junit", ignore_errors=True)
    os.makedirs(f"{d}/junit", exist_ok=True)
    env = dict(os.environ, PHASE=str(a.phase))
    done = {}

    def run(key):
        t0, log = time.time(), f"{d}/junit/{key.replace(':', '-')}.log"
        with open(log, "w", encoding="utf-8") as f:
            try:
                rc = subprocess.run(["bash", "-o", "pipefail", "-c", cmds[key]], stdout=f, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env=env, timeout=limit).returncode
            except subprocess.TimeoutExpired:
                rc = 124
        done[key] = rc
        print(f"  {'ok  ' if rc == 0 else 'FAIL'} {key} ({time.time() - t0:.0f}s)")
        if rc:
            print("".join("      | " + x for x in open(log, encoding="utf-8", errors="replace").readlines()[-15:]))

    # build first (the browser tests use it), then what can share the machine, then browser tests alone:
    # they measure time and use one port
    for group in (["build"], ["typecheck", "lint", "test:unit", "test:ui", "test:integration", *checks], ["test:e2e", "test:mobile"]):
        with cf.ThreadPoolExecutor() as ex:
            list(ex.map(run, [k for k in group if cmds.get(k)]))
        if done.get("build"):
            break
    xml = sorted(glob.glob(f"{d}/junit/**/*.xml", recursive=True))
    side = f"{d}/reports/direct_verify.json"
    problems = [f"{k} exited {rc}" for k, rc in done.items() if rc]
    if not any(k.startswith("test:") for k in done):
        problems.append("no test command ran")
    if xml:
        r = sh(sys.executable, os.path.join(HERE, "junit-to-sidecar.py"), "--tier", "all", "--command", "direct-track.py verify",
               "--exit-code", str(1 if problems else 0), "--out", side, *xml)
        if r.returncode and not os.path.exists(side):
            problems.append("junit-to-sidecar.py: " + (r.stderr.strip() or r.stdout.strip())[-300:])
    else:
        problems.append(f"no JUnit XML in {d}/junit: the test commands must write it there")
    data = load(side) or {"schema": "sdlc.test-results/v1", "tier": "all", "total": 0, "passed": 0, "failed": 0, "cases": []}
    if data.get("verdict") not in ("PASS", None) and not problems:
        problems.append(f"{data.get('failed', 0)} failed, {data.get('flaky', 0)} flaky of {data.get('total', 0)} tests")
    names = [c.get("name", "") for c in data.get("cases", []) if c.get("verdict") == "PASS"]
    reqs = requirements(a.phase)
    if not reqs:
        problems.append("docs/BRD.md has no rows like '| FR-101 | 1 | test | ... |'")
    untested = [k for k, (how, _) in reqs.items() if how == "test"
                and not any(re.search(re.escape(k) + r"(?!\d)", n, re.I) for n in names)]
    problems += [f"{k} has no passing test named with it: {reqs[k][1][:80]}" for k in untested]
    manual = [k for k, (how, _) in reqs.items() if how == "manual"]
    data.update(verdict="FAIL" if problems else "PASS", scans={k: "PASS" if done.get(k) == 0 else "FAIL" for k in checks}, requirements={"total": len(reqs), "untested": untested, "manual_open": manual})
    dump(side, data)
    with open(side[:-5] + ".md", "w", encoding="utf-8") as f:
        f.write(f"# Independent test run, phase {a.phase}\n\n{data['verdict']}: {data.get('passed', 0)} of {data.get('total', 0)} tests passed; "
                f"{len(reqs) - len(untested) - len(manual)} of {len(reqs)} requirements have a passing test. "
                f"Scans: {', '.join(k[5:] + (' clean' if done.get(k) == 0 else ' FAILED') for k in checks)}.\n\n"
                + "".join(f"- {p}\n" for p in problems) + "".join(f"- Check by hand: {k} {reqs[k][1]}\n" for k in manual))
    with open(f"{d}/execution.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"agent": "direct_verify", "phase": a.phase, "status": "failed" if problems else "completed",
                            "report": None if problems else side[:-5] + ".md", "ts": now()}) + "\n")
    print(f"{data['verdict']}: {data.get('passed', 0)}/{data.get('total', 0)} tests, {len(reqs)} requirements, "
          f"{len(untested)} without a passing test, {len(manual)} to check by hand")
    for p in problems:
        print("  - " + p)
    return 2 if problems else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("start", start), ("verify", verify), ("allow", allow)):
        p = sub.add_parser(name)
        p.add_argument("--phase", type=int, required=True)
        p.set_defaults(fn=fn)
        if name == "start":
            p.add_argument("--answers", required=True)
            p.add_argument("--why", required=True)
    a = ap.parse_args()
    os.chdir(os.environ.get("CLAUDE_PROJECT_DIR") or git("rev-parse", "--show-toplevel") or ".")
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
