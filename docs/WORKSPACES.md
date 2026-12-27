# Workspaces: one session that drives several projects

Claude Code loads hooks only from the folder a session starts in. If you coordinate several repositories from one main folder, the checks of those
repositories don't run. This setup makes them run, and puts nothing in a folder that doesn't need it.

## Set it up

```bash
~/.claude/scripts/startup/workspace-setup.py path/to/x.code-workspace            # shows what each folder needs, changes nothing
~/.claude/scripts/startup/workspace-setup.py path/to/x.code-workspace --apply    # installs it; commits nothing
```

It reads a `*.code-workspace` file, or a folder with one, a `.gitmodules`, a `go.work`, or repositories in it. Run it again after the workspace changes.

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

## Limits

- A project's permission rules (`allow`, `deny`) don't apply in the main session; Claude Code reads those only from the folder it started in.
- Only plain calls of scripts in a project's `.claude/hooks/` are run. Hooks that keep an `/autonomous` run going are not.
- Running a whole `/plan` or `/develop` for a project from the main folder hasn't been tested. Start a session in the project for that.
- An agent that works in a linked worktree keeps its phase state in the main checkout of that repository.
