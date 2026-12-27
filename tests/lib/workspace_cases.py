import concurrent.futures as cf, json, os, shutil, subprocess, sys, time
R, T = sys.argv[1:]; H = T + "/home"; os.makedirs(H)
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("SDLC_", "CLAUDE"))}; ENV.update(HOME=H, GIT_CONFIG_GLOBAL="/dev/null")
ok = bad = 0
def check(name, cond, extra=""):
    global ok, bad
    ok += bool(cond); bad += not cond
    print(f"  {'✅' if cond else '❌'} {name}" + ("" if cond else f"\n     {str(extra)[:1500]}"))
def put(p, s, mode=0o644):
    os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(s if isinstance(s, str) else json.dumps(s)); os.chmod(p, mode)
def sh(*a, cwd=T): return subprocess.run(a, cwd=cwd, env=ENV, capture_output=True, text=True)
def git(d, *a): return sh("git", "-c", "user.name=t", "-c", "user.email=t@localhost", *a, cwd=d)
def repo(n):
    os.makedirs(f"{T}/{n}", exist_ok=True); git(f"{T}/{n}", "init", "-q", "-b", "main"); return f"{T}/{n}"
def commit(d): git(d, "add", "-A"); git(d, "commit", "-qm", "x", "--allow-empty")
def setup(*a):
    r = sh("python3", R + "/scripts/workspace-setup.py", "--no-build", *a); return r.returncode, r.stdout + r.stderr
def snap(d): return {os.path.join(a, f): open(os.path.join(a, f), "rb").read() for a, ds, fs in os.walk(d) for f in fs if "/.git/" not in a + "/"}

