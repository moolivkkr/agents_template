#!/usr/bin/env bash
# replay-agent.sh: run ONE agent (or one command) from a saved point of a real project, with this checkout's framework.
#
#   replay-agent.sh --project DIR --commit SHA --agent NAME --prompt TEXT [--out DIR] [--name N] [--max-usd 5]
#   replay-agent.sh --project DIR --commit SHA --command "/recon --phase=1" [...]
#
# Works in a throwaway copy (OUT/NAME; the project itself is only read), with the framework of FRAMEWORK (default: this checkout)
# installed inside the copy, never in ~/.claude. Prints one JSON line: time, cost, and what index-usage.py counted.
# Run several at once with & and wait; give each its own --name. Costs real tokens; it isn't part of tests/run-all.sh.
set -euo pipefail
FRAMEWORK="${FRAMEWORK:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
OUT="${TMPDIR:-/tmp}/replay"; COMMIT=HEAD; USD=5; AGENT=""; CMD=""; PROMPT=""; NAME=""; PROJECT=""; MODEL="${REPLAY_MODEL:-claude-opus-5-6}"
while [ $# -gt 0 ]; do case "$1" in
  --project) PROJECT=$(cd "$2" && pwd);; --commit) COMMIT=$2;; --agent) AGENT=$2;; --prompt) PROMPT=$2;; --command) CMD=$2;;
  --out) OUT=$2;; --name) NAME=$2;; --max-usd) USD=$2;; *) echo "unknown option $1" >&2; exit 2;; esac; shift 2; done
[ -n "$PROJECT" ] && { [ -n "$AGENT" ] && [ -n "$PROMPT" ] || [ -n "$CMD" ]; } || { sed -n 2,10p "$0" >&2; exit 2; }
NAME=${NAME:-${AGENT:-$(tr -cs 'a-z0-9' '-' <<<"$CMD" | sed 's/^-//;s/-$//')}}
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd -P); W="$OUT/$NAME"
[ ! -e "$W" ] || { echo "$W exists: choose another --name or --out" >&2; exit 2; }
sha=$(git -C "$FRAMEWORK" rev-parse --short HEAD)$(git -C "$FRAMEWORK" diff --quiet HEAD -- .claude scripts || echo "-$(git -C "$FRAMEWORK" diff HEAD -- .claude scripts | shasum | cut -c1-6)")
BASE="$OUT/.base-$sha"
# one installed copy per framework version, shared by all replays of it
until [ -e "$BASE/ready" ]; do
  if mkdir "$BASE" 2>/dev/null; then
    ( cd "$FRAMEWORK" && mkdir "$BASE/home" && HOME="$BASE/home" ./install.sh && HOME="$BASE/home" ./new-project.sh p "$BASE" ) >"$BASE/log" 2>&1 || { tail "$BASE/log" >&2; mv "$BASE" "$BASE.failed.$$"; exit 1; }
    I="$BASE/home/.claude"; C="$BASE/p/.claude"; mkdir -p "$C/commands" "$C/hooks/startup" "$C/scripts"
    cp -Rn "$I/agents/." "$C/agents/" || true; cp -R "$I/commands/startup/." "$C/commands/"; cp -R "$I/skills" "$I/templates" "$C/"
    cp -R "$I/hooks/startup/." "$C/hooks/startup/"; cp -R "$I/scripts/startup" "$C/scripts/"; touch "$BASE/ready"
  else sleep 1; fi
done
# a clone, so that reviews can compare with the phase's base commit; its .claude is swapped without showing up as a change
git clone -q --no-hardlinks "$PROJECT" "$W"; git -C "$W" checkout -q --detach "$COMMIT"; git -C "$W" remote remove origin
git -C "$W" ls-files -z .claude | xargs -0 git -C "$W" update-index --skip-worktree --
[ ! -d "$W/.claude" ] || mv "$W/.claude" "$OUT/.$NAME.claude"
cp -R "$BASE/p/.claude" "$W/"
git -C "$PROJECT" archive "$COMMIT" .claude/agents/generated 2>/dev/null | tar x -C "$W" 2>/dev/null || true
if [ -z "$(ls "$W/.claude/agents/generated" 2>/dev/null)" ] && [ -d "$PROJECT/.claude/agents/generated" ]; then
  mkdir -p "$W/.claude/agents/generated"; cp -R "$PROJECT/.claude/agents/generated/." "$W/.claude/agents/generated/"; fi
