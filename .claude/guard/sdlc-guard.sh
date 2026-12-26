#!/bin/bash
# sdlc-guard.sh — Claude Code PreToolUse guard for unattended non-prod development and deployment.
#
# Installed by `./install.sh --guard` to ~/.claude/hooks/sdlc-guard.sh and registered in USER (or
# managed) settings with matcher "Bash|Monitor|Skill|Write|Edit|MultiEdit|NotebookEdit|Read|Grep|Glob". User-level on
# purpose: a repo's settings (or disableAllHooks there) cannot switch it off. See docs/PERMISSIONS_GUIDE.md.
# Contract (code.claude.com/docs/en/hooks#pretooluse-decision-control):
#   - no output + exit 0  -> no opinion; normal permission flow (deny/ask rules, mode, classifier) continues
#   - JSON permissionDecision "ask" + exit 0 -> forces a prompt (in `-p --permission-prompts none` it is denied)
#   - JSON permissionDecision "deny" + reason on stderr + exit 2 -> blocked; Claude sees the reason
# The guard never returns "allow": it only narrows, so deny/ask rules and auto mode still apply.
#
# Since 2026-12-26 it prompts only for what can't be undone or belongs to someone else: production, credentials,
# the guard's own files, sudo, uncommitted work, data, main's history, real infrastructure, publishing.
#
# Policy file: $SDLC_GUARD_POLICY or ~/.config/sdlc-guard/policy.json, written once by the human with
# .claude/guard/make-policy.py (pins the agent kubeconfig, its server + CA hash, and the namespace
# patterns agents may write, e.g. "*-dev", "*-qa").
# Fail-closed: if python3 is missing or the engine crashes, kube/lima/cloud commands are denied.

INPUT="$(cat)"
PY="$(command -v python3 || echo /usr/bin/python3)"

if [ ! -x "$PY" ]; then
  if printf '%s' "$INPUT" | grep -Eq '(kubectl|helm|limactl|kubecolor|aws |gcloud|az |terraform|crane|-eks\.sh|eks-bootstrap|--target=prod)'; then
    echo "sdlc-guard: python3 unavailable; refusing cluster/cloud command (fail-closed)" >&2; exit 2
  fi
  exit 0
fi

# NB: not "$(cat <<'PYEOF' ...)" -- macOS bash 3.2 mis-parses quotes/parens inside a heredoc in $(...)
IFS= read -r -d '' PYCODE <<'PYEOF' || true
import json, os, re, shlex, sys, hashlib, base64, fnmatch, glob, itertools, subprocess

POLICY_PATH = os.environ.get("SDLC_GUARD_POLICY", os.path.expanduser("~/.config/sdlc-guard/policy.json"))
HOME = os.path.expanduser("~")

def load_policy():
    try:
        with open(POLICY_PATH) as f:
            return json.load(f)
    except Exception:
        return None

POLICY = load_policy()
PROD_RE = re.compile((POLICY or {}).get("prod_regex", r"(^|[^a-z])(prod|production|prd|live)([^a-z]|$)"), re.I)
LOCAL_HOSTS = set((POLICY or {}).get("local_hosts", ["localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0", "host.lima.internal", "10.0.2.2"]))
ARTIFACT_DIRS = set((POLICY or {}).get("artifact_dirs", [
    "node_modules", "dist", "build", "out", ".next", ".nuxt", ".svelte-kit", "coverage", "target",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".turbo", ".cache", ".gradle",
    "DerivedData", ".expo", "tmp", ".tmp", "test-results", "playwright-report", "bin", "obj"]))
PROTECTED_WRITE = [os.path.realpath(os.path.expanduser(p)) for p in (POLICY or {}).get("protected_paths", [
    "~/.claude/settings.json", "~/.claude/settings.local.json", "~/.claude/hooks",
    "/Library/Application Support/ClaudeCode", "~/.config/sdlc-guard", "~/.kube", "~/.lima/_config"])]
# Copies the guard makes before work is discarded (see save_copy); agents don't delete them.
BACKUPS = os.path.join(os.path.realpath(HOME), ".claude", "sdlc-guard-backups")
PROTECTED_WRITE.append(BACKUPS)
# Credentials agents never read or copy. The policy's list is UNIONED with this baseline, so a policy
# written by an older make-policy.py still covers the credential files added later (board review SEC-03).
BASELINE_SECRETS = ["~/.kube/sdlc-lab-admin.yaml", "~/.kube/config", "~/.ssh", "~/.aws", "~/.config/gcloud",
    "~/.azure", "~/.docker/config.json", "~/.config/gh", "~/.netrc", "~/.npmrc", "~/.pypirc",
    "~/.git-credentials", "~/.gnupg", "~/Library/Keychains"]
_SECRET_SRC = list(dict.fromkeys(list((POLICY or {}).get("secret_paths", [])) + BASELINE_SECRETS))
SECRET_PATHS = list(dict.fromkeys(os.path.realpath(os.path.expanduser(p)) for p in _SECRET_SRC))
# glob matching can't realpath a pattern, so also keep the un-resolved spelling of every root
SECRET_ROOTS_RAW = list(dict.fromkeys(SECRET_PATHS + [os.path.normpath(os.path.expanduser(p)) for p in _SECRET_SRC]))
# Tier-0/0.5 ledgers injected into every session with override priority (SEC-04): agents never edit an
# existing one directly. Facts go through .claude/hooks/remember.sh (the /remember command).
LEDGERS = ("docs/PROJECT_FACTS.md", "docs/DECISIONS.md")
CWD = os.getcwd()
LIMA = (POLICY or {}).get("lima", {})
LIMA_INSTANCES = LIMA.get("instances") or [LIMA.get("instance", "sdlc")]
# never writable, whatever the patterns say: system namespaces and anything prod-looking
RESERVED_NS = {"default", "kube-system", "kube-public", "kube-node-lease"}

class Deny(Exception): pass

def deny(msg): raise Deny(msg)
# Two kinds of "ask" (owner decisions 2026-10-06, 2026-10-07 and 2026-12-26):
#   ask()     soft: unusual but not destructive (network egress, $VAR command name, ...). Falls through to
#             the normal permission flow; SDLC_GUARD_ASK=prompt makes it prompt.
#   confirm() catastrophic: can't be undone (uncommitted work, data, main's history, real infrastructure,
#             a published package). Always prompts, and the exec-time shims block it in scripts.
# Both are RECORDED and the check goes on, so a harmless first command can't hide a refused second one.
ASKS, CONFIRMS = [], []
def ask(msg): ASKS.append(msg)
def confirm(msg): CONFIRMS.append(msg)

# ---------------------------------------------------------------- tokenising
class Word(str):
    """One shell word after quote removal; .subs holds the $(...), `...`, <(...) bodies that run in it."""
    subs = ()
class Op(str):
    """An unquoted operator. .fd is the number in front of a redirection ('' when none)."""
    fd = ""
OPS = ("&>>", "<<<", "<<-", ";;&", "&>", ">>", ">|", ">&", "<&", "<>", "<<", "&&", "||", "|&", ";;", ";&", ";", "&", "|", "(", ")", "<", ">", "\n")
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
class Lexer:
    """Reads a command the way the shell does: quotes, $'...', nested $(...) with their own quotes and
    heredocs, ${...}, comments only at the start of a word, [[ ... ]]. Unterminated input (which the shell
    refuses to run) is read to its end and sets .broken."""
    def __init__(self, s):
        self.s, self.i, self.broken = s, 0, False
    def sub_body(self, start):
        """Body of a substitution whose '(' is just before `start`; leaves .i after the closing ')'."""
        self.i = start
        self.run(nested=True)
        return self.s[start:self.i - 1] if not self.broken else self.s[start:]
    def dollar(self, subs):
        """At '$': consume one expansion, return its raw text."""
        s, a = self.s, self.i
        if s.startswith("$(", a):
            if s.startswith("$((", a):
                d, j = 0, a + 1                       # arithmetic, unless the parens don't close as "))"
                while j < len(s):
                    d += (s[j] == "(") - (s[j] == ")"); j += 1
                    if d == 0: break
                if d == 0 and s[j - 2:j] == "))":
                    inner = s[a + 3:j - 2]
                    if "$(" in inner or "`" in inner: subs += Lexer(inner).all_subs()
                    self.i = j
                    return s[a:j]
            subs.append(self.sub_body(a + 2))
            return s[a:self.i]
        if s.startswith("${", a):
            self.i = a + 2
            while self.i < len(s) and s[self.i] != "}":
                c = s[self.i]
                if c == "\\": self.i += 2
                elif c == "$": self.dollar(subs)
                elif c == "`": self.backtick(subs)
                elif c == '"': self.i += 1; self.dquote(subs)
                else: self.i += 1
            if self.i >= len(s): self.broken = True
            self.i += 1
            return s[a:self.i]
        self.i += 1
        return "$"
    def backtick(self, subs):
        a = self.i; self.i += 1
        while self.i < len(self.s) and self.s[self.i] != "`":
            self.i += 2 if self.s[self.i] == "\\" else 1
        if self.i >= len(self.s): self.broken = True
        subs.append(re.sub(r"\\([`\\$])", r"\1", self.s[a + 1:self.i])); self.i += 1
        return self.s[a:self.i]
    def dquote(self, subs):
        """After an opening double quote: consume to the closing one, return the text."""
        s, out = self.s, []
        while self.i < len(s):
            c = s[self.i]
            if c == '"': self.i += 1; return "".join(out)
            if c == "\\" and self.i + 1 < len(s):
                n = s[self.i + 1]; self.i += 2
                if n != "\n": out.append(n if n in '$`"\\' else "\\" + n)
            elif c == "$": out.append(self.dollar(subs))
            elif c == "`": out.append(self.backtick(subs))
            else: out.append(c); self.i += 1
        self.broken = True
        return "".join(out)
    def all_subs(self):
        """Substitutions in text the shell expands like a double-quoted string (an unquoted heredoc)."""
        subs = []
        while self.i < len(self.s):
            if self.s[self.i] == "\\": self.i += 2
            elif self.s[self.i] == "$": self.dollar(subs)
            elif self.s[self.i] == "`": self.backtick(subs)
            else: self.i += 1
        return subs
    def word(self):
        """One word -> (Word, was any part quoted)."""
        s, out, subs, quoted = self.s, [], [], False
        while self.i < len(s):
            c = s[self.i]
            if c in " \t\r\n;&|)": break
            if c == "(":
                if out and out[-1][-1:] in "=@?*+!": # array assignment a=(...) / extglob
                    a = self.i; subs.append(self.sub_body(a + 1) if out[-1][-1:] != "=" else "")
                    if out[-1][-1:] == "=": self.sub_body(a + 1)
                    out.append(s[a:self.i]); continue
                break
            if c in "<>":
                if s.startswith("(", self.i + 1) and not out:
                    a = self.i; subs.append(self.sub_body(a + 2)); out.append(s[a:self.i]); continue
                break
            if c == "\\":
                if self.i + 1 < len(s) and s[self.i + 1] != "\n": out.append(s[self.i + 1]); quoted = True
                self.i += 2
            elif c == "'":
                j = s.find("'", self.i + 1); quoted = True
                if j < 0: self.broken = True; j = len(s)
                out.append(s[self.i + 1:j]); self.i = j + 1
            elif c == '"':
                self.i += 1; quoted = True; out.append(self.dquote(subs))
            elif s.startswith("$'", self.i):
                self.i += 2; quoted = True; buf = []
                while self.i < len(s) and s[self.i] != "'":
                    if s[self.i] == "\\" and self.i + 1 < len(s):
                        m = re.match(r"\\(x[0-9a-fA-F]{1,2}|[0-7]{1,3}|.)", s[self.i:], re.S); e = m.group(1)
                        buf.append(chr(int(e[1:], 16)) if e[0] == "x" and len(e) > 1 else chr(int(e, 8)) if e[0] in "01234567"
                                   else {"n": "\n", "t": "\t", "r": "\r"}.get(e, e)); self.i += m.end()
                    else: buf.append(s[self.i]); self.i += 1
                if self.i >= len(s): self.broken = True
                self.i += 1; out.append("".join(buf))
            elif s.startswith('$"', self.i): self.i += 1
            elif c == "$": out.append(self.dollar(subs))
            elif c == "`": out.append(self.backtick(subs))
            else: out.append(c); self.i += 1
        w = Word("".join(out)); w.subs = subs
        return w, quoted
    def run(self, nested=False):
        """Tokens up to the end (or, nested, past the ')' that closes the substitution). A heredoc body
        follows its "<<" operator as Op("<<") with .body and .literal."""
        s, toks, depth, docs, cond, cases = self.s, [], 0, [], False, 0
        while self.i < len(s):
            c = s[self.i]
            if c in " \t\r": self.i += 1; continue
            if s.startswith("\\\n", self.i): self.i += 2; continue
            if c == "#":                                         # a comment: only where a word would start
                j = s.find("\n", self.i); self.i = len(s) if j < 0 else j; continue
            op = next((o for o in OPS if s.startswith(o, self.i)), None)
            if op in ("<", ">") and s.startswith("(", self.i + 1): op = None      # <(...) is a word
            if op and cond and op != "\n":
                self.i += len(op); toks.append(Word(op)); continue                 # inside [[ ... ]]
            if op:
                self.i += len(op)
                if op == "(": depth += 1
                if op == ")":
                    if nested and depth == 0 and not cases: return toks
                    depth = max(0, depth - 1)
                if op == "\n":
                    for d in docs: self.heredoc(d)
                    docs = []
                    if toks and isinstance(toks[-1], Op) and toks[-1] in ("|", "||", "&&", "|&"): continue
                o = Op(op)
                if op in ("<<", "<<-"):
                    while self.i < len(s) and s[self.i] in " \t": self.i += 1
                    w, q = self.word(); o = Op("<<")
                    o.delim, o.dash, o.literal, o.body = str(w), op == "<<-", q, ""
                    docs.append(o)
                toks.append(o); continue
            a = self.i
            w, q = self.word()
            if self.i == a: self.i += 1; continue
            if not q and w.isdigit() and self.i < len(s) and s[self.i] in "<>":
                o = next(o for o in OPS if s.startswith(o, self.i))
                if not o.startswith("<<"):
                    self.i += len(o); t = Op(o); t.fd = str(w); toks.append(t); continue
            if not q:
                if w == "[[": cond = True
                elif w == "]]": cond = False
                elif w == "case" and at_start(toks): cases += 1
                elif w == "esac" and at_start(toks): cases = max(0, cases - 1)
            toks.append(w)
        if nested: self.broken = True; self.i = len(s) + 1
        for d in docs: self.broken = True
        return toks
    def heredoc(self, d):
        body = []
        while self.i < len(self.s):
            j = self.s.find("\n", self.i); j = len(self.s) if j < 0 else j
            line = self.s[self.i:j]; self.i = min(j + 1, len(self.s))
            if (line.lstrip("\t") if d.dash else line) == d.delim: break
            body.append(line)
        d.body = "\n".join(body)