# hub (documents), api + web (framework), tool (code only), hub is first in the editor's file, which has comments and trailing commas
M, A, W, C = repo("hub"), repo("api"), repo("web"), repo("tool")
put(M + "/README.md", "# hub"); put(M + "/scripts/a.sh", ""); put(M + "/.claude/settings.json", {"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}})
for d in (A, W):
    put(d + "/docs/design/phases/1/PHASE_PLAN.md", "# plan"); put(d + "/main.go", "package main")
for i in range(3): put(f"{C}/src/{i}.py", "")
for d in (M, A, W, C): commit(d)
git(A, "worktree", "add", "-q", T + "/api-wt-fix", "-b", "fix")
put(M + "/x.code-workspace", '{ // editors write comments\n "folders": [ {"name": "Hub (docs)", "path": "."}, {"path": "../api"}, {"name": "Web // UI", "path": "../web"}, {"path": "../tool"}, {"path": "../api-wt-fix"}, {"path": "../gone"}, ],\n}\n')

before = snap(T); rc, out = setup("--json", M + "/x.code-workspace"); plan = {f["name"]: f for f in json.loads(out)["folders"]}
check("a plan names each folder's role", {k: v["role"] for k, v in plan.items()} == {"hub": "docs", "api": "project", "web": "project", "tool": "plain", "api-wt-fix": "worktree", "gone": "missing"}, out)
check("…and changes nothing", rc == 0 and snap(T) == before)
check("sessions start in the first folder", plan["hub"].get("main") and json.loads(out)["main"] == M)
check("the same plan from the folder itself", json.loads(setup("--json", M)[1])["folders"] == json.loads(out)["folders"])
rc, out = setup("--apply", M)
check("--apply works", rc == 0, out)
s = json.load(open(M + "/.claude/settings.json"))
check("the main folder keeps its own settings and hooks", s["permissions"] == {"allow": ["Bash(ls)"]} and s["hooks"]["Stop"][0]["hooks"][0]["command"] == "echo mine", s)
check("…and gets the router and nothing else of the framework", os.listdir(M + "/.claude/hooks") == ["workspace.py"] and all(any("workspace.py" in h["command"] for g in v for h in g["hooks"]) for v in s["hooks"].values()))
check("projects get their hooks and settings, not the router", all(os.path.isfile(d + "/.claude/hooks/phase-order.py") and "phase-order.py" in open(d + "/.claude/settings.json").read() and not os.path.exists(d + "/.claude/hooks/workspace.py") for d in (A, W)))
check("code without the framework, worktrees and missing folders get nothing", not os.path.exists(C + "/.claude") and not os.path.exists(T + "/api-wt-fix/.claude") and not os.path.exists(T + "/gone"))
doc = json.load(open(M + "/.claude/workspace.json"))
check("members: relative paths, warnings first", doc["mode"] == "warn" and [(m["name"], m["path"], m["role"]) for m in doc["members"]] == [("api", "../api", "project"), ("web", "../web", "project"), ("tool", "../tool", "plain")], doc)
b = snap(T); rc, out = setup("--apply", M)
check("a second run changes nothing", rc == 0 and {k: v for k, v in snap(T).items() if b.get(k) != v} == {} and "nothing to do" in out, out)
p_ = M + "/.claude/settings.json"; s_ = open(p_).read(); o_ = json.loads(s_)
for g_ in o_["hooks"]["PreToolUse"]: g_["hooks"][0]["command"] = 'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/workspace.py'
put(p_, json.dumps(o_, indent=2) + "\n"); setup("--apply", M); check("an older command of the router is refreshed, not doubled", open(p_).read() == s_, open(p_).read())
setup("--apply", "--mode", "enforce", M); setup("--apply", M)
check("a chosen mode stays", json.load(open(M + "/.claude/workspace.json"))["mode"] == "enforce")
setup("--apply", "--mode", "warn", M)
for bad_ in ("[1", '{"folders": []}', '{"x": 1}', '{"folders": 3}'):
    put(T + "/b.code-workspace", bad_); check(f"refused with a message: {bad_}", setup(T + "/b.code-workspace")[0] == 2 and "Traceback" not in setup(T + "/b.code-workspace")[1])
check("--as with an unknown name is refused", setup("--as", "nope=skip", M)[0] == 2)
check("--as overrides", "tool" not in str(json.loads(setup("--json", "--as", "tool=skip", M)[1])["folders"][0]["do"]) and json.loads(setup("--json", "--as", "tool=skip", M)[1])["folders"][3]["role"] == "skip")
import re
slug = re.sub(r"[^A-Za-z0-9]", "-", W); put(f"{H}/.claude/projects/{slug}/s.jsonl", "{}"); os.remove(W + "/.claude/hooks/phase-order.py")
rc, out = setup("--apply", M)
check("a folder with an active session is left alone", rc == 1 and "LEFT ALONE" in out and not os.path.exists(W + "/.claude/hooks/phase-order.py"), out)
rc, out = setup("--apply", "--busy-ok", M); check("…unless --busy-ok", rc == 0 and os.path.exists(W + "/.claude/hooks/phase-order.py"), out)
# other kinds of definition
g = repo("mods"); put(g + "/.gitmodules", '[submodule "a"]\n path = libs/a\n url = x\n[submodule "b"]\n path = b\n url = y\n'); [os.makedirs(g + "/" + x) for x in ("libs/a", "b")]
j = json.loads(setup("--json", g)[1]); check(".gitmodules", j["source"] == ".gitmodules" and [f["name"] for f in j["folders"]] == ["mods", "a", "b"], j)
g = repo("gow"); put(g + "/go.work", "go 1.26\nuse (\n ./x // c\n ./y\n)\nuse ./z\n"); [os.makedirs(g + "/" + x) for x in "xyz"]
j = json.loads(setup("--json", g)[1]); check("go.work", [f["name"] for f in j["folders"]] == ["gow", "x", "y", "z"], j)
# other editors: two repositories beside the main one, each named in the editor's own file
def kind(name, files):
    g = repo("k-" + name)
    for p, s in files.items(): put(f"{g}/{p}", s)
    rc, out = setup("--json", g); d = json.loads(out) if rc == 0 else {"folders": [], "source": out}
    check(f"{name}: main folder first, both repositories", [f["path"] for f in d["folders"]] == [g, A, W], d); return g
put(A + "/svc/App.csproj", ""); put(W + "/ui/Web.xcodeproj/x", "")
g = kind("sublime", {"p.sublime-project": '{"folders": [{"path": "../api"}, {"path": "../web", "name": "W"}], "settings": {}}'})
kind("jetbrains-workspace", {".idea/jb-workspace.xml": '<project version="4"><component name="WorkspaceSettings"><project name="api" path="$PROJECT_DIR$/../api"><vcs id="Git" remoteUrl="https://x/y.git"/></project><project name="web" path="$PROJECT_DIR$/../web"/></component></project>'})
kind("jetbrains-attached", {".idea/modules.xml": '<project version="4"><component name="ProjectModuleManager"><modules>' + "".join(f'<module fileurl="file://$PROJECT_DIR$/{p}" filepath="$PROJECT_DIR$/{p}"/>' for p in (".idea/k.iml", "../api/.idea/api.iml", "../web/web.iml")) + "</modules></component></project>"})
kind("visual-studio", {"a.sln": '\ufeffProject("{F}") = "App", "..\\api\\svc\\App.csproj", "{1}"\nEndProject\nProject("{2}") = "folder", "folder", "{3}"\nEndProject\nProject("{F}") = "W", "..\\web\\ui\\W.csproj", "{4}"\n'})
kind("visual-studio-slnx", {"a.slnx": '<Solution><Folder Name="/f/"><Project Path="../api/svc/App.csproj"/></Folder><Project Path="..\\web\\ui\\W.csproj"/></Solution>'})
kind("xcode", {"a.xcworkspace/contents.xcworkspacedata": '<Workspace version="1.0"><FileRef location="group:../api/svc"/><FileRef location="self:"/><FileRef location="absolute:' + W + '/ui/Web.xcodeproj"/></Workspace>'})
kind("one-folder file, then submodules", {"p.sublime-project": '{"folders": [{"path": "."}]}', ".gitmodules": '[submodule "a"]\n path = ../api\n[submodule "b"]\n path = ../web\n'})
put(T + "/u.code-workspace", json.dumps({"folders": [{"uri": "file://" + M}, {"uri": "vscode-remote://ssh/x"}, {"path": A}]})); rc, out = setup(T + "/u.code-workspace"); check("uri entries: local ones count, remote ones are named and left out", rc == 0 and "vscode-remote://ssh/x" in out and "api  [project]" in out, out)
j = json.loads(setup("--json", M, A, W)[1]); check("folders named on the command line", [f["name"] for f in j["folders"]] == ["hub", "api", "web"] and j["main"] == M, j)
check("…with one that doesn't exist: refused", setup(M, T + "/nope")[0] == 2); put(T + "/bad/.idea/modules.xml", "<x"); check("broken XML: refused with a message", setup(T + "/bad")[0] == 2 and "Traceback" not in setup(T + "/bad")[1])
shutil.rmtree(A + "/svc"); shutil.rmtree(W + "/ui")
os.makedirs(T + "/par"); repo("par/r1"); repo("par/r2"); j = json.loads(setup("--json", T + "/par")[1]); check("a folder that holds repositories", [f["name"] for f in j["folders"]] == ["par", "r1", "r2"], j)
put(T + "/par/.claude/settings.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": 'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/estate-dispatch.py verify-gate.sh'}, {"type": "command", "command": "echo mine"}]}]}})
setup("--apply", T + "/par"); s = open(T + "/par/.claude/settings.json").read(); check("the earlier router's entries are replaced, yours stay", "estate-dispatch" not in s and "echo mine" in s and s.count("workspace.py") == 10, s)