if [ -n "$AGENT" ] && ! grep -rqsE "^name: *\"?$AGENT\"?[[:space:]]*$" "$W/.claude/agents"; then echo "$NAME: no agent named $AGENT in $W/.claude/agents" >&2; exit 2; fi
[ ! -d "$PROJECT/node_modules" ] || cp -Rc "$PROJECT/node_modules" "$W/" 2>/dev/null || cp -R "$PROJECT/node_modules" "$W/"
python3 - "$W" "$PROJECT" <<'PY'
import os, re, sys
W, P = sys.argv[1:]; C = W + "/.claude"
for top in (C, W + "/agent_state", W + "/docs"):
    for d, _, fs in os.walk(top):
        for f in fs:
            p = os.path.join(d, f)
            try: t = o = open(p, encoding="utf-8").read()
            except (UnicodeDecodeError, OSError): continue
            t = t.replace(P + "/", W + "/")
            if top == C:
                t = re.sub(r"(~|\$HOME|\$\{HOME\})/\.claude/commands/startup", C + "/commands", t)
                t = re.sub(r"(~|\$HOME|\$\{HOME\})/\.claude(?=/)", C, t)
                t = t.replace('os.path.join(os.path.expanduser("~"), ".claude", "hooks", "startup")', repr(C + "/hooks/startup"))
                if f.endswith(".md"): t = re.sub(r"(?<![:\w])startup:(?=[a-z<])", "", t)
            if t != o: open(p, "w", encoding="utf-8").write(t)
PY
(cd "$W/.claude/agents"; shopt -s nullglob; g=(generated/*.md); [ ${#g[@]} -eq 0 ] || bash _sync-contract.sh "${g[@]}" >/dev/null)
cd "$W"; printf '%s\n' node_modules .claude/agents/ .claude/commands/ .claude/skills/ .claude/templates/ .claude/scripts/ .claude/hooks/ >> .git/info/exclude
# a run left active would make the Stop hook continue the whole pipeline
[ ! -f agent_state/autonomous/run.json ] || python3 -c 'import json;p="agent_state/autonomous/run.json";d=json.load(open(p));d["active"]=False;json.dump(d,open(p,"w"))'
git add -A; git -c user.name=replay -c user.email=replay@localhost commit -q --allow-empty -m "Replay start: $(basename "$PROJECT") $COMMIT"
git show-ref -q refs/heads/main || git branch main                # /workstream and /review compare with it
if [ -n "$AGENT" ]; then
  ASK="Start exactly one agent with the Agent tool, in the foreground: subagent_type \"$AGENT\", with the text between the lines as its prompt, unchanged. Open no files and do nothing else before or after. When it returns, reply with its final message.
-----
$PROMPT
-----"; M=claude-haiku-5-5
else ASK=$CMD; M=$MODEL; fi
# a replay is a local test: no cluster or cloud account is reachable from it
mkdir -p "$OUT/.none"; export KUBECONFIG="$OUT/.none/kubeconfig" AWS_CONFIG_FILE="$OUT/.none/aws" AWS_SHARED_CREDENTIALS_FILE="$OUT/.none/aws" AWS_EC2_METADATA_DISABLED=true
t0=$(date +%s); rc=0
claude -p "$ASK" --model "$M" --permission-mode auto --strict-mcp-config --max-budget-usd "$USD" --output-format json </dev/null >"$OUT/$NAME.json" 2>"$OUT/$NAME.err" || rc=$?
python3 "$FRAMEWORK/scripts/index-usage.py" "$W" --json >"$OUT/$NAME.usage.json" 2>/dev/null || true
python3 - "$OUT/$NAME" "$NAME" "$(( $(date +%s) - t0 ))" "$rc" "$sha" "${AGENT:+agent}" <<'PY'
import json, sys
b, name, sec, rc, sha, one = sys.argv[1:]
def load(p):
    try: return json.load(open(p))
    except (OSError, ValueError): return {}
r, u = load(b + ".json"), load(b + ".usage.json"); runs = u.get("runs", [])
if one: runs = [x for x in runs if x["agent"] != "main session"]  # the parent of a single agent only starts it
miss = [m for x in runs for m in x["miss"]]
print(json.dumps({"name": name, "framework": sha, "rc": int(rc), "sec": int(sec), "usd": round(r.get("total_cost_usd") or 0, 2), "agents": [x["agent"] for x in runs],
    "brief_read": [x["read_brief"] for x in runs], "queries": sum(len(x["index"]) for x in runs), "failed_queries": sum(q["failed"] for x in runs for q in x["index"]),
    "misses": len(miss), "miss_tok": sum(m["tok"] for m in miss), "read_tok": sum(x["tok"] for x in runs), "what": [f"{m['kind']} {m['tok']} {m['what'][:90]}" for m in miss]}))
PY