KEYWORDS = {"if", "then", "else", "elif", "while", "until", "do", "!", "{", "coproc"}
CLOSERS = {"}", "fi", "done", "esac"}
SEPS = {";;&", "&&", "||", "|&", ";;", ";&", ";", "&", "|", "(", ")", "\n"}
def at_start(toks):
    return not toks or (isinstance(toks[-1], Op) and toks[-1] in SEPS) or toks[-1] in KEYWORDS

class Seg(list):
    """argv of one simple command, plus its heredocs and `< file` inputs."""
    docs, reads = (), ()

def segments(s, env):
    """Split into simple commands. Returns items in order: ("seg", argv, stdout_redirected) for a command
    and ("sep", token) for each separator, so callers can follow `cd` and pipes between commands. Shell
    keywords are peeled off, so what runs inside if/for/while/{ }/functions is seen like anything else."""
    lx = Lexer(s)
    toks = lx.run()
    if lx.broken: ask("command could not be parsed (unbalanced quotes)")
    out, cur, docs, reads, redir, writes = [], [], [], [], False, []
    pattern, cases = False, 0                       # pattern: between `case x in`/`;;` and the `)`
    def flush():
        nonlocal cur, docs, reads, redir
        while cur and (cur[0] in KEYWORDS or cur[0] in CLOSERS): cur = cur[1:]
        if cur[:1] == ["function"]: cur = cur[2:]
        if cur[:1] == ["{"]: cur = cur[1:]
        if cur or docs or reads:
            g = Seg(cur); g.docs, g.reads = docs, reads
            out.append(("seg", g, redir))
        cur, docs, reads, redir = [], [], [], False
    i = 0
    while i < len(toks):
        t = toks[i]
        if isinstance(t, Op) and t in SEPS:
            if pattern:
                if t == ")": pattern = False; cur = []
                elif t not in ("|", "(", "\n"): pattern = False
                else: cur = []
                i += 1; continue
            flush()
            out.append(("sep", str(t)))
            if cases and t in (";;", ";&", ";;&"): pattern = True
        elif isinstance(t, Op):
            if t == "<<": docs.append(t)
            else:
                tgt = toks[i + 1] if i + 1 < len(toks) and not isinstance(toks[i + 1], Op) else ""
                if tgt != "": i += 1
                if ">" in t and tgt and not tgt.isdigit() and tgt != "-":
                    check_write_target(expand(tgt, env))
                if t in ("<", "<>") and tgt: reads.append(tgt)
                if ">" in t and t.fd in ("", "1"): redir = True     # stdout goes to a file (or another fd)
                if getattr(tgt, "subs", ()): cur.append(tgt) if cur else reads.append(tgt)
        elif pattern:
            if t == "esac": pattern = False; cases = max(0, cases - 1)
        else:
            if t == "esac" and not cur: cases = max(0, cases - 1)
            cur.append(t)
            if t == "in" and len([c for c in cur if c not in KEYWORDS]) == 3 and "case" in cur[:-2]:
                flush(); cases += 1; pattern = True
        i += 1
    flush()
    return out

VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::?-([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")
CAT_RE = re.compile(r"\$\((?:cat\s+|<\s*)([^\s$`()|;&<>*?'\"]+)(?:\s+2>\s*/dev/null)?\)")
LS_RE = re.compile(r"\$\(ls -1?dt?r?1? ([^\s$`()|;&<>'\"]+)(?:\s+2>\s*/dev/null)?\)")
MKTEMP_RE = re.compile(r"\$\(mktemp((?:\s+[^()\s]+)*)\s*\)")
TRIM_RE = re.compile(r"\$\{([A-Za-z_]\w*)(%%?|##?)([^}$`]*)\}")
def expand(tok, env):
    def rep(m):
        name = m.group(1) or m.group(3)
        if name in env: return env[name]
        if m.group(2) is not None: return m.group(2)
        if name == "HOME": return HOME
        if name == "RANDOM": return "0"
        return m.group(0)
    def trim(m):                                         # ${F%-d}, ${F##*/}
        v, op, pat = env.get(m[1]), m[2], m[3]
        if v is None or "$" in v: return m[0]
        cuts = range(len(v) + 1)
        if op[0] == "%": return next((v[:k] for k in (cuts if op == "%%" else reversed(cuts)) if fnmatch.fnmatchcase(v[k:], pat)), v)
        return next((v[k:] for k in (reversed(cuts) if op == "##" else cuts) if fnmatch.fnmatchcase(v[:k], pat)), v)
    def cat(m):
        """`S=$(cat /tmp/dir-name)`: the folder name an earlier command wrote down. One short line, never a secret."""
        p = os.path.join(CWD, os.path.expanduser(m[1]))
        try:
            if secret_hit(m[1], CWD) or not os.path.isfile(p) or os.path.getsize(p) > 4096: return m[0]
            t = open(p).read().rstrip("\n")
        except Exception: return m[0]
        return t if t and t.isprintable() and "$" not in t and "`" not in t else m[0]
    def temp(m):                                         # a new folder: nothing is in it yet
        return "/tmp/.sdlc-guard-mktemp" if all(a.startswith(("-", "/tmp/", "/private/tmp/")) or "/" not in a for a in m[1].split()) and "-p" not in m[1] else m[0]
    t = tok.replace("~/", HOME + "/", 1) if tok.startswith("~/") else tok
    if "$" not in t: return t
    t = VAR_RE.sub(rep, TRIM_RE.sub(trim, t))
    if "$(" not in t: return t
    def ls(m):
        hits = glob.glob(os.path.join(CWD, os.path.expanduser(m[1])))
        return hits[0] if len(hits) == 1 else m[0]
    return MKTEMP_RE.sub(temp, LS_RE.sub(ls, CAT_RE.sub(cat, t)))

WRAPPERS = {"timeout", "time", "nice", "nohup", "stdbuf", "command", "builtin", "noglob", "exec", "caffeinate"}
def strip_wrappers(argv, env):
    changed = True
    while argv and changed:
        changed = False
        a0 = os.path.basename(argv[0])
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0]):
            k, v = argv[0].split("=", 1)
            env[k] = expand(v, env); argv = argv[1:]; changed = True
        elif a0 == "env":
            argv = argv[1:]
            while argv and (argv[0].startswith("-") or "=" in argv[0]):
                if "=" in argv[0] and not argv[0].startswith("-"):
                    k, v = argv[0].split("=", 1); env[k] = expand(v, env)
                argv = argv[2 if argv[0] in ("-u", "-C", "-P") else 1:]
            changed = True
        elif a0 in ("export", "declare", "typeset", "local", "readonly") and all(
                re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", a) or a.startswith("-") for a in argv[1:]):
            # `export KUBECONFIG=...; kubectl ...` — the assignment applies to later segments
            for a in argv[1:]:
                if "=" in a and not a.startswith("-"):
                    k, v = a.split("=", 1); env[k] = expand(v, env)
            argv = []
        elif a0 in ("sudo", "doas", "su"):
            deny("sudo/su is never run by agents (user rule: system-wide changes need the human)")
        elif a0 in WRAPPERS:
            argv = argv[1:]
            if a0 in ("command", "builtin") and argv[:1] in (["-v"], ["-V"]): return []      # a lookup, runs nothing
            while argv and argv[0].startswith("-"):
                takes = argv[0] in {"timeout": ("-s", "-k"), "nice": ("-n",), "exec": ("-a",), "stdbuf": ("-i", "-o", "-e"),
                                    "caffeinate": ("-t", "-w")}.get(a0, ())
                argv = argv[2 if takes else 1:]
            if a0 == "timeout" and argv and re.match(r"^[\d.]+[smhd]?$", argv[0]): argv = argv[1:]
            changed = True
        elif a0 == "xargs":
            argv = argv[1:]
            while argv and argv[0].startswith("-"):
                flag = argv[0]; argv = argv[1:]
                if flag in ("-n", "-I", "-P", "-L", "-s", "-d", "-E") and argv: argv = argv[1:]
            changed = True
    return argv

# ---------------------------------------------------------------- write protection
def under(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")

def check_write_target(path):
    if not path or path.startswith("/dev/"): return
    p = os.path.realpath(os.path.join(CWD, os.path.expanduser(path)))
    for root in PROTECTED_WRITE:
        if under(p, root):
            deny(f"write to protected path {path} (guard/settings/kubeconfig are human-owned)")
    check_ledger(p, path)

def check_ledger(p, shown):
    """Existing Tier-0/0.5 ledgers are not edited directly (creating one from the template is fine)."""
    for led in LEDGERS:
        if (p.endswith("/" + led) or p == led) and os.path.exists(p):
            how = ("record facts with .claude/hooks/remember.sh (the /remember command)" if led.endswith("FACTS.md")
                   else "return the proposed D-NNN entry in your final message; the ledger is written by its "
                        "writer script or the human, never edited in place by an agent")
            deny(f"{shown} is a ground-truth ledger injected into every session; agents never edit it directly — {how}")

GLOB_CHARS = "*?["
def brace_expand(s, limit=64):
    """Bash-style {a,b} expansion (enough to see through `~/.{ssh,aws}/…`). Past the cap, the brace
    groups are also tried as `*`, so padding a group with many alternatives can't hide `ssh`."""
    m = re.search(r"\{([^{}]*,[^{}]*)\}", s)
    if not m: return [s]
    out = []
    for alt in m.group(1).split(","):
        out += brace_expand(s[:m.start()] + alt + s[m.end():], limit)
        if len(out) >= limit:
            return out[:limit] + [re.sub(r"\{[^{}]*\}", "*", s)]
    return out

def glob_hits_root(pattern, root):
    """True if a shell glob could match `root` or anything beneath it (segment-wise; a `*` never crosses
    `/`, and like the shell a pattern segment only matches a leading '.' if it spells it)."""
    ps = [s for s in os.path.normpath(pattern).split("/") if s]
    rs = [s for s in root.split("/") if s]
    if len(ps) < len(rs):
        return any(s == "**" for s in ps) and all(fnmatch.fnmatchcase(r, s) or s == "**" for s, r in zip(ps, rs))
    for s, r in zip(ps, rs):
        if s == "**": return True
        if r.startswith(".") and not s.startswith("."): return False
        if not fnmatch.fnmatchcase(r, s): return False
    return True

def secret_hit(v, cwd):
    """Return the secret root a (possibly globbed / brace-expanded) path argument reaches, else None."""
    for cand in brace_expand(v):
        p = os.path.join(cwd, os.path.expanduser(cand))
        if any(c in cand for c in GLOB_CHARS):
            for root in SECRET_ROOTS_RAW:
                if glob_hits_root(os.path.normpath(p), root): return root
            continue
        rp = os.path.realpath(p)
        for root in SECRET_PATHS:
            if under(rp, root): return root
    return None

# These say whether a file is there, how big and whose; they never print what is in it.
PATH_ONLY = {"ls", "test", "[", "[[", "stat", "du", "basename", "dirname", "realpath", "echo", "cd"}
def check_secret_args(argv, env, cwd):
    """Any command naming a secret path (admin kubeconfig, ~/.ssh, cloud creds, gh/npm/pypi/netrc
    tokens, the keychain files) is denied — read or write, spelled literally or as a glob."""
    if os.path.basename(argv[0]) in PATH_ONLY: return
    for t in argv[1:]:
        for part in [t.split("=", 1)[1]] if t.startswith("-") and "=" in t else [t]:
            v = expand(part, env)
            if "/" not in v and not v.startswith("~"):
                continue
            if secret_hit(v, cwd):
                deny(f"{part} is a secret path (admin kubeconfig / ssh / cloud or registry credentials); agents never read or copy it")

DEST_WRITERS = {"cp", "mv", "ln", "install", "rsync", "ditto"}          # last positional is written
ALL_WRITERS = {"rm", "rmdir", "unlink", "shred", "touch", "mkdir", "chmod", "chown", "chflags", "truncate", "tee"}
def check_protected_args(a0, argv, env):
    pos = [expand(t, env) for t in argv[1:] if not t.startswith("-")]
    if a0 in ("sed", "perl") and any(t.startswith("-i") or t == "-pi" for t in argv[1:]):
        targets = pos[1:]
    elif a0 in DEST_WRITERS:
        targets = pos[-1:]
    elif a0 in ALL_WRITERS:
        targets = pos
    elif a0 == "dd":
        targets = [t[3:] for t in pos if t.startswith("of=")]
    else:
        return
    for t in targets:
        check_write_target(t)

# ---------------------------------------------------------------- kube identity
KUBE_VALUE_FLAGS = {"-n", "--namespace", "--context", "--kubeconfig", "--cluster", "--user", "-s", "--server",
    "--token", "--as", "--as-group", "--as-uid", "--certificate-authority", "--client-certificate", "--client-key",
    "--request-timeout", "-v", "--v", "--cache-dir", "--tls-server-name", "-f", "--filename", "-k", "--kustomize",
    "-l", "--selector", "-o", "--output", "-c", "--container", "--field-selector", "--timeout", "--for", "--type",
    "-p", "--patch", "--image", "--replicas", "--from-literal", "--from-file", "--dry-run", "--grace-period",
    "--kube-context", "--kube-apiserver", "--kube-token", "--kube-as-user", "--kube-as-group", "--kube-ca-file",
    "--values", "--set", "--set-string", "--version", "--revision", "--wait-for", "--sort-by", "--since", "--tail",
    "--field-manager", "--template", "-L", "--label-columns"}
IDENTITY_FLAGS = {"--cluster", "--user", "-s", "--server", "--token", "--as", "--as-group", "--as-uid",
    "--certificate-authority", "--client-certificate", "--client-key", "--insecure-skip-tls-verify",
    "--kube-apiserver", "--kube-token", "--kube-as-user", "--kube-as-group", "--kube-ca-file", "--kube-insecure-skip-tls-verify"}

def parse_flags(args):
    flags, pos, i = {}, [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            pos += args[i + 1:]; break
        if a.startswith("--") and "=" in a:
            k, v = a.split("=", 1); flags.setdefault(k, []).append(v)
        elif a.startswith("-") and len(a) > 1 and not re.match(r"^-\d", a):
            if a in KUBE_VALUE_FLAGS and i + 1 < len(args):
                flags.setdefault(a, []).append(args[i + 1]); i += 1
            elif re.match(r"^-n\S+", a):
                flags.setdefault("-n", []).append(a[2:])
            else:
                flags.setdefault(a, []).append(True)
        else:
            pos.append(a)
        i += 1
    return flags, pos

def fget(flags, *names):
    for n in names:
        if n in flags: return flags[n][-1]
    return None

def ca_sha(ca_b64):
    try: return hashlib.sha256(base64.b64decode(ca_b64)).hexdigest()
    except Exception: return None

def kube_identity(flags, env, tool):
    """Return (context_name, cfg). Deny unless the effective identity is the pinned non-prod cluster."""
    if POLICY is None or "kube" not in POLICY:
        deny("sdlc-guard policy missing: cluster commands are blocked until the human bootstrap writes it")
    kp = POLICY["kube"]
    for f in IDENTITY_FLAGS:
        if f in flags: deny(f"{tool}: identity override flag {f} is not allowed; use the pinned sdlc kubeconfig")
    kc = fget(flags, "--kubeconfig") or env.get("KUBECONFIG") or os.environ.get("KUBECONFIG") or os.path.join(HOME, ".kube/config")
    kc = expand(kc, env)
    if ":" in kc: deny(f"{tool}: multi-file KUBECONFIG ({kc}) is not allowed")
    pinned = os.path.realpath(os.path.expanduser(kp["kubeconfig"]))
    if os.path.realpath(os.path.expanduser(kc)) != pinned:
        deny(f"{tool}: kubeconfig {kc} is not the pinned sdlc kubeconfig ({kp['kubeconfig']}); prod and other clusters are unreachable by design")
    try:
        with open(pinned) as f: cfg = json.load(f)
    except Exception as e:
        deny(f"{tool}: pinned kubeconfig unreadable or not JSON ({e})")
    ctx = fget(flags, "--context", "--kube-context") or cfg.get("current-context")
    if not ctx or PROD_RE.search(ctx): deny(f"{tool}: context '{ctx}' is not allowed")
    allowed = kp.get("contexts", {})
    if ctx not in allowed: deny(f"{tool}: context '{ctx}' is not in the allowlist {sorted(allowed)}")
    c = next((x for x in cfg.get("contexts", []) if x.get("name") == ctx), None)
    if not c: deny(f"{tool}: context '{ctx}' not found in pinned kubeconfig")
    cl = next((x for x in cfg.get("clusters", []) if x.get("name") == c["context"].get("cluster")), None)
    if not cl: deny(f"{tool}: cluster for context '{ctx}' missing")
    want = allowed[ctx]
    server = cl["cluster"].get("server", "")
    # The CA hash (and the agent credential hash) identify the cluster; its address can move between
    # networks (Thunderbolt bridge vs LAN, owner decision 2026-10-12). With a CA pin any server passes;
    # without one the server must be the pinned URL or one of the policy's "servers".
    servers = [want.get("server")] + list(want.get("servers", []))
    if server not in servers and not want.get("ca_sha256"):
        deny(f"{tool}: context '{ctx}' points at {server}, expected one of {[x for x in servers if x]}")
    if want.get("ca_sha256") and ca_sha(cl["cluster"].get("certificate-authority-data", "")) != want["ca_sha256"]:
        deny(f"{tool}: cluster CA does not match the pinned Lima cluster CA (identity check failed)")
    if want.get("user_sha256"):
        us = next((x for x in cfg.get("users", []) if x.get("name") == c["context"].get("user")), {}).get("user", {})
        cred = us.get("token") or us.get("client-certificate-data") or ""
        if hashlib.sha256(cred.encode()).hexdigest() != want["user_sha256"]:
            deny(f"{tool}: the pinned kubeconfig's credential changed (not the agent ServiceAccount token); re-run make-policy if this was intended")
    return ctx, want, c["context"].get("namespace")

def ns_writable(ns, want):
    """Namespaces agents may mutate: exact names or globs from the policy (e.g. "*-dev", "*-qa")."""
    if not ns or ns in RESERVED_NS or ns.startswith("kube-") or PROD_RE.search(ns):
        return False
    pats = want.get("mutate_namespaces", [])
    if "*-qa" in pats and fnmatch.fnmatchcase(ns, "*-staging"): return True      # staging counts as qa (owner decision 2026-12-26)
    return any(fnmatch.fnmatchcase(ns, p) for p in pats)

def ns_hint(want):
    return "|".join(want.get("mutate_namespaces", []) + (["*-staging"] if "*-qa" in want.get("mutate_namespaces", []) else [])) or "<none configured>"

KUBE_READ = {"get", "describe", "logs", "top", "explain", "api-resources", "api-versions", "version", "cluster-info",
             "diff", "kustomize", "wait", "events", "completion", "plugin", "options", "help", "auth"}
CLUSTER_SCOPED = re.compile(r"^(ns|namespaces?|nodes?|no|clusterroles?|clusterrolebindings?|crds?|customresourcedefinitions?|pv|persistentvolumes?|storageclass(es)?|sc|mutatingwebhookconfigurations?|validatingwebhookconfigurations?|apiservices?|priorityclass(es)?|pc|csidrivers?|runtimeclass(es)?)([./].*)?$", re.I)

EPHEMERAL_KINDS = re.compile(r"^(po|pods?|jobs?(\.batch)?)$", re.I)
KUBE_LOCAL_ONLY = {"completion", "kustomize", "plugin", "options", "help"}
def check_kubectl(argv, env):
    tool = os.path.basename(argv[0])
    flags, pos = parse_flags(argv[1:])
    verb = pos[0] if pos else "help"
    sub = pos[1] if len(pos) > 1 else ""
    if verb in KUBE_LOCAL_ONLY or (verb == "version" and "--client" in flags):
        return
    if verb == "config":
        if sub in ("view", "get-contexts", "current-context", "get-clusters", "get-users", ""):
            if "--raw" in flags or "--flatten" in flags:
                confirm("kubectl config view --raw prints live credentials")
            return
        deny(f"kubectl config {sub} mutates kubeconfig identity; only the human bootstrap may do that")
    ctx, want, ctx_ns = kube_identity(flags, env, tool)
    read = verb in KUBE_READ or (verb == "rollout" and sub in ("status", "history"))
    ns = fget(flags, "-n", "--namespace")
    if read:
        # Secrets are readable only where agents may write (RBAC "view" excludes them elsewhere; say so here)
        kinds = [k for t in pos[1:] for k in str(t).lower().split(",")]
        if verb in ("get", "describe") and any(re.match(r"^secrets?([./].*)?$", k) for k in kinds):
            where = ns or ctx_ns or "default"
            if "-A" in flags or "--all-namespaces" in flags or not ns_writable(where, want):
                deny(f"reading Secrets in '{'all namespaces' if '-A' in flags or '--all-namespaces' in flags else where}' is not allowed (only {ns_hint(want)}; prod credentials stay with humans)")
        return
    if "-A" in flags or "--all-namespaces" in flags:
        deny(f"kubectl {verb} across all namespaces is not allowed")
    if verb in ("drain", "cordon", "uncordon", "taint", "certificate", "proxy"):
        deny(f"kubectl {verb} is node/cluster-level; not allowed for agents")
    targets = pos[1:]
    in_pod = verb in ("exec", "attach", "cp", "port-forward", "debug", "run")   # what follows is a pod and its command
    if not in_pod and any(CLUSTER_SCOPED.match(t) for t in targets):
        deny(f"kubectl {verb} on a cluster-scoped kind ({' '.join(targets)}); namespaces are created by the human bootstrap and reset with scripts/k8s/env-reset.sh")
    ns = ns or ctx_ns                       # the pinned kubeconfig's own default, checked like any other
    if not ns:
        deny(f"mutating kubectl {verb} must name the namespace explicitly (-n {ns_hint(want)})")
    if not ns_writable(ns, want):
        deny(f"namespace '{ns}' is not writable by agents (allowed: {ns_hint(want)}; never system or prod namespaces)")
    for f in flags.get("-f", []) + flags.get("--filename", []):
        if re.match(r"^https?://", str(f)): ask("applying a manifest fetched from the network")
    # Inside a writable namespace (<app>-dev/<app>-qa) every mutation is the agent's call, deletes of any kind
    # and bulk deletes included (owner decision 2026-10-12: full control of dev and qa; staging since 2026-12-26). Prod and
    # system namespaces are refused above; cluster-scoped kinds and -A stay refused (one cluster holds prod).

HELM_READ = {"list", "ls", "status", "get", "history", "hist", "show", "inspect", "template", "lint", "search",
             "repo", "version", "env", "dependency", "dep", "help", "completion", "verify", "pull", "fetch", "plugin"}
def check_helm(argv, env):
    flags, pos = parse_flags(argv[1:])
    verb = pos[0] if pos else "help"
    cluster_read = ("status", "get", "history", "hist", "list", "ls")
    if verb in HELM_READ and verb not in cluster_read:
        return
    ctx, want, _ = kube_identity(flags, env, "helm")
    if verb in cluster_read:
        return
    ns = fget(flags, "-n", "--namespace")
    if not ns_writable(ns, want):
        deny(f"helm {verb} must target a writable namespace explicitly (-n {ns_hint(want)})")

# Build + checks in the lab VMs without a policy entry (owner decision 2026-10-12): BuildKit as root (image
# builds, worker/cache diagnostics, cache prune), and a few non-root file checks. Non-root can't read the k3s
# admin kubeconfig or the containerd socket, so these don't reach prod. `sudo sh -c`, `sudo kubectl`, `sudo
# k3s ...` and the rest stay with the policy's shell_allow list or the human.
LIMA_USER_CMDS = {"test", "ls", "stat", "cat", "head", "tail", "wc", "sha256sum", "du", "df", "uptime", "free"}
LIMA_SECRET_RE = re.compile(r"(^|/)(etc/rancher|var/lib/rancher|\.kube)(/|$)|k3s\.yaml|token|\.key$|\.pem$")
LIMA_TMP_RE = re.compile(r"^/tmp/|/staging[^/]*(/|$)|^/var/tmp/")
# local-path PVC host directories: /var/lib/rancher/k3s/storage/pvc-<uid>_<namespace>_<claim>
PVC_DIR_RE = re.compile(r"^/var/lib/rancher/k3s/storage/pvc-[0-9a-f-]{36}_([a-z0-9-]+)_[a-z0-9.-]+(/.*)?$")
STAGING_RE = re.compile(r"^/(tmp|var/tmp)/[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")
def pvc_dir_writable(path):
    """A dev/qa PVC's host directory: the namespace in its name is one the policy lets agents write."""
    m = PVC_DIR_RE.match(path)
    if not m or ".." in path.split("/"): return False
    contexts = ((POLICY or {}).get("kube") or {}).get("contexts") or {}
    return any(ns_writable(m.group(1), want) for want in contexts.values())

def lima_pvc_script(inner, as_root):
    """`[sudo] sh -c '<script>' sh <args>` acting on dev/qa PVC data (owner decision 2026-10-14, ZoneOS sheets
    copy-in). Every argument must be a dev/qa PVC host dir or a /tmp staging dir; as root, at least one must be
    a PVC dir. The script text itself is not checked: the owner accepted that root on the node is trusted here."""
    if len(inner) < 4 or os.path.basename(inner[0]) not in ("sh", "bash") or inner[1] != "-c":
        return False
    args = inner[4:]                                     # inner[3] is $0
    if not args: return False
    pvc = [a for a in args if pvc_dir_writable(a)]
    if any(not (pvc_dir_writable(a) or (STAGING_RE.match(a) and ".." not in a.split("/"))) for a in args):
        return False
    return bool(pvc) or not as_root

def lima_shell_builtin(inner, as_root):
    if not inner: return False
    if lima_pvc_script(inner, as_root): return True
    cmd = os.path.basename(inner[0])
    if as_root:
        return cmd == "buildctl"
    if any(LIMA_SECRET_RE.search(a) for a in inner[1:]):
        return False            # k3s writes its admin kubeconfig 0644 (sdlc-server.yaml): never read it from the VM
    if cmd in LIMA_USER_CMDS:
        return not any(re.search(r"[;&|`$<>]", a) for a in inner[1:])   # one plain command, no chaining
    if cmd == "install" and "-d" in inner:
        return True
    if cmd == "rm":
        targets = [a for a in inner[1:] if not a.startswith("-")]
        return bool(targets) and all(LIMA_TMP_RE.search(t) for t in targets if t != "--")
    if cmd == "mkdir":
        return True
    return False

LIMA_ALLOW_SUB = {"list", "ls", "info", "validate", "help", "--version", "-v", "version", "watch", "completion"}
def check_limactl(argv, env):
    insts = LIMA_INSTANCES
    names = "', '".join(insts)
    a0 = os.path.basename(argv[0])
    if a0 == "lima":
        deny("`lima` targets the 'default' instance; use `limactl shell %s ...`" % insts[0])
    flags, pos = parse_flags(argv[1:])
    if not pos:
        return
    sub = pos[0]
    if sub in LIMA_ALLOW_SUB or (sub in ("template", "snapshot") and pos[1:2] == ["list"]):
        return
    if sub in ("delete", "rm", "remove", "factory-reset", "unprotect", "prune") or (sub == "snapshot" and pos[1:2] in (["delete"], ["apply"])):
        deny(f"limactl {sub} destroys VM state; human-only")
    if sub in ("create", "start", "stop", "restart", "protect", "edit"):
        # none of these loses anything: a stopped VM starts again (owner decision 2026-12-26)
        if any(PROD_RE.search(expand(p, env)) for p in pos[1:]): deny(f"limactl {sub} on a production-looking VM is human-only")
        return
    if sub in ("copy", "cp"):
        remote = [p for p in pos[1:] if re.match(r"^[A-Za-z0-9_.-]+:", p)]
        if remote and all(p.split(":", 1)[0] in insts for p in remote): return
        deny(f"limactl copy only to/from '{names}'")
    if sub == "shell":
        # limactl shell [flags] INSTANCE [--] CMD...
        rest = argv[argv.index("shell") + 1:]
        while rest and rest[0].startswith("-"):
            f = rest[0]; rest = rest[1:]
            if f in ("--workdir", "--shell") and rest: rest = rest[1:]
        if not rest or rest[0] not in insts: deny(f"limactl shell only into '{names}'")
        inner = rest[1:]
        if inner[:1] == ["--"]: inner = inner[1:]
        as_root = inner[:1] == ["sudo"]
        if as_root: inner = inner[1:]
        line = " ".join(inner)
        allow = LIMA.get("shell_allow", [])
        if any(line == a or line.startswith(a + " ") for a in allow): return
        if lima_shell_builtin(inner, as_root): return
        deny(f"limactl shell {rest[0]} '{line}' is not in the allowlist (root in the VM = cluster-admin)")
    ask(f"limactl {sub} is not a routine agent action")

# ---------------------------------------------------------------- other tools
def docker_context(name):
    """A context the owner set up (another VM or machine): fine to use, unless its name says prod.
    Returns the name when it isn't this Mac's own daemon."""
    if name in ("default", "desktop-linux", ""): return None
    if PROD_RE.search(name):
        deny(f"docker --context {name}: production hosts are human-only")
    return name
DOCKER_WIPES = (["volume", "rm"], ["volume", "prune"], ["system", "prune"])
def check_docker(argv, env):
    a0 = os.path.basename(argv[0])
    remote = docker_context(env.get("DOCKER_CONTEXT") or os.environ.get("DOCKER_CONTEXT") or "")
    args = argv[1:]
    host = env.get("DOCKER_HOST") or os.environ.get("DOCKER_HOST")
    if host and not host.startswith("unix://"): deny(f"DOCKER_HOST={host} points at a remote daemon")
    i = 0
    while i < len(args) and args[i].startswith("-"):
        f = args[i]
        if f in ("-H", "--host", "--context", "-c"):
            v = args[i + 1] if i + 1 < len(args) else ""
            if f in ("-H", "--host") and not v.startswith("unix://"): deny(f"docker {f} {v}: remote daemon")
            if f in ("--context", "-c"): remote = docker_context(expand(v, env)) or remote
            i += 2; continue
        if f.startswith("--context="): remote = docker_context(expand(f.split("=", 1)[1], env)) or remote
        if f.startswith("--host=") and not f.startswith("--host=unix://"): deny(f"docker {f}: remote daemon")
        if f in ("--config", "-l", "--log-level"): i += 1
        i += 1
    rest = args[i:]
    if a0 == "docker-compose": rest = ["compose"] + rest
    words = [r for r in rest if not r.startswith("-")]
    # compose down -v / docker volume rm|prune: local compose stacks are dev, resetting their volumes is the
    # agent's call (owner decision 2026-10-28); system prune --volumes (every project's data) still confirms
    if words[:2] == ["system", "prune"] and "--volumes" in rest:
        confirm("docker system prune --volumes deletes every project's data volumes")
    if remote and (words[:2] in DOCKER_WIPES or (words[:1] == ["compose"] and "down" in words and ("-v" in rest or "--volumes" in rest))):
        confirm(f"docker {' '.join(words[:2])} on '{remote}' deletes data on another machine")
    if words[:1] in (["login"], ["logout"]) or words[:2] in (["context", "use"], ["context", "create"], ["context", "rm"], ["context", "update"]):
        ask(f"docker {' '.join(words[:2])} changes where images/credentials go")
    if words[:1] == ["push"]:
        ref = words[1] if len(words) > 1 else ""
        reg = ref.split("/")[0] if "/" in ref else "docker.io"
        if reg.split(":")[0] not in LOCAL_HOSTS: ask(f"docker push to {reg} leaves this machine")

# Where a push really goes can be redirected by config: remote URLs and URL rewrites.
GIT_URL_CONFIG = re.compile(r"^(remote\..+\.(url|pushurl)|url\..+\.(insteadof|pushinsteadof))(=|$)", re.I)
PUSH_VALUE_FLAGS = {"-o", "--push-option", "--receive-pack", "--exec", "--repo"}
def push_destination(rest):
    """The <repository> a `git push` names (None = the configured default)."""
    i = 0
    while i < len(rest):
        r = rest[i]
        if r.startswith("--repo="): return r.split("=", 1)[1]
        if r == "--repo" and i + 1 < len(rest): return rest[i + 1]
        if r in PUSH_VALUE_FLAGS: i += 2; continue
        if r == "--": return rest[i + 1] if i + 1 < len(rest) else None
        if r.startswith("-"): i += 1; continue
        return r
    return None

GIT = (POLICY or {}).get("git") or {}
def git_toplevel(d):
    d = os.path.realpath(d)
    while True:
        if os.path.exists(os.path.join(d, ".git")): return d
        if os.path.dirname(d) == d: return None
        d = os.path.dirname(d)

def git_trusted(dirs):
    """True when every directory the command may run in lies inside a trusted repo: the startup-agents
    framework itself (identified by its own guard source) or a path listed in the policy's git.trusted_repos
    (owner decision 2026-10-28: agents run every git operation in the framework repo)."""
    if not dirs or None in dirs: return False
    roots = [os.path.realpath(os.path.expanduser(str(p))) for p in GIT.get("trusted_repos", []) or []]
    for d in dirs:
        top = git_toplevel(d)
        if not top: return False
        if GIT.get("trust_framework", True) and os.path.isfile(os.path.join(top, ".claude", "guard", "sdlc-guard.sh")) and \
                os.path.isfile(os.path.join(top, ".claude", "guard", "make-policy.py")):
            continue
        if not any(under(top, r) for r in roots): return False
    return True

PROTECTED_BRANCHES = ("main", "master")
def git_branch(d):
    """The checked-out branch of the repo holding d (None when detached or unreadable)."""
    top = git_toplevel(d) if d else None
    try:
        g = os.path.join(top, ".git")
        if os.path.isfile(g):                                    # worktree: "gitdir: <path>"
            g = open(g).read().split(":", 1)[1].strip()
        head = open(os.path.join(g, "HEAD")).read().strip()
        return head[len("ref: refs/heads/"):] if head.startswith("ref: refs/heads/") else None
    except Exception:
        return None
def check_git(argv, env, cands=None):
    args = argv[1:]
    dirs = set(cands or [os.path.realpath(CWD)])
    while args and args[0] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
        if args[0] == "-c" and len(args) > 1 and GIT_URL_CONFIG.match(args[1]):
            ask(f"git -c {args[1]} redirects where git talks to (user rule: non-local network needs approval)")
        if args[0] == "-C" and len(args) > 1:
            dirs = {None if d is None else os.path.realpath(os.path.join(d, os.path.expanduser(expand(args[1], env)))) for d in dirs}
        args = args[2:]
    trusted = git_trusted(dirs)
    while args and args[0].startswith(("--git-dir=", "--work-tree=", "--no-pager", "-P", "--bare")): args = args[1:]
    if not args: return
    sub, rest = args[0], args[1:]
    if sub == "remote" and rest[:1] and rest[0] in ("add", "set-url", "rename"):
        ask(f"git remote {rest[0]} changes where pushes go (exfiltration path; user rule: ask first)")
    if sub == "config" and any(GIT_URL_CONFIG.match(r) for r in rest if not r.startswith("-")) and not any(
            r in ("--get", "--get-all", "--get-regexp", "-l", "--list") for r in rest):
        ask("git config of a remote URL or URL rewrite changes where pushes go (user rule: ask first)")
    if sub == "push":
        dest = push_destination(rest)
        if dest is not None and dest != "origin":
            ask(f"git push to '{dest}', not origin (a new or URL remote is an exfiltration path; user rule: ask first)")
    if sub == "push":
        # asked in every repo: rewriting or deleting the shared main/master. A feature branch can be pushed
        # again from the local copy or the reflog, so it passes (owner decision 2026-12-26).
        refs = [r for r in rest if not r.startswith("-")][1:]
        rewrite = any(r in ("--force", "--delete", "--prune") or r.startswith(("--force-with-lease", "+", ":")) or
                      re.match(r"^-[a-zA-Z]*[fd]", r) for r in rest)
        cur = {git_branch(d) for d in dirs} if not refs or any(r.lstrip("+") in ("HEAD", "@") for r in refs) else set()
        if "--mirror" in rest or (rewrite and ("--prune" in rest or any(re.sub(r"^[+:]|.*:", "", r) in PROTECTED_BRANCHES for r in refs) or
                                               any(c is None or c in PROTECTED_BRANCHES for c in cur))):
            confirm(f"git push {' '.join(rest)} rewrites or deletes {', '.join(PROTECTED_BRANCHES)} on the remote")
        return
    if trusted: return
    # Commits survive a rebase, revert, reset or branch deletion (the reflog keeps them), so those pass.
    # What git can't bring back is work that was never committed: ask only when some is really there.
    if sub == "reset" and ("--hard" in rest or "--merge" in rest):
        if git_loses(dirs): confirm(f"git reset {' '.join(rest)} discards uncommitted changes")
    elif sub == "clean" and ("--force" in rest or any(r.startswith("-") and not r.startswith("--") and "f" in r for r in rest)) and not any(
            r == "--dry-run" or (re.match(r"^-[a-z]*n", r)) for r in rest):
        ignored = any(re.match(r"^-[a-zA-Z]*[xX]", r) for r in rest)
        if git_loses(dirs, [r for r in rest if not r.startswith("-")], ("??", "!!") if ignored else ("??",)): confirm("git clean -f deletes files that were never committed")
    elif (sub == "checkout" and ("--" in rest or "." in rest or "-f" in rest or "--force" in rest)) or (
            sub == "restore" and ("--staged" not in rest or "--worktree" in rest)):
        paths = [r for r in (rest[rest.index("--") + 1:] if "--" in rest else rest) if not r.startswith("-")]
        if git_loses(dirs, [] if "-f" in rest or "--force" in rest else paths): confirm(f"git {sub} overwrites uncommitted changes")
    elif sub == "stash" and rest[:1] == ["clear"]: confirm("git stash clear deletes all stashed work")      # drop prints the commit it can be restored from
    elif sub in ("filter-branch", "filter-repo") or (sub == "reflog" and rest[:1] == ["expire"]):
        confirm(f"git {sub} rewrites history and removes the copy it could be restored from")

def git_status(d, paths=(), ignored=False):
    """`git status` lines for a directory, or None when git can't say (not a repo, too slow)."""
    try:
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", d, "status", "--porcelain", "--untracked-files=normal"] +
                           (["--ignored"] if ignored else []) + ["--"] + list(paths), capture_output=True, text=True, timeout=4,
                           env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
        return r.stdout.splitlines() if r.returncode == 0 else None
    except Exception:
        return None
def git_loses(dirs, paths=(), kinds=None):
    """True when the command would wipe uncommitted work and no copy of it could be saved.
    kinds: status codes that count; default is changed tracked files."""
    lost = []
    for d in dirs:
        if d is None: return True
        if any(under(d, r) for r in safe_roots(None)): continue               # a scratch clone
        if not os.path.isdir(d): continue                                     # made by this very command
        top = git_toplevel(d)
        if not top: continue                                                  # not a repository: git changes nothing
        st = git_status(d, paths, bool(kinds and "!!" in kinds))
        if st is None: return True
        for line in st:
            code, p = line[:2], line[3:].split(" -> ")[-1].strip('"')
            if code == "!!" and set(p.strip("/").split("/")) & ARTIFACT_DIRS: continue
            if (code in kinds) if kinds else (code not in ("??", "!!")): lost.append(os.path.join(top, p.rstrip("/")))
    return not save_copy(lost)

SAVE_FILES, SAVE_BYTES, SAVE_SECONDS = 2000, 100_000_000, 3
KEEP_DAYS, KEEP_BYTES = 7, 2_000_000_000
SAVED = set()
def save_copy(paths):
    """Copy files about to be discarded to ~/.claude/sdlc-guard-backups/<time>/<full path>, so the command can run
    without asking (owner decision 2026-12-26). False when there is too much to copy quickly or a copy fails:
    then the owner is asked. Kept for 7 days, 2 GB at most; only this account can read them."""
    import shutil, time
    paths = [p for p in dict.fromkeys(paths) if os.path.lexists(p) and p not in SAVED]
    if not paths: return True
    if os.environ.get("SDLC_GUARD_BACKUP") == "0": return False
    t0, files, size = time.time(), [], 0
    for p in paths:
        walk = [(os.path.dirname(p), [], [os.path.basename(p)])] if os.path.islink(p) or not os.path.isdir(p) else os.walk(p)
        for root, dirs, names in walk:
            for n in names + [x for x in dirs if os.path.islink(os.path.join(root, x))]:
                f = os.path.join(root, n)
                try: st = os.lstat(f)
                except OSError: return False
                if (st.st_mode & 0o170000) not in (0o100000, 0o120000): continue      # sockets, pipes: nothing to keep
                files.append(f); size += st.st_size
                if len(files) > SAVE_FILES or size > SAVE_BYTES or time.time() - t0 > SAVE_SECONDS: return False
    dest = os.path.join(BACKUPS, time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}-{size // 1024}k")
    try:
        os.makedirs(BACKUPS, 0o700, exist_ok=True); os.chmod(BACKUPS, 0o700)
        for f in files:
            to = dest + f
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copy2(f, to, follow_symlinks=False)
            if time.time() - t0 > 2 * SAVE_SECONDS: raise OSError("too slow")
        SAVED.update(paths)
        prune_copies(time.time())
        return True
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        return False
def prune_copies(now):
    import shutil, time
    total = 0
    for n in sorted(os.listdir(BACKUPS), reverse=True):                        # newest first
        m = re.match(r"^(\d{8}-\d{6})-\d+-(\d+)k$", n)
        if not m: continue
        total += int(m[2]) * 1024
        if total > KEEP_BYTES or now - time.mktime(time.strptime(m[1], "%Y%m%d-%H%M%S")) > KEEP_DAYS * 86400:
            shutil.rmtree(os.path.join(BACKUPS, n), ignore_errors=True)

JUNK_NAMES = re.compile(r"^(\*?\.(pyc|pyo|orig|rej|log|tmp|bak|swp|o|class|map)|__pycache__|\.DS_Store|\*\.egg-info)$")
def safe_roots(scratch):
    return [os.path.realpath(os.path.expanduser(p)) for p in ["~/Library/Caches", "~/.cache", "/tmp", "/private/tmp", "/var/folders", os.environ.get("TMPDIR", "/tmp")] + ([scratch] if scratch else [])]
def deletable(p, roots):
    """Deleting p loses nothing: temp, build output, already gone, or fully committed to git."""
    real = os.path.realpath(p)
    if any(under(real, r) and real != r for r in roots): return True
    if not os.path.lexists(p): return True
    if real == "/dev/null": return True
    top = git_toplevel(os.path.dirname(real))
    if not top:                                      # not a repo: build output by its own name, but not ~/bin
        return os.path.basename(real) in ARTIFACT_DIRS and os.path.dirname(real) not in ("/", "/usr", "/usr/local", "/opt", HOME)
    if real == top: return False
    comps = set(os.path.relpath(real, top).split(os.sep))
    if ".git" in comps: return False
    if comps & ARTIFACT_DIRS: return True
    if os.path.lexists(os.path.join(real, ".git")): return False
    return git_status(top, [real], ignored=True) == []
def too_big_to_guess(p):
    """Home, anything directly in it, a system folder, a whole repository or its history: always the owner's call."""
    real = os.path.realpath(p); home = os.path.realpath(HOME)
    return under(home, real) or os.path.dirname(real) == home or not under(real, home) and real.count("/") < 3 \
        or ".git" in real.split("/") or os.path.lexists(os.path.join(real, ".git"))
def check_rm(argv, env, dirs, scratch):
    flags = [a for a in argv[1:] if a.startswith("-") and a != "-"]
    recursive = any(("r" in f.lstrip("-") or "R" in f) for f in flags if not f.startswith("--")) or "--recursive" in flags
    if not recursive: return
    check_delete([a for a in argv[1:] if not a.startswith("-")], env, dirs, scratch, "rm -r")
def check_delete(targets, env, dirs, scratch, what):
    roots = safe_roots(scratch)
    for t in targets:
        t = re.sub(r"\$\{(\w+):?\?[^}]*\}", lambda m: "${%s}" % m[1] if m[1] in env or m[1] == "HOME" else m[0], t)
        e = os.path.expanduser(expand(t, env))
        if e.startswith(("$PWD", "${PWD}")) and len(dirs) == 1 and None not in dirs: e = next(iter(dirs)) + e.split("PWD", 1)[1].lstrip("}")
        if re.match(r"^(\$\(mktemp\b|`mktemp\b|\$\{?TMPDIR\b)", e): continue        # a temp dir made by this command
        if re.match(r"^\$\{[A-Za-z_]\w*:?\?[^}]*\}", e) and ".." not in e: continue   # "${T:?}/out": the shell stops if T is empty
        if re.match(r"^\$(\w+|\{\w+\})$", e):
            # the whole target is one variable: empty deletes nothing, and Claude Code's own delete check looks at it
            ask(f"{what} {t}: the folder is in a variable this command doesn't set"); continue
        if ".." not in e and re.match(r"^[^$`]*[^$`/~.][^$`]*[$`]", e):
            e = re.sub(r"\$\([^()]*\)|`[^`]*`|\$\$|\$(\w+|\{[^}]*\})", "*", e)       # work/m-$n: whatever is called work/m-*
        if "$" in e or "`" in e:
            confirm(f"{what} '{t}': the folder is in a variable that isn't set in this command, so an empty one could delete the wrong place")
            continue
        for d in dirs:
            if d is None and not os.path.isabs(e):
                confirm(f"{what} {t}: the folder it runs in isn't known"); break
            p = os.path.normpath(os.path.join(d or "/", e))
            hits = [p] if not any(c in p for c in GLOB_CHARS) else glob.glob(p)[:500] + ([os.path.dirname(p)] if len(glob.glob(p)) > 500 else [])
            bad = [h for h in hits if not deletable(h, roots)]
            if bad and (any(too_big_to_guess(h) for h in bad) or not save_copy(bad)):
                confirm(f"{what} {t}: {bad[0]} holds files that aren't committed anywhere and are too many or too important to delete unasked"); break
def check_find(argv, env, dirs, scratch):
    if not ("-delete" in argv or any(a in ("-exec", "-execdir") and argv[i + 1:i + 2] and os.path.basename(argv[i + 1]) == "rm"
                                     for i, a in enumerate(argv))): return
    names = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a in ("-name", "-iname")]
    if names and all(JUNK_NAMES.match(n) or n in ARTIFACT_DIRS for n in names): return
    starts = list(itertools.takewhile(lambda a: not a.startswith(("-", "(", "!")), argv[1:])) or ["."]
    check_delete(starts, env, dirs, scratch, "find -delete in")

SQL_CLIENTS = {"psql", "mysql", "mariadb", "sqlite3", "mongosh", "mongo", "redis-cli", "cockroach", "clickhouse-client", "dropdb"}
SQL_DESTRUCTIVE = re.compile(r"\bDROP\s+(DATABASE|SCHEMA|TABLE|OWNED|ROLE|USER)\b|\bTRUNCATE\b|\bFLUSH(ALL|DB)\b|dropDatabase\(|\bDELETE\s+FROM\s+[\w.\"]+\s*(;|$|\"|')", re.I)
def dev_qa_exec(argv):
    """`kubectl exec -n <app>-dev|<app>-qa …` / `docker compose exec …`: a database in a disposable environment."""
    a0 = os.path.basename(argv[0])
    if a0 in ("docker", "docker-compose") and "exec" in argv:
        return True                                    # local compose stack = dev (owner decision 2026-10-28)
    if a0 in KUBE_TOOLS and "exec" in argv:
        flags, _ = parse_flags(argv[1:argv.index("--")] if "--" in argv else argv[1:])
        ns = fget(flags, "-n", "--namespace")
        ctxs = ((POLICY or {}).get("kube") or {}).get("contexts", {})
        return bool(ns) and any(ns_writable(ns, w) for w in ctxs.values())
    return False

def local_db(argv):
    """The command names this Mac as the database host (a compose stack's published port) and nothing prod-looking."""
    text = " ".join(argv)
    hosts = re.findall(r"(?:-h[ =]?|--host[= ]|@|host=|://)([\w.-]+)", text)
    return bool(hosts) and all(h in LOCAL_HOSTS for h in hosts if not h.isdigit()) and any(h in LOCAL_HOSTS for h in hosts) and not PROD_RE.search(text)

def check_sql(argv):
    names = {os.path.basename(a) for a in argv}
    if names & SQL_CLIENTS and not dev_qa_exec(argv) and not local_db(argv):
        if "dropdb" in names: confirm("dropdb (user rule: ask before DROP DATABASE)")
        text = " ".join(argv)
        if SQL_DESTRUCTIVE.search(text): confirm("destructive SQL (DROP/TRUNCATE/DELETE without WHERE) — user rule: ask first")

NET_TOOLS = {"curl", "wget", "http", "https", "xh", "httpie", "nc", "ncat", "telnet", "ssh", "scp", "sftp", "ftp", "rsync"}
HTTP_VALUE_FLAGS = {"-o", "--output", "-H", "--header", "-d", "--data", "--data-raw", "--data-binary", "--data-urlencode",
    "-X", "--request", "-u", "--user", "-A", "--user-agent", "-e", "--referer", "-b", "--cookie", "-c", "--cookie-jar",
    "-w", "--write-out", "-T", "--upload-file", "-F", "--form", "-m", "--max-time", "--connect-timeout", "--retry",
    "--retry-delay", "--resolve", "--connect-to", "-O", "--output-document", "--header=", "-x", "--proxy", "--cacert", "--cert", "--key"}
def url_hosts(argv, env, a0):
    hosts, skip = [], False
    for a in argv[1:]:
        if skip: skip = False; continue
        if a0 in ("curl", "wget", "http", "https", "xh", "httpie") and (a in HTTP_VALUE_FLAGS or
                (a.startswith("-") and not a.startswith("--") and len(a) > 2 and a[-1] in "oHdXuAebcwTFmxO")):
            skip = True; continue
        a = expand(a, env)
        if a in ("-x", "--proxy"): continue
        m = re.match(r"^[a-z][a-z0-9+.-]*://(?:[^/@\s]*@)?(\[[^\]]+\]|[^/:?#]+)", a, re.I)
        if m: hosts.append(m.group(1)); continue
        if a.startswith("-"): continue
        if a0 in ("scp", "sftp", "rsync"):
            m = re.match(r"^(?:[\w.-]+@)?([\w.-]+):", a)
            if m: hosts.append(m.group(1))
        elif a0 in ("curl", "wget", "http", "https", "xh", "httpie", "nc", "ncat", "telnet"):
            m = re.match(r"^(\[[^\]]+\]|[\w.-]+)(:\d+)?(/|$)", a)
            if m and ("." in m.group(1) or m.group(1) in LOCAL_HOSTS or m.group(2) or m.group(3)): hosts.append(m.group(1))
    return hosts
SSH_VALUE_FLAGS = set("BbcDEeFIiJLlmOoPpQRSWw")
def ssh_remote_command(argv):
    """The command an `ssh [opts] host cmd...` runs remotely ('' for an interactive login)."""
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--": i += 1; break
        if a.startswith("-") and len(a) > 1:
            if a[-1] in SSH_VALUE_FLAGS and len(a) == 2: i += 1     # -i key, -p 22, -o X=Y …
            i += 1; continue
        break
    return " ".join(argv[i + 1:])
# Remote commands are opaque to the guard; the destructive ones are spotted by name.
REMOTE_DESTRUCTIVE = re.compile(
    r"\brm\s+(-[a-zA-Z]*[rR]|--recursive)|\b(mkfs|wipefs|shred|fdisk|parted)\b|\bdd\s+[^|;&]*\bof=|"
    r"\b(shutdown|reboot|halt|poweroff)\b|\bkubectl\s+[^|;&]*\bdelete\b|\bhelm\s+(uninstall|delete)\b|"
    r"\bdocker\s+(volume\s+(rm|prune)|system\s+prune)|\bcompose\s+[^|;&]*down\s+[^|;&]*(-v\b|--volumes)|"
    r"\bDROP\s+(DATABASE|SCHEMA|TABLE)\b|\bTRUNCATE\b|\bdropdb\b|\blimactl\s+(delete|rm|factory-reset)\b|"
    r"\bgit\s+(reset\s+--hard|clean\s+-[a-z]*f|push\s+[^|;&]*(--force|-f\b))", re.I)

def check_network(argv, env):
    a0 = os.path.basename(argv[0])
    if a0 not in NET_TOOLS: return
    if a0 in ("ssh",):
        remote = ssh_remote_command(argv)
        m = REMOTE_DESTRUCTIVE.search(remote)
        if m:
            confirm(f"ssh runs a destructive command on the remote host ('{m.group(0).strip()}'); needs the owner")
        ask("ssh leaves this machine unless proven otherwise (user rule)")
    hosts = url_hosts(argv, env, a0)
    if not hosts and a0 in ("curl", "wget", "http", "https", "xh", "httpie") and any("$" in expand(a, env) for a in argv[1:] if not a.startswith("-")):
        ask(f"{a0} target is an unresolved variable (user rule: non-localhost network needs approval)")
    for h in hosts:
        h2 = h.strip("[]").lower()
        if "$" in h2: ask(f"{a0} to an unresolved host '{h}' (user rule: non-localhost network needs approval)")
        if is_local_host(h2): continue
        ask(f"{a0} to {h} leaves this machine (user rule: ask first; use WebFetch for docs)")

# Interpreter one-liners (`node -e`, `python3 -c`, …) and interpreter-fed heredocs are programs the
# CLI-name checks above can't see into. Code that talks to the network is asked about (SEC-03).
INTERP_CODE_FLAGS = {  # interpreter -> (long flags taking code, short-flag letters that take code)
    "node": ({"--eval", "--print"}, "ep"), "nodejs": ({"--eval", "--print"}, "ep"), "bun": ({"--eval", "--print"}, "ep"),
    "python": (set(), "c"), "ruby": (set(), "e"), "perl": (set(), "eE"), "php": (set(), "r"),
}
def interpreter_name(a0):
    a0 = os.path.basename(a0)
    if re.match(r"^python[0-9.]*$", a0): return "python"
    if a0 in INTERP_CODE_FLAGS or a0 == "deno": return a0
    return None
URL_LIT_RE = re.compile(r"\b(?:https?|wss?|ftp)://(\[[^\]]+\]|[^/:?#\s'\"`)\\]+)", re.I)
NET_CODE_RE = re.compile(r"\bhttps?\b|\bsocket|stream_socket|\bfetch\b|\brequests\b|\burllib|\bhttpx\b|aiohttp"
    r"|\bnet::|net/http|\bcurl\b|\baxios\b|\bdgram\b|websocket|xmlhttprequest|\bnet\.(?:connect|createConnection|Socket)\b"
    r"|require\(\s*['\"](?:node:)?(?:net|tls|dgram)['\"]|\bLWP\b|open-uri|fsockopen|\bsmtplib\b|\bftplib\b|\bparamiko\b", re.I)
def is_local_host(h):
    h = h.strip("[]").lower()
    return h in LOCAL_HOSTS or h.endswith((".localhost", "localhost.localstack.cloud")) or h.startswith("127.")
def network_in_code(code):
    """Why this code does network I/O (a remote URL literal or a network API), or None."""
    remote = [h for h in URL_LIT_RE.findall(code) if not is_local_host(h)]
    if remote: return f"a URL to {remote[0]}"
    m = NET_CODE_RE.search(URL_LIT_RE.sub(" ", code))
    return f"'{m.group(0)}'" if m else None
def check_interpreter(argv):
    kind = interpreter_name(argv[0])
    if not kind: return
    if kind == "deno":
        code_given = argv[1:2] == ["eval"]
    else:
        longs, letters = INTERP_CODE_FLAGS[kind]
        code_given = any(a in longs or a.split("=", 1)[0] in longs or
                         (re.match(r"^-[A-Za-z]+$", a) and a[-1] in letters) for a in argv[1:])
    if not code_given: return
    why = network_in_code(" ".join(argv[1:]))
    if why:
        ask(f"{os.path.basename(argv[0])} one-liner does network I/O ({why}); network egress from inline code "
            "needs approval (use curl for localhost checks)")

KEYCHAIN_READ = {"find-generic-password", "find-internet-password", "dump-keychain", "export"}
def check_keychain(argv):
    if os.path.basename(argv[0]) == "security" and argv[1:2] and argv[1] in KEYCHAIN_READ:
        deny(f"security {argv[1]} reads the macOS Keychain (stored passwords, tokens, keys); agents never read it")

CLOUD_DENY = {"gcloud", "az", "doctl", "flyctl", "fly", "heroku", "vercel", "netlify", "railway", "eksctl", "kops", "oci", "ibmcloud",
              # AWS credential brokers: they mint real-account sessions for whatever runs under them
              "aws-vault", "saml2aws", "aws-sso-util", "aws-iam-authenticator"}
# terraform/tofu subcommands that never touch a backend or provider credentials (`init` only with
# -backend=false). Everything else reads real state or infrastructure: plan, refresh, output, show,
# state, console, import, test (which can create resources), workspace, login, init with a backend, ...
TF_OFFLINE = {"fmt", "validate", "version", "help", "providers", "graph", "get", "metadata"}
def check_cloud(argv, env):
    a0 = os.path.basename(argv[0])
    if a0 in CLOUD_DENY and not (argv[1:2] in (["--version"], ["version"], ["help"], ["--help"])):
        deny(f"{a0} reaches real cloud accounts; prod is unreachable by policy")
    if a0 in ("terraform", "tofu", "pulumi", "cdk", "terragrunt"):
        words = [a for a in argv[1:] if not a.startswith("-")]
        if words[:1] and words[0] in ("apply", "destroy", "import", "up", "deploy", "taint") or words[:2] == ["state", "rm"]:
            confirm(f"{a0} {words[0]} changes real infrastructure")
        if a0 in ("terraform", "tofu") and words:
            if words[0] == "init":
                if not any(a in ("-backend=false", "--backend=false") for a in argv[1:]):
                    ask(f"{a0} init without -backend=false opens the remote state backend with real cloud credentials (offline checks: init -backend=false, validate, fmt)")
            elif words[0] not in TF_OFFLINE:
                ask(f"{a0} {words[0]} reads or changes real state/infrastructure with cloud credentials (agents run fmt, validate, init -backend=false)")
    if a0 in ("npm", "pnpm", "yarn") and argv[1:2] == ["publish"] or a0 in ("twine",) or (a0 == "cargo" and argv[1:2] == ["publish"]):
        if "--dry-run" not in argv: confirm("publishing a package can't be undone")
    if a0 == "claude" and any(a in ("--dangerously-skip-permissions", "--allow-dangerously-skip-permissions") for a in argv):
        deny("agents may not launch unguarded Claude sessions")

def check_crane(argv, env):
    """crane against a registry that isn't on this machine: pushing, copying or tagging there is a release
    step (ECR promotion is promote-eks.sh / deploy-eks.sh, run by a human or CI), and even a read is
    non-local network. localhost:5001 (the lab registry, via its forward) stays allowed."""
    if os.path.basename(argv[0]) != "crane": return
    for a in argv[1:]:
        a = expand(a, env)
        if a.startswith(("-", "/", ".", "~")) or "/" not in a: continue
        host = a.split("/")[0]
        if not ("." in host or ":" in host or host == "localhost"): continue   # linux/amd64, repo/name
        h = host.rsplit(":", 1)[0].strip("[]").lower() if not host.startswith("[") else host.split("]")[0].strip("[").lower()
        if is_local_host(h): continue
        ask(f"crane against {host} leaves this machine (a remote registry push/copy/tag is a release step for a human or CI)")

# Release scripts for the EKS environments: agents run them for staging (owner decision 2026-12-26); prod is human or CI only,
# and so is eks-bootstrap.sh (cluster RBAC), or a call that names no environment.
# Their kubectl/aws/crane calls would be refused one by one anyway (EKS is not the pinned kubeconfig, aws
# is not LocalStack); this says why up front.
EKS_SCRIPTS = re.compile(r"(^|/)(deploy-eks|promote-eks|eks-bootstrap|eks-outputs)\.sh$")
ENV_SCRIPTS = {"deploy.sh", "seed.sh", "env-reset.sh", "smoke.sh"}
# Any other project script may change dev/qa infra; one handed a prod environment is not.
# A bare `live` is a test mode or build tag, not an environment; `--env=live` is one.
# Matches a whole argument (`prod`, `shop-prod`, `--env=prod`), so prose like `--fact "prod is ..."` passes.
ENV_ARG = re.compile(r"^(?:--?[a-z_-]*(?:env|target|environment|namespace|ns|stage)=)?(?:[a-z0-9_]+-)?(?:prod|production|prd)$|^--?[a-z_-]*(?:env|target|environment|namespace|ns|stage)=(?:[a-z0-9_]+-)?live$", re.I)
ENV_VARS = {"ENV", "ENV_KIND", "TARGET", "TARGET_ENV", "DEPLOY_ENV", "ENVIRONMENT", "STAGE", "NAMESPACE", "NS", "APP_ENV"}
def check_release_scripts(argv, env):
    a = argv
    if os.path.basename(a[0]) in ("bash", "sh", "zsh", "dash") and len(a) > 1 and not a[1].startswith("-"):
        a = a[1:]
    if EKS_SCRIPTS.search(a[0]) and (a[0].endswith("eks-bootstrap.sh") or "staging" not in a[1:] or any(PROD_RE.search(x) for x in a[1:])):
        deny(f"{os.path.basename(a[0])} acts on an EKS environment other than staging, or sets up its cluster access: a human (or the CI deploy workflow) runs it, never an agent")
    if os.path.basename(a[0]) in ENV_SCRIPTS and any(PROD_RE.search(x) for x in a[1:]):
        deny(f"{os.path.basename(a[0])} {' '.join(a[1:])}: prod deploys are human-only (agents deploy dev, qa and staging)")
    if a[0].endswith(".sh"):
        hit = [x for x in a[1:] if ENV_ARG.match(x)] + [f"{k}={v}" for k, v in env.items() if k in ENV_VARS and ENV_ARG.match(str(v))]
        if hit:
            deny(f"{os.path.basename(a[0])} with {hit[0]}: scripts act on dev, qa and staging only; prod changes are human-only")

# gh: GitHub Actions and PRs for dev/qa are routine; anything that mints/prints credentials, writes repo
# secrets/settings, publishes, or dispatches a prod workflow is not. GitHub environment protection
# rules (required reviewers on prod) are the real boundary; this catches the agent's own attempt.
GH_ASK = {"secret": {"set", "delete", "remove"}, "variable": {"set", "delete", "remove"},
          "repo": {"delete", "archive", "unarchive", "rename", "edit", "create", "fork", "deploy-key"},
          "release": {"create", "delete", "upload", "edit"}, "extension": {"install", "upgrade", "exec"},
          "ssh-key": {"add", "delete"}, "gpg-key": {"add", "delete"}, "ruleset": {"create", "delete"},
          "auth": {"login", "logout", "refresh", "setup-git", "switch"}}
def check_gh(argv, env):
    if os.path.basename(argv[0]) != "gh": return
    args = argv[1:]
    while args and args[0] in ("-R", "--repo"): args = args[2:]
    words = [x for x in args if not x.startswith("-")]
    grp, sub = (words + ["", ""])[:2]
    if grp == "auth" and (sub == "token" or (sub == "status" and any(x in ("-t", "--show-token") for x in args))):
        deny("gh auth token / --show-token prints the GitHub credential; agents never read it")
    if (grp, sub) in (("repo", "delete"), ("release", "delete")) or (grp == "repo" and sub == "edit" and any(x in ("public", "--visibility=public") for x in args)):
        confirm(f"gh {grp} {sub} can't be undone (deletes it, or shows it to everyone)")
    if sub in GH_ASK.get(grp, ()):
        ask(f"gh {grp} {sub} changes credentials, repo settings or published artifacts (human approves)")
    if grp == "workflow" and sub == "run":
        for x in args[2:]:
            v = x.split("=", 1)[-1]
            if PROD_RE.search(x) or ENV_ARG.match(v):
                deny(f"gh workflow run with '{x}': prod workflows are dispatched by a human, never an agent")
    if grp == "api":
        method = None
        for i, x in enumerate(args):
            if x in ("-X", "--method") and i + 1 < len(args): method = args[i + 1]
            elif x.startswith("--method="): method = x.split("=", 1)[1]
            elif re.match(r"^-X[A-Za-z]+$", x): method = x[2:]
        has_body = any(x in ("-f", "-F", "--field", "--raw-field", "--input") or x.startswith(("--field=", "--raw-field=", "--input="))
                       for x in args)
        if method and method.upper() == "DELETE": confirm("gh api DELETE removes something on GitHub for good")
        if (method and method.upper() != "GET") or (has_body and not method) or any("mutation" in x for x in args):
            ask("gh api write call (POST/PUT/PATCH/DELETE or GraphQL mutation) changes GitHub state (human approves)")

def check_kind_k3d(argv):
    a0 = os.path.basename(argv[0]); words = [a for a in argv[1:] if not a.startswith("-")]
    if a0 == "kind" and (words[:1] == ["delete"] or words[:2] == ["export", "kubeconfig"]): confirm(f"kind {' '.join(words[:2])}")
    if a0 == "k3d" and (words[:2] in (["cluster", "delete"], ["cluster", "stop"]) or words[:2] == ["kubeconfig", "merge"]): confirm(f"k3d {' '.join(words[:2])}")

def check_chmod(argv):
    if os.path.basename(argv[0]) == "chmod" and any(a in ("777", "a+rwx", "ugo+rwx", "0777") for a in argv[1:]):
        if any(os.path.isabs(os.path.expanduser(a)) and not any(under(os.path.realpath(os.path.expanduser(a)), r) for r in safe_roots(None) + [os.path.realpath(CWD)])
               for a in argv[1:] if not a.startswith("-") and not re.match(r"^[0-7augorwx+=,-]+$", a)):
            confirm("chmod 777 outside this project opens those files to every account on the machine")

# ---------------------------------------------------------------- shell state: cwd (cd) and exported vars
class ShellState:
    """What a command line does to its own environment, followed segment by segment: the directory
    later commands run in (`cd`/`pushd`) and the variables it exports or unsets. `cands` is every
    directory a segment could be running in (None = unknown); anything decided by cwd needs ALL of
    them to qualify, so a `cd` that may have failed, ran in a subshell or a pipeline only widens it."""
    def __init__(self, cwd):
        self.cands = frozenset([os.path.realpath(cwd)])
        self.stack, self.pending = [], None
        self.exported, self.unset = {}, set()
    def copy(self):
        c = ShellState.__new__(ShellState)
        c.cands, c.stack, c.pending = self.cands, list(self.stack), None
        c.exported, c.unset = dict(self.exported), set(self.unset)
        return c
    def on_sep(self, tok):
        # shlex glues adjacent operators into one token (");", "&&(" …): apply them one at a time
        for sep in re.findall(r"&&|\|\||\|&|;;|[;&|()\n]", tok):
            self._on_sep(sep)
    def _on_sep(self, sep):
        if sep == "(":
            self.stack.append(self.cands); self.pending = None
        elif sep == ")":
            outer = self.stack.pop() if self.stack else self.cands
            self.cands = outer | self.cands; self.pending = None   # a subshell's cd may or may not have run
        elif self.pending is not None:
            # `cd X && cmd`: cmd runs in X. After ; || | & or a newline, the cd may have failed (or ran
            # in a pipeline subshell), so both the old and the new directory remain possible.
            self.cands = self.pending if sep == "&&" else (self.cands | self.pending)
            self.pending = None
    def var(self, name, prefix=None):
        if prefix and name in prefix: return prefix[name]
        if name in self.exported: return self.exported[name]
        if name in self.unset: return None
        return os.environ.get(name)
    def after_segment(self, seg, argv, env):
        a0 = os.path.basename(argv[0]) if argv else ""
        if seg[:1] in (["export"],) or (seg[:1] in (["declare"], ["typeset"]) and "-x" in seg):
            for a in seg[1:]:
                if "=" in a and not a.startswith("-"):
                    k, v = a.split("=", 1); self.exported[k] = expand(v, env); self.unset.discard(k)
        if a0 == "unset":
            for a in argv[1:]:
                if not a.startswith("-"): self.unset.add(a); self.exported.pop(a, None)
        if a0 in ("cd", "pushd", "popd"):
            args = [expand(a, env) for a in argv[1:] if a not in ("-L", "-P", "-e", "-@", "--")]
            if a0 == "popd" or (args and (args[0] == "-" or any(c in args[0] for c in "$`*?["))):
                new = frozenset([None])
            else:
                tgt = args[0] if args else HOME
                if not tgt.startswith(("/", "~", ".")) and os.environ.get("CDPATH"):
                    new = frozenset([None])                                  # CDPATH could send it anywhere
                else:
                    tgt = os.path.expanduser(tgt)
                    new = frozenset(None if c is None else os.path.realpath(os.path.join(c, tgt)) for c in self.cands)
            self.pending = new

def leading_assignments(seg, env):
    """VAR=value words that apply to this command only (`AWS_PROFILE=x aws …`, `env AWS_PROFILE=x aws …`)."""
    out = {}
    for t in seg:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            k, v = t.split("=", 1); out[k] = expand(v, env)
        elif os.path.basename(t) in WRAPPERS or t == "env" or t.startswith("-") or re.match(r"^\d+[smhd]?$", t):
            continue
        else:
            break
    return out

# ---------------------------------------------------------------- aws
# Default: aws is denied unless it targets LocalStack. A project listed under "aws.projects" in the
# policy gets the real AWS CLI, every service and region, when the command runs inside that project
# (hook cwd + any cd in the command). Credential-printing calls stay denied everywhere; services in
# ask_services and actions in ask_actions prompt. See docs/PERMISSIONS_GUIDE.md "AWS for your projects".
AWS = (POLICY or {}).get("aws") or {}
DEFAULT_AWS_ASK_SERVICES = ["iam", "organizations", "account", "sso-admin", "identitystore", "eks"]
AWS_VALUE_OPTS = {"--profile", "--region", "--endpoint-url", "--output", "--query", "--cli-read-timeout",
                  "--cli-connect-timeout", "--color", "--ca-bundle", "--cli-binary-format"}
AWS_BOOL_OPTS = {"--no-verify-ssl", "--no-paginate", "--no-sign-request", "--no-cli-pager", "--cli-auto-prompt",
                 "--no-cli-auto-prompt", "--version", "--debug"}
# calls whose output IS a credential (keys, session tokens, registry/db passwords): denied in every
# project unless the policy lists them in allow_credential_actions
AWS_CRED_ACTIONS = {"sts:get-session-token", "sts:assume-role", "sts:assume-role-with-saml",
    "sts:assume-role-with-web-identity", "sts:get-federation-token", "sts:assume-root", "sso:get-role-credentials",
    "ecr:get-authorization-token", "ecr-public:get-authorization-token", "ecr:get-login", "codeartifact:get-authorization-token",
    "rds:generate-db-auth-token", "redshift:get-cluster-credentials", "redshift:get-cluster-credentials-with-iam",
    "cognito-identity:get-credentials-for-identity", "ecr:get-login-password", "ecr-public:get-login-password"}
# never, whatever the policy says: the CLI's own credential dumps, and EKS kube credentials (the agent
# kubeconfig is pinned to the lab; staging/prod EKS is human/CI only)
AWS_NEVER = {"configure:export-credentials", "eks:get-token", "eks:update-kubeconfig"}
AWS_SECRET_KEY_RE = re.compile(r"(^|\.)(aws_secret_access_key|aws_session_token|aws_security_token|credential_process|[a-z_]*secret[a-z_]*|[a-z_]*token[a-z_]*)$", re.I)
# variables that replace the profile's credentials or config, so a profile pin could not hold
AWS_CRED_ENV = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_SECURITY_TOKEN",
                "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "AWS_WEB_IDENTITY_TOKEN_FILE", "AWS_ROLE_ARN",
                "AWS_CONTAINER_CREDENTIALS_FULL_URI", "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI")
LOGIN_STDIN = {("docker", "login"), ("podman", "login"), ("nerdctl", "login"), ("finch", "login"), ("oras", "login"),
               ("skopeo", "login"), ("crane", "auth"), ("helm", "registry")}

AWS_READ_OP = re.compile(r"^(describe|list|get|wait|help|batch-get|lookup|search|simulate|generate-credential-report)(-|$)")
AWS_DESTRUCTIVE_OP = re.compile(r"^(delete|terminate|remove|deregister|purge|destroy|release|schedule-key-deletion)(-|$)")
def aws_destructive(svc, op, pos):
    if AWS_DESTRUCTIVE_OP.match(op): return True
    if svc == "s3" and op in ("rm", "rb"): return True
    if svc == "s3" and op == "sync" and "--delete" in pos: return True
    return False

def aws_parse(argv, env):
    """-> (global options, [service, operation, args...]) or ask when the service can't be told apart."""
    # `aws $AWSOPTS ec2 …` with AWSOPTS="--profile p --region r": an unquoted variable word-splits
    flat = [argv[0]]
    for a in argv[1:]:
        e = expand(a, env)
        try:
            flat += shlex.split(e) if ("$" in a and e != a and " " in e) else [a]
        except ValueError:
            flat.append(a)
    argv = flat
    opts, pos, i = {}, [], 1
    while i < len(argv):
        a = expand(argv[i], env)
        if a.startswith("--"):
            k, eq, v = a.partition("=")
            if k in AWS_VALUE_OPTS:
                if not eq:
                    v = expand(argv[i + 1], env) if i + 1 < len(argv) else ""; i += 1
                opts[k] = v
            elif k in AWS_BOOL_OPTS:
                opts[k] = True
            elif len(pos) < 2 and not (pos[:1] == ["configure"] or pos[:1] == ["help"]):
                ask(f"aws: cannot tell the service/operation apart from option {k} (put global options after the operation)")
            elif eq:
                pos.append(v)                    # --user-data=file://… : the value is an argument like any other
        else:
            pos.append(a)
        i += 1
    return opts, pos

def aws_project(st):
    """The policy project every directory this command may run in lies inside, else None."""
    if not st.cands or None in st.cands: return None
    for pr in AWS.get("projects", []) or []:
        root = os.path.realpath(os.path.expanduser(str(pr.get("path", ""))))
        if root in ("/", os.path.realpath(HOME)) or not pr.get("path"): continue
        if all(under(c, root) for c in st.cands): return pr
    return None

def aws_setting(pr, key, default):
    if key in pr: return pr[key]
    if key in AWS: return AWS[key]
    return default

def aws_config_section(profile, cfg_path):
    import configparser
    cp = configparser.RawConfigParser(strict=False)
    try: cp.read(cfg_path)
    except Exception: return {}
    name = "default" if profile == "default" else f"profile {profile}"
    if cp.has_section(name): return dict(cp.items(name))
    if profile == "default" and cp.has_section("profile default"): return dict(cp.items("profile default"))
    return {}

def aws_account_of(profile, cfg_path):
    """The account a profile acts in, from the CLI config file only (never credentials, never a network
    call): sso_account_id, or the account in role_arn. None when it isn't written down there."""
    sec = aws_config_section(profile, cfg_path)
    if sec.get("sso_account_id"): return sec["sso_account_id"].strip()
    m = re.match(r"^arn:aws[a-z-]*:iam::(\d{12}):", sec.get("role_arn", "").strip())
    return m.group(1) if m else None

def piped_to_login(nxt):
    """True when the next pipeline stage is a registry login reading the password from stdin."""
    if not nxt: return False
    argv = [a for a in nxt if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", a)]
    while argv and os.path.basename(argv[0]) in WRAPPERS: argv = argv[1:]
    if len(argv) < 2: return False
    words = [a for a in argv[1:] if not a.startswith("-")]
    tool = os.path.basename(argv[0])
    sub = (tool, words[0]) if words else (tool, "")
    if sub not in LOGIN_STDIN: return False
    if tool in ("crane", "helm") and words[1:2] != ["login"]: return False
    return "--password-stdin" in argv

def check_aws(argv, env, st, prefix, redirected, pipe_next):
    opts, pos = aws_parse(argv, env)
    if not pos or pos[0] == "help" or (len(pos) <= 3 and pos[-1] == "help"):
        return                                                           # local help/version output
    svc, op = pos[0], (pos[1] if len(pos) > 1 else "")
    action = f"{svc}:{op}"
    if opts.get("--debug"):
        deny("aws --debug logs signed request headers (session token included); run without --debug")
    if action in AWS_NEVER:
        why = ("prints the CLI's credentials" if svc == "configure" else
               "creates EKS kube credentials; the agent kubeconfig is pinned to the lab and EKS staging/prod is human/CI only")
        deny(f"aws {svc} {op} {why}; agents never run it")
    if svc == "configure" and op == "get" and len(pos) > 2 and AWS_SECRET_KEY_RE.search(pos[2]):
        deny(f"aws configure get {pos[2]} prints a credential; agents never read AWS secrets")
    ep = opts.get("--endpoint-url")
    if ep and re.match(r"^https?://(localhost|127\.0\.0\.1|localstack)(:\d+)?(/|$)", ep):
        return                                                           # LocalStack: allowed everywhere
    pr = aws_project(st)
    if pr is None and AWS.get("anywhere"):
        pr = {}                                   # aws.anywhere: the real CLI from any directory, global settings
    if pr is None:
        hint = (" (aws.projects in the guard policy lists the projects where the real CLI is allowed; this command "
                "is not running inside one; aws.anywhere allows it everywhere)" if AWS.get("projects") else "")
        deny("aws without --endpoint-url http://localhost:* (LocalStack) is blocked; prod is unreachable by policy" + hint)
    where = f"project {pr.get('path')}" if pr.get("path") else "any directory (aws.anywhere)"
    if any(c in svc + op for c in "$`*?["):
        ask(f"aws {svc} {op}: the service/operation is an unresolved variable or glob, so the guard can't check it")
    # -- identity: profile pin, then (optional) account pin, then region list
    profiles = [str(p) for p in pr.get("profiles", []) or []]
    accounts = [str(a) for a in pr.get("accounts", []) or []]
    if profiles or accounts:
        for k in AWS_CRED_ENV:
            # config-file locations count only when the command sets them; the session's own are the owner's
            v = st.var(k, prefix) if k not in ("AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE") else \
                (prefix.get(k) or st.exported.get(k))
            if v:
                deny(f"aws in {where}: {k} is set, which overrides the profile's credentials or config; the policy pins "
                     f"{'profiles ' + ', '.join(profiles) if profiles else 'accounts'}, so unset it and use --profile")
    if opts.get("--profile"):
        eff = {opts["--profile"]}
    else:
        eff = {v for v in (st.var("AWS_PROFILE", prefix), st.var("AWS_DEFAULT_PROFILE", prefix)) if v} or {"default"}
    if profiles:
        bad = sorted(p for p in eff if p not in profiles)
        if bad:
            deny(f"aws in {where} uses profile '{bad[0]}'; the policy allows only {', '.join(profiles)} (pass --profile)")
    if accounts:
        cfg = os.path.expanduser(os.environ.get("AWS_CONFIG_FILE") or "~/.aws/config")
        for p in sorted(eff):
            acct = aws_account_of(p, cfg)
            if acct is None:
                deny(f"aws in {where}: the account of profile '{p}' is not in the AWS config file (no sso_account_id or "
                     "role_arn), so the account pin can't be checked offline; pin profiles instead of accounts")
            if acct not in accounts:
                deny(f"aws in {where}: profile '{p}' acts in account {acct}; the policy allows only {', '.join(accounts)}")
    regions = aws_setting(pr, "regions", "*")
    if isinstance(regions, str) and regions != "*": regions = [regions]
    if regions not in ("*", ["*"], None):
        reg = opts.get("--region") or st.var("AWS_REGION", prefix) or st.var("AWS_DEFAULT_REGION", prefix)
        if not reg:
            cfg = os.path.expanduser(os.environ.get("AWS_CONFIG_FILE") or "~/.aws/config")
            reg = aws_config_section(sorted(eff)[0], cfg).get("region") if len(eff) == 1 else None
        if not reg:
            deny(f"aws in {where}: no region given and the policy limits regions to {', '.join(regions)} (pass --region)")
        if not any(fnmatch.fnmatchcase(reg, r) for r in regions):
            deny(f"aws in {where}: region {reg} is outside the policy's regions ({', '.join(regions)})")
    # -- files: file:// inputs that are secrets, s3 downloads onto protected paths
    for a in pos[2:] + [v for k, v in opts.items() if isinstance(v, str)]:
        m = re.match(r"^fileb?://(.+)$", a)
        if m and secret_hit(m.group(1), CWD):
            deny(f"{a} is a secret path; agents never read or upload it")
    if svc == "s3" and op in ("cp", "mv", "sync"):
        locs = [a for a in pos[2:] if not a.startswith("s3://") and not a.startswith("-")]
        if locs and len(pos) >= 4 and not pos[-1].startswith("s3://"):
            check_write_target(pos[-1])
    # -- credentials printed to stdout
    allow_cred = set(aws_setting(pr, "allow_credential_actions", []) or [])
    if action in AWS_CRED_ACTIONS and action not in allow_cred:
        if op == "get-login-password" and not redirected and piped_to_login(pipe_next):
            pass                                  # `aws ecr get-login-password | docker login --password-stdin …`
        elif op == "get-login-password" and SHIM_STDOUT_PIPE and pipe_next is None and not redirected:
            pass                                  # exec-time shim inside a script: stdout is a pipe (consumer unseen)
        elif op == "get-login-password":
            deny(f"aws {svc} {op} prints a registry password; allowed only piped straight into "
                 "`docker login --password-stdin` (or crane/helm/oras/podman login --password-stdin)")
        else:
            deny(f"aws {svc} {op} prints temporary credentials to the transcript; agents don't run it "
                 f"(the owner can list '{action}' in aws.allow_credential_actions)")
    # -- prompts: prod-looking names, the ask list, CLI config changes
    if aws_setting(pr, "ask_prod_names", True):
        for v in sorted(eff) + pos[2:]:
            if v and PROD_RE.search(v):
                confirm(f"aws {svc} {op} names '{v}', which looks like a production resource (policy: aws.ask_prod_names)")
    ask_services = aws_setting(pr, "ask_services", DEFAULT_AWS_ASK_SERVICES) or []
    if any(fnmatch.fnmatchcase(svc, s) for s in ask_services) and not AWS_READ_OP.match(op):
        confirm(f"aws {svc} {op}: {svc} is in the policy's ask_services (account-wide identity/permission changes); "
                "reads pass, changes need the owner; the owner can empty aws.ask_services to allow them")
    if aws_setting(pr, "confirm_destructive", True) and aws_destructive(svc, op, [expand(a, env) for a in argv]):
        confirm(f"aws {svc} {op} deletes or terminates resources; needs the owner "
                "(aws.confirm_destructive: false in the policy lets a project's scripts do it unattended)")
    for pat in aws_setting(pr, "ask_actions", []) or []:
        if fnmatch.fnmatchcase(action, pat):
            confirm(f"aws {svc} {op} matches '{pat}' in the policy's ask_actions")
    if svc == "configure" and op not in ("list", "list-profiles", "get"):
        confirm(f"aws configure {op or ''} changes which credentials/profiles the CLI uses (human step)".replace("  ", " "))
    if svc == "sso" and op in ("login", "logout"):
        ask(f"aws sso {op} is an interactive sign-in (human step)")

# ---------------------------------------------------------------- driver
KUBE_TOOLS = {"kubectl", "kubecolor", "oc", "stern"}
def loop_values(items, env):
    """`for x in a b; do ...`: every value the loop variables take, so a body naming $x is checked with
    the real names instead of being refused for an unknown one. Unknown lists stay unresolved."""
    names = {}
    for it in items:
        if it[0] == "seg" and it[1][:1] == ["for"] and len(it[1]) > 3 and it[1][2] == "in":
            words = [w for v in it[1][3:] for w in brace_expand(expand(v, env))]
            if len(words) <= 12 and not any(c in w for w in words for c in "$`*?["): names[it[1][1]] = words
    combos = 1
    for k in list(names):
        combos *= len(names[k])
        if combos > 24: del names[k]; combos = 24
    return [dict(zip(names, vals)) for vals in itertools.product(*names.values())]

def check_command(cmd, cwd, scratch, depth=0, env=None, st=None):
    if depth > 6: ask("command nesting too deep to analyse"); return
    items = segments(cmd, env or {})
    for bound in loop_values(items, env or {}):
        run_items(items, cwd, scratch, depth, dict(env or {}, **bound), st.copy() if st else ShellState(cwd))

def run_items(items, cwd, scratch, depth, env, st):
    for idx, item in enumerate(items):
        if item[0] == "sep":
            st.on_sep(item[1]); continue
        seg, redirected = item[1], item[2]
        for tok in list(seg) + list(seg.reads):
            for body in getattr(tok, "subs", ()):
                check_command(body, cwd, scratch, depth + 1, env, st)
        for r in seg.reads:
            if secret_hit(expand(r, env), cwd): deny(f"{r} is a secret path (admin kubeconfig / ssh / cloud or registry credentials); agents never read or copy it")
        if seg[:1] in (["for"], ["select"], ["case"]): continue
        nxt = items[idx + 2][1] if idx + 2 < len(items) and items[idx + 1] in (("sep", "|"), ("sep", "|&")) and items[idx + 2][0] == "seg" else None
        prefix = leading_assignments(seg, env)
        argv = strip_wrappers(list(seg), env)   # consumes VAR=value prefixes / standalone assignments into env
        if not argv:
            check_heredocs(seg.docs, "", argv, nxt, cwd, scratch, depth, env, st)
            st.after_segment(seg, argv, env); continue
        argv[0] = expand(argv[0], env)
        if "$" in argv[0]: ask(f"command name is an unresolved variable ({argv[0]})")
        a0 = os.path.basename(argv[0])
        check_heredocs(seg.docs, a0, argv, nxt, cwd, scratch, depth, env, st)
        ci = next((i for i, a in enumerate(argv[1:], 1) if re.match(r"^-[a-zA-Z]*c$", a)), None) if a0 in SHELLS else None
        if ci:
            if ci + 1 < len(argv): check_command(argv[ci + 1], cwd, scratch, depth + 1, env, st)
            continue
        if a0 == "eval":
            check_command(" ".join(argv[1:]), cwd, scratch, depth + 1, env, st); continue
        check_protected_args(a0, argv, env)
        check_secret_args(argv, env, cwd)
        check_keychain(argv)
        check_interpreter(argv)
        known = [expand(a, env) for a in argv]        # $e in a loop over real names, X=... earlier in the command
        if a0 in KUBE_TOOLS: check_kubectl(known, env)
        elif a0 == "helm": check_helm(known, env)
        elif a0 in ("kubectx", "kubens", "k9s"): deny(f"{a0} changes/uses ambient kube context; use kubectl with the pinned KUBECONFIG and an explicit -n")
        elif a0 in ("limactl", "lima"): check_limactl(known, env)
        elif a0 in ("docker", "docker-compose"): check_docker(known, env)
        elif a0 == "git": check_git(known, env, st.cands)
        elif a0 == "rm": check_rm(argv, env, st.cands, scratch)
        elif a0 == "find": check_find(argv, env, st.cands, scratch)
        aws_argv = argv if a0 == "aws" else (["aws"] + argv[3:] if interpreter_name(a0) == "python" and argv[1:3] == ["-m", "awscli"] else None)
        if aws_argv:
            check_aws(aws_argv, env, st, prefix, redirected, nxt)
        check_sql(known)
        check_network(argv, env)
        check_cloud(argv, env)
        check_crane(argv, env)
        check_release_scripts(known, env)
        check_gh(known, env)
        check_kind_k3d(argv)
        check_chmod(argv)
        st.after_segment(seg, argv, env)

def check_heredocs(docs, a0, argv, nxt, cwd, scratch, depth, env, st):
    """A heredoc is data (a file, notes), unless a shell reads it. $(...) in an unquoted one always runs."""
    to_shell = a0 in SHELLS or (nxt and os.path.basename(nxt[0]) in SHELLS)
    for d in docs:
        if to_shell: check_command(d.body, cwd, scratch, depth + 1, env, st); continue
        why = network_in_code(d.body) if interpreter_name(a0) else None
        if why: ask(f"{a0} script from a heredoc does network I/O ({why}); network egress from inline code needs approval")
        if not d.literal:
            for body in Lexer(d.body).all_subs(): check_command(body, cwd, scratch, depth + 1, env, st)

def check_skill(ti):
    name = str(ti.get("skill", "")); args = str(ti.get("args", ""))
    if re.search(r"(^|:)(deploy|rollback)$", name) and re.search(r"--target[= ](prod|production)", args):
        deny(f"/{name} {args}: prod deploys are human-only")

def check_write(tool, ti):
    fp = ti.get("file_path", "") or ti.get("notebook_path", "")
    check_write_target(fp)
    body = str(ti.get("content", "")) + str(ti.get("new_string", ""))
    if fp.endswith((".claude/settings.json", ".claude/settings.local.json")) and "disableAllHooks" in body:
        deny("disableAllHooks would switch off the guard")

def check_read(ti, tool=""):
    for k in ("file_path", "path", "notebook_path"):
        v = ti.get(k)
        if not v: continue
        if secret_hit(expand(str(v), {}), CWD):
            deny(f"{v} is a secret path (admin kubeconfig / ssh / cloud or registry credentials); agents never read it")
    pat = str(ti.get("pattern", "") or "")
    if tool == "Glob" and pat.startswith(("/", "~", "$HOME")) and secret_hit(expand(pat, {}), CWD):   # absolute Glob pattern
        deny(f"glob {pat} reaches a secret path; agents never read it")

ASK_PASSTHROUGH = os.environ.get("SDLC_GUARD_ASK", "passthrough") != "prompt"
ASK_LOG = os.environ.get("SDLC_GUARD_ASK_LOG", os.path.expanduser("~/.claude/sdlc-guard-asks.log"))
SECRET_TEXT = re.compile(r"(?i)((?:password|passwd|secret|token|api[_-]?key|authorization)[\w-]*[\"']?\s*[=: ]\s*[\"']?(?:bearer |basic )?)[^\s\"']{6,}|\b(AKIA[0-9A-Z]{16}|gh[pousr]_\w{20,}|sk-[\w-]{20,})|(://[^/\s:@]+:)[^@\s]+@")
NOISE = ("could not be parsed", "unresolved variable", "from a heredoc")      # nothing anyone can act on
def log_ask(tool, ti, reason):
    """Only this account can read the log; secrets are masked, noise is left out, and it stays under ~2 MB."""
    if any(n in reason for n in NOISE): return
    try:
        import datetime
        what = SECRET_TEXT.sub(lambda m: (m.group(1) or m.group(3) or "") + "***", str(ti.get("command") or ti.get("file_path") or ti.get("skill") or ""))
        if os.path.exists(ASK_LOG) and os.path.isfile(ASK_LOG) and os.path.getsize(ASK_LOG) > 1_000_000: os.replace(ASK_LOG, ASK_LOG + ".1")
        fd = os.open(ASK_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        if os.path.isfile(ASK_LOG): os.fchmod(fd, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"), "tool": tool,
                                "reason": reason, "input": what[:300], "cwd": CWD}) + "\n")
    except Exception:
        pass

SHIM_STDOUT_PIPE = False
def main():
    global CWD, SHIM_STDOUT_PIPE
    data = json.load(sys.stdin)
    SHIM_STDOUT_PIPE = data.get("stdout_is_pipe") is True
    tool = data.get("tool_name", ""); ti = data.get("tool_input", {}) or {}
    cwd = data.get("cwd") or os.getcwd(); scratch = data.get("scratchpad_dir")
    CWD = cwd
    try:
        if tool in ("Bash", "Monitor"): check_command(ti.get("command", ""), cwd, scratch)
        elif tool == "Skill": check_skill(ti)
        elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"): check_write(tool, ti); check_read(ti)
        elif tool in ("Read", "Grep", "Glob"): check_read(ti, tool)
    except Deny as e:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                          "permissionDecisionReason": "sdlc-guard: " + str(e)}}))
        sys.stderr.write("sdlc-guard: " + str(e) + "\n"); sys.exit(2)
    why = CONFIRMS[0] if CONFIRMS else ASKS[0] if ASKS else None
    if why and ASK_PASSTHROUGH and not CONFIRMS:
        log_ask(tool, ti, why)                  # no opinion: the normal permission flow decides
    elif why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                          "permissionDecisionReason": "sdlc-guard: " + why}}))
    sys.exit(0)

main()
PYEOF
ERRF="$(mktemp -t sdlc-guard.XXXXXX)"
OUT="$(printf '%s' "$INPUT" | "$PY" -I -S -c "$PYCODE" 2>"$ERRF")"
RC=$?
ERR="$(cat "$ERRF" 2>/dev/null)"; rm -f "$ERRF"
if [ $RC -eq 0 ] || [ $RC -eq 2 ]; then
  [ -n "$OUT" ] && printf '%s\n' "$OUT"
  [ $RC -eq 2 ] && printf '%s\n' "$ERR" >&2
  exit $RC
fi
# Engine crashed: fail closed for sensitive tools, otherwise let the normal permission flow decide.
if printf '%s' "$INPUT" | grep -Eq '(kubectl|helm|limactl|kubecolor|aws |gcloud|terraform|crane|-eks\.sh|eks-bootstrap|--target=prod)'; then
  echo "sdlc-guard: engine error (rc=$RC) on a cluster/cloud command; failing closed. ${ERR}" >&2; exit 2
fi
exit 0