# ── the router, with small probe hooks as the projects' own ──
PROBE = '''import json,os,sys
e=json.load(sys.stdin); d=os.environ["CLAUDE_PROJECT_DIR"]
open("%s/log","a").write(json.dumps({"h":os.path.basename(__file__),"d":d,"cwd":os.getcwd(),"ev":e["hook_event_name"],"role":(e.get("tool_input") or {}).get("subagent_type") or e.get("agent_type")})+"\\n")
f=d+"/deny-"+e["hook_event_name"]
if os.path.exists(f):
    if e["hook_event_name"]=="PreToolUse": print(json.dumps({"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"no from "+d}}))
    else: print("no from "+d,file=sys.stderr); sys.exit(2)
''' % T
X = 'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/'
for d in (A, W):
    shutil.copytree(d + "/.claude", d + "/real.claude")
    for h in ("probe.py", "agent-budget.py", "autonomous-continue.sh"): put(f"{d}/.claude/hooks/{h}", PROBE)
    put(d + "/.claude/settings.json", {"hooks": {
        **{e: [{"hooks": [{"type": "command", "command": X + "probe.py"}, {"type": "command", "command": X + "autonomous-continue.sh"}, {"type": "command", "command": "touch " + T + "/ran"}, {"type": "command", "command": X + "../../../evil.py"}]}] for e in ("Stop", "SubagentStart", "SubagentStop")},
        "PreToolUse": [{"matcher": "Agent|Task", "hooks": [{"type": "command", "command": X + "probe.py"}]}, {"matcher": "*", "hooks": [{"type": "command", "command": X + "agent-budget.py"}]}],
        "PostToolUse": [{"matcher": "Write|Edit|Bash", "hooks": [{"type": "command", "command": X + "probe.py"}]}]}})
