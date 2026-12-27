# Workspaces: one session that drives several projects

Claude Code loads hooks only from the folder a session starts in. If you coordinate several repositories from one main folder, the checks of those
repositories don't run. This setup makes them run, and puts nothing in a folder that doesn't need it.

## Set it up

```bash
~/.claude/scripts/startup/workspace-setup.py path/to/x.code-workspace            # shows what each folder needs, changes nothing
~/.claude/scripts/startup/workspace-setup.py path/to/x.code-workspace --apply    # installs it; commits nothing
```

Give it a workspace file, or a folder that holds one. Run it again after the workspace changes.

| Editor or tool | What it reads |
|---|---|
| VS Code and editors built on it: Cursor, Devin Desktop (formerly Windsurf), Kiro and others | `*.code-workspace` |
| JetBrains (IntelliJ IDEA, PyCharm, GoLand ...) | `.idea/jb-workspace.xml`, or `.idea/modules.xml` with attached projects |
| Sublime Text | `*.sublime-project` |
| Visual Studio, Xcode | `*.sln`, `*.slnx`, `*.xcworkspace`: the repositories their projects lie in |
| Git, Go | `.gitmodules`, `go.work` |
| Anything without such a file: Zed, Grok Build, a terminal | name the folders, the main one first: `workspace-setup.py hub api web` |

Without a file it takes the repositories inside the folder. Folders on another machine are named and left out.

| Folder | How it is recognized | What it gets |
|---|---|---|
| main | the first folder of the definition, or `--main DIR` | the router `workspace.py`, `.claude/workspace.json`, one settings entry per event |
| project | framework hooks, a phase plan or a phase roster | its hooks and settings brought up to date |
| plain | code without the framework | nothing; agents can be sent there, without phase checks (`/init --from-code` adopts it) |
| docs | no code of its own | nothing |
| worktree | a linked worktree | nothing; it counts as its repository |

A main folder that is a project too gets both. Change a decision with `--as NAME=project`, `NAME=plain` or `NAME=skip`. A folder where a Claude session wrote in the
last 15 minutes is left alone unless you add `--busy-ok`.

## Work with it

Start the session in the main folder. It is told which projects there are. In the prompt of every agent that changes one project:

```
REPO: api
ROLE: go_backend_developer
```

- `REPO` picks the project: its brief goes into the prompt, and its order check, budget and activity record apply. Without the line, the router uses the one project whose
  paths the prompt names; with several or none, no project's checks run.
- `ROLE` is optional. It lets a general-purpose agent work as one of that project's own agents.
- `python3 .claude/hooks/workspace.py status` shows every project: phase, what is running, ready and missing, and what would have been refused.

A change across projects is one agent per project, and is done when each project passes its own gate.

## Warn first, then enforce

It starts in `warn`: a check that would refuse something only says so and logs it in `.claude/.workspace/would-refuse.jsonl`. When that log looks right, switch with
`--apply --mode enforce`. `--mode off` turns it off; `SDLC_WORKSPACE=0` does so for one session.

## Which agent runs the checks

The editor doesn't matter; the agent in it does. Claude Code works the same in every editor and terminal. Devin and Grok Build load hooks from `.claude/settings.json` too
(by default), so the router starts there as well and translates their events, tool names and refusals for the projects' hooks:

| | Claude Code | Devin | Grok Build |
|---|---|---|---|
| Tested | in a real session | with events from its documentation | with events from its documentation |
| `REPO` line, brief, order check, checks on writes | yes | yes | yes |
| Budget per agent, activity of each agent | yes | no: its events don't say which agent acts | no: the documentation names no agent ID |
| Told about the projects at the start | yes | yes | not documented; put the `REPO` rule in your project instructions |
| First use | | hooks don't run in Restricted Mode | trust the folder with `/hooks-trust` |

An agent opened directly in a project folder uses that project's hooks as they are, without this translation.

## Limits

- A project's permission rules (`allow`, `deny`) don't apply in the main session; Claude Code reads those only from the folder it started in.
- Only plain calls of scripts in a project's `.claude/hooks/` are run. Hooks that keep an `/autonomous` run going are not.
- Running a whole `/plan` or `/develop` for a project from the main folder hasn't been tested. Start a session in the project for that.
- An agent that works in a linked worktree keeps its phase state in the main checkout of that repository.