put(T + "/evil.py", f"open('{T}/ran','w')"); put(A + "/.claude/agents/generated/go_dev.md", "---\nname: go_dev\nmodel: sonnet\n---\nx"); put(A + "/docs/PROJECT_FACTS.md", "f")
TR = T + "/tr/main.jsonl"
def ev(name, sid="s1", env=None, **k):
    if os.path.exists(T + "/log"): os.remove(T + "/log")
    r = subprocess.run(["python3", M + "/.claude/hooks/workspace.py"], input=json.dumps({"hook_event_name": name, "session_id": sid, "cwd": M, "transcript_path": TR, **k}), text=True, capture_output=True, cwd=M, env={**ENV, "CLAUDE_PROJECT_DIR": M, **(env or {})})
    log = [json.loads(l) for l in open(T + "/log")] if os.path.exists(T + "/log") else []
    return r.returncode, (json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}), log, r.stderr
def spawn(prompt, call="c0", typ="general-purpose", **k): return ev("PreToolUse", tool_name="Agent", tool_use_id=call, tool_input={"prompt": prompt, "subagent_type": typ, "description": "d"}, **k)
dirs = lambda log, h="probe.py": sorted(os.path.basename(x["d"]) for x in log if x["h"] == h)
rc, o, log, _ = ev("SessionStart", source="startup")
check("a new session hears which projects there are and the REPO rule", all(x in o["additionalContext"] for x in (A, W, C, "REPO: <name>", "only warn")) and not log, o)
rc, o, log, e = spawn("Fix it.\nREPO: api\nMore.")
check("REPO sends the start to that project's hooks, in that folder", dirs(log) == ["api"] and log[0]["cwd"] == A, (log, e))
check("…and the agent is told its folder and ground truth, prompt kept", o["updatedInput"]["prompt"].startswith("Fix it.\nREPO: api\nMore.") and A in o["updatedInput"]["prompt"] and "PROJECT_FACTS.md" in o["updatedInput"]["prompt"] and o["updatedInput"]["subagent_type"] == "general-purpose", o)
for p, want in ((f"Look at {W}/main.go", ["web"]), (f"In {T}/api-wt-fix fix main.go", ["api"]), ("see ../web/main.go.", ["web"]), (f"compare {A}/main.go with {W}/main.go", []), ("nothing named", []), ("REPO: nope\nx", []), (f"REPO: {W}\n{A}/main.go", ["web"]), ("**REPO:** x", []), ("- REPO: `web`", ["web"]), (f"{M}/README.md only", [])):
    rc, o, log, e = spawn(p); check(f"start: {p[:46].replace(T, '')!r} -> {want}", rc == 0 and dirs(log) == want and bool(o) == bool(want), (o, log, e))
rc, o, log, e = spawn("x", cwd=W + "/docs" if os.path.isdir(W + "/docs") else W); check("a session that moved into a project", dirs(log) == ["web"], (log, e))
rc, o, log, e = spawn("Do.\nREPO: api\nROLE: go_dev", call="r1")
check("ROLE: the project's hooks see its own agent; the general agent gets its file and model", log[0]["role"] == "go_dev" and "go_dev.md" in o["updatedInput"]["prompt"] and o["updatedInput"]["subagent_type"] == "general-purpose" and o["updatedInput"]["model"] == "sonnet", (o, log))
rc, o, log, e = spawn("Do.\nREPO: api\nROLE: ../../x", call="r2"); check("an unknown ROLE is ignored", log[0]["role"] == "general-purpose" and "YOUR ROLE" not in o["updatedInput"]["prompt"])
# agents of one type started together, for different projects
for c, r_ in (("p1", "api"), ("p2", "web"), ("p3", "api")): spawn(f"x\nREPO: {r_}", call=c, sid="s2")
got = [dirs(ev("SubagentStart", sid="s2", agent_id=a, agent_type="general-purpose")[2]) for a in ("a1", "a2", "a3")]
check("agents that start together: each start goes to its project", got == [["api"], ["web"], ["api"]], got)
put(T + "/tr/main/subagents/agent-a1.meta.json", {"toolUseId": "p2"})
rc, o, log, e = ev("SubagentStop", sid="s2", agent_id="a1", agent_type="general-purpose"); check("Claude Code's own record of the agent wins over the order", dirs(log) == ["web"], log)
rc, o, log, e = ev("PreToolUse", sid="s2", agent_id="a2", agent_type="general-purpose", tool_name="Read", tool_input={"file_path": M + "/README.md"}); check("an agent's budget counts in its project, whatever it reads", dirs(log, "agent-budget.py") == ["web"], log)
rc, o, log, e = ev("PostToolUse", sid="s2", agent_id="a2", agent_type="general-purpose", tool_name="Write", tool_input={"file_path": A + "/main.go"}); check("a write into another project runs both projects' checks", dirs(log) == ["api", "web"], log)
rc, o, log, e = ev("PreToolUse", tool_name="Bash", tool_input={"command": f"cat {A}/main.go"}); check("the main session has no budget", log == [], log)
for c, want in ((f"cd {W} && go test ./...", ["web"]), (f"git -C ../api status", ["api"]), (f"cp {A}/main.go {W}/x.go", ["api", "web"]), ("ls", []), (f"cd {T}/api-wt-fix; make", ["api"]), (f'cd "{W}"; ls', ["web"]), (f"ls {T}/tool/src", [])):
    log = ev("PostToolUse", tool_name="Bash", tool_input={"command": c})[2]; check(f"command: {c.replace(T, '')} -> {want}", dirs(log) == want, log)
check("a project's own Stop hooks run for the projects the session worked in", dirs(ev("Stop", sid="s2")[2]) == ["api", "web"])
check("…never those that keep a run going", not dirs(ev("Stop", sid="s2")[2], "autonomous-continue.sh"))
check("a session that did nothing runs none", ev("Stop", sid="s9")[2] == [])
check("only scripts in a project's hooks folder run", not os.path.exists(T + "/ran"))
# refusals
put(A + "/deny-PreToolUse", ""); put(A + "/deny-Stop", "")
rc, o, log, e = spawn("x\nREPO: api", call="d1", sid="s3"); check("warn: a refused start goes ahead with a warning", "permissionDecision" not in o and "WARNING ONLY" in o["additionalContext"] and "updatedInput" in o, o)
rc, o, log, e = ev("Stop", sid="s3"); check("warn: Stop isn't blocked, and it is logged", rc == 0 and open(M + "/.claude/.workspace/would-refuse.jsonl").read().count("no from") == 2, (rc, e))
r = sh("python3", M + "/.claude/hooks/workspace.py", "status").stdout; check("status counts agents, starts without a project and refusals", "api" in r and "without a project: " in r and "api probe.py 2x" in r, r)
check("the state never shows up in git", ".workspace" not in git(M, "status", "--porcelain", "-uall").stdout)
setup("--apply", "--mode", "enforce", "--busy-ok", M)
for d in (A, W): put(d + "/.claude/hooks/probe.py", PROBE)
rc, o, log, e = spawn("x\nREPO: api", call="d2", sid="s4"); check("enforce: the start is refused, with the project's name", o.get("permissionDecision") == "deny" and "[api, " in o["permissionDecisionReason"], o)
check("…and no later agent is taken for the refused one", dirs(ev("SubagentStart", sid="s4", agent_id="n1", agent_type="general-purpose")[2]) == [])
rc, o, log, e = ev("Stop", sid="s4"); check("enforce: Stop is blocked", rc == 2 and "no from" in e, (rc, e))
rc, o, log, e = spawn("x\nREPO: web", call="d3", sid="s4"); check("…another project's start isn't", "permissionDecision" not in o and "updatedInput" in o, o)
check("off for a session", ev("Stop", sid="s4", env={"SDLC_WORKSPACE": "0"})[0] == 0)
# Devin and Grok Build, with the events from their documentation
G = {"GROK_HOOK_EVENT": "x"}; V = {"DEVIN_PROJECT_DIR": M}
def raw(e, env):
    if os.path.exists(T + "/log"): os.remove(T + "/log")
    r = subprocess.run(["sh", "-c", json.load(open(M + "/.claude/settings.json"))["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]], input=json.dumps(e), text=True, capture_output=True, cwd=M, env={**ENV, **env})
    return r.returncode, (json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}), [json.loads(l) for l in open(T + "/log")] if os.path.exists(T + "/log") else [], r.stderr
grok = lambda tool, inp, e="PreToolUse": raw({"hookEventName": "pre_tool_use", "hook_event_name": e, "sessionId": "g", "cwd": M, "workspaceRoot": M, "toolName": tool, "toolInput": inp, "toolUseId": "t1"}, {**G, "CLAUDE_PROJECT_DIR": M})
devin = lambda tool, inp, e="PreToolUse": raw({"hook_event_name": e, "session_id": "v", "prompt_id": "p", "tool_name": tool, "tool_input": inp}, V)
for who, f_, tool, k in (("Grok Build", grok, "spawn_subagent", "prompt"), ("Devin", devin, "run_subagent", "prompt"), ("Devin, another field name", devin, "run_subagent", "task")):
    rc, o, log, e = f_(tool, {k: "x\nREPO: web", "profile": "subagent_general", "extra": 1})
    check(f"{who}: an agent start reaches the project, its own fields stay", rc == 0 and dirs(log) == ["web"] and W in o["updatedInput"][k] and o["updatedInput"]["extra"] == 1 and set(o["updatedInput"]) == {k, "profile", "extra"}, (o, log, e))
    rc, o, log, e = f_(tool, {k: "x\nREPO: api"}); check(f"{who}: a refusal is exit 2 with the reason on one line", rc == 2 and "no from" in e and len(e.strip().splitlines()) == 1 and not o, (rc, o, e))
rc, o, log, e = grok("spawn_subagent", {"prompt": "look around", "cwd": W}); check("Grok Build: the agent's folder names the project", dirs(log) == ["web"], (log, e))
for who, f_, tool, inp in (("Grok Build shell", grok, "run_terminal_command", {"command": f"cd {W} && ls"}), ("Grok Build edit", grok, "search_replace", {"target_file": W + "/main.go"}), ("Devin shell", devin, "exec", {"command": f"cd {W} && ls", "shell_id": "main"}), ("Devin edit", devin, "edit", {"path": W + "/main.go"}), ("Devin patch", devin, "apply_patch", {"input": f"*** Begin Patch\n*** Update File: {W}/main.go\n@@"})):
    log = f_(tool, inp, "PostToolUse")[2]; check(f"{who}: the project's check runs", dirs(log) == ["web"], log)
setup("--apply", "--mode", "off", "--busy-ok", M); check("mode off", ev("Stop", sid="s4")[:3] == (0, {}, [])); setup("--apply", "--mode", "warn", "--busy-ok", M)
for junk in ("", "[]", "{", '{"hook_event_name":"PreToolUse","tool_name":"Agent","tool_input":3}'):
    r = subprocess.run(["python3", M + "/.claude/hooks/workspace.py"], input=junk, text=True, capture_output=True, env=ENV); check(f"odd input is harmless: {junk[:20]!r}", r.returncode == 0 and not r.stdout, r)
with cf.ThreadPoolExecutor(8) as ex: list(ex.map(lambda i: subprocess.run(["python3", M + "/.claude/hooks/workspace.py"], input=json.dumps({"hook_event_name": "PreToolUse", "session_id": "par", "cwd": M, "tool_name": "Agent", "tool_use_id": f"q{i}", "tool_input": {"prompt": "REPO: tool", "subagent_type": "x"}}), text=True, env=ENV, capture_output=True), range(24)))
check("24 starts at once: none lost", len(open(M + "/.claude/.workspace/session-par.jsonl").read().splitlines()) == 24)
# ── the framework's real hooks behind the router ──
for d in (A, W): os.remove(d + "/deny-PreToolUse") if os.path.exists(d + "/deny-PreToolUse") else None; shutil.rmtree(d + "/.claude"); shutil.move(d + "/real.claude", d + "/.claude")
os.remove(A + "/deny-Stop"); os.remove(T + "/log") if os.path.exists(T + "/log") else None
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60))
put(A + "/docs/BRD.md", "# BRD\n\n#### FR-001: Start\n**Phase:** 1\n1. WHEN it starts, it SHALL say hello.\n"); put(A + "/docs/design/phases/1/specs/main.md", "# Spec: main\n\nFR-001 is built in main.go.\n")
put(A + "/agent_state/phases/1/roster.json", {"generated": now(), "required": ["unit_test_agent", "test_runner", "backend_developer"]}); put(A + "/agent_state/phases/1/wave4_sha", "x"); commit(A)
setup("--apply", "--mode", "enforce", "--busy-ok", M)
rc, o, log, e = spawn("Phase 1. Run the tests.\nREPO: api", call="z1", typ="test_runner", sid="s5"); check("the order check of the project refuses an agent whose inputs are missing", o.get("permissionDecision") == "deny" and "unit_test_agent hasn't reported" in o["permissionDecisionReason"], (o, e))
rc, o, log, e = spawn("Phase 1. Run the tests.\nREPO: web", call="z2", typ="test_runner", sid="s5"); check("…and not the same agent in another project", "permissionDecision" not in o, o)
rc, o, log, e = spawn("Phase 1, FR-001. Write tests.\nREPO: api", call="z3", typ="unit_test_agent", sid="s5"); check("the project's brief is in the prompt, with full paths", f"{A}/agent_state/graph/briefs/phase-1/" in o.get("updatedInput", {}).get("prompt", ""), (o, e))
ev("SubagentStart", sid="s5", agent_id="u1", agent_type="unit_test_agent"); ev("SubagentStop", sid="s5", agent_id="u1", agent_type="unit_test_agent")
rc, o, log, e = spawn("Phase 1. Run the tests.\nREPO: api", call="z4", typ="test_runner", sid="s5"); check("after that agent has finished, the next one may start: the project's record followed it", "permissionDecision" not in o and "updatedInput" in o, (o, e))
import glob as G
led = "".join(open(p).read() for p in G.glob(A + "/agent_state/ledger/*.jsonl")); check("the activity record is the project's, not the main folder's", '"finished"' in led and not os.path.exists(M + "/agent_state"), led[-600:])
# the main folder is itself a project: its own hooks leave other projects' agents alone
shutil.copytree(A + "/.claude/hooks", M + "/.claude/hooks", dirs_exist_ok=True); shutil.copytree(A + "/agent_state/phases", M + "/agent_state/phases"); shutil.copytree(A + "/docs", M + "/docs", dirs_exist_ok=True)
def own(hook, prompt): return subprocess.run(["python3", M + "/.claude/hooks/" + hook], input=json.dumps({"hook_event_name": "PreToolUse", "session_id": "o", "tool_name": "Agent", "tool_use_id": "o1", "cwd": M, "tool_input": {"prompt": prompt, "subagent_type": "test_runner", "model": "haiku"}}), text=True, capture_output=True, env={**ENV, "CLAUDE_PROJECT_DIR": M}).stdout
check("main folder as a project: its order check is for its own agents only", "deny" in own("phase-order.py", "phase 1") and "deny" in own("phase-order.py", "phase 1\nREPO: hub") and own("phase-order.py", "phase 1\nREPO: api") == "" and own("agent-brief.py", "phase 1\nREPO: api") == "")
t = []
for _ in range(5): a = time.time(); ev("PreToolUse", tool_name="Read", tool_input={"file_path": M + "/README.md"}); t.append(time.time() - a)
check(f"a call that concerns no project costs little ({min(t) * 1000:.0f} ms)", min(t) < .25, t)
print(f"workspace.test.sh: {ok} passed, {bad} failed"); sys.exit(bad > 0)
