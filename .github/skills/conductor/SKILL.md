---
name: conductor
description: >
  Drives one jflow run from build through done without a human typing each step: runs every step
  headless in its seat's CLI, resumes the builder session, and stops for the human at jflow's wait points.
  Run only on an explicit conductor SLUG, conductor #N or conductor ISSUE-URL message; never on casual mentions of conducting work.
---

# Conductor

`conductor SLUG` runs `scripts/conductor.py`, which loops on `jflow.py next SLUG --json` and hands each
step to the seat `jflow.py seat` names: build, check, fix, live and done, back to back, until nothing is
next or the human decides. It needs Python 3.9, git, the `jflow` skill installed beside this one, and the
CLIs the config maps the seats to.

## Run it

From the target repo, run this unchanged and wait for it to exit:

```bash
python3 <this skill's folder>/scripts/conductor.py SLUG < /dev/null
```

Keep `< /dev/null`: an agent shell can allocate a PTY, which makes the script block on `input()` at
a wait point instead of exiting.

A run outlasts an agent's foreground command limit, 10 minutes in Claude Code, so an agent session
starts it in the background with the longest timeout its harness allows and waits to be woken by
its exit, without polling. If that timeout stops it first, start it again: the run's state is in
git, so it carries on from the step it was on.

Done when the script exits. Report its last line to the human as it stands:

| Exit | Meaning | What to tell the human |
|---|---|---|
| 0 | `next` reports nothing next, usually after done | the run is finished |
| 2 | a human stop: a wait point, a BLOCKED row, the check cap, or no ready spec | the decision it names |
| 1 | an error: a step failed, made no progress, or no seat would start | the error and the step's log path |

From a terminal, alias the script as `conductor`. Run one conductor per slug at a time, since both
it and its child sessions write `run.jsonl`.

## GitHub issue and pull request mode

In jflow's issue and pull request mode the run lives in GitHub comments, and the branch holds no
`.jflow/` files. Conductor runs in this mode when its target is `#N` or an issue URL such as
`https://github.com/OWNER/REPO/issues/N`. A plain slug runs in it when `git config jflow.mode` is
`github`, or when the `$JFLOW_CONFIG` file sets `"mode": "github"`. This mode differs in four ways:

- **Log.** Conductor writes its log to `<git-dir>/jflow/<id>/conductor.jsonl`, beside jflow's
  `drive.py`. `<id>` is the issue number for `#N` and issue URLs, and the slug for a plain slug.
  In a linked worktree, `<git-dir>` is that worktree's own folder under the main `.git`. Git never
  tracks the log, so conductor makes no `conductor SLUG: log` commit.
- **Wait points.** A `yes` posts `Yes: POINT · "yes" · <date>` to the pull request with
  `jflow.py note --confirmed`, and the prompt says so. On a public repo that yes is the human's
  approval for the post. Any other answer posts nothing.
- **Takeover.** A fresh session that takes over from the builder posts its note with
  `jflow.py note`. It does not edit `spec.md` or `notes.md`.
- **Codex.** The profile leaves `~/.config/gh` readable, because the steps post through `gh`.
  It still denies `~/.ssh`.

## Answer a wait point

A wait point is a stop that `jflow.py next --json` names in its `wait_point` field: `approach`, `gate`,
`done` or `edits`. `edits` comes after an unattended done: conductor tells the done session that no
human is present, so it writes its doc edits under `## Proposed edits` in `notes.md` and stops. In a
terminal the script asks for the answer itself. Otherwise, once the human has said yes to that stop,
rerun it with:

```bash
python3 <this skill's folder>/scripts/conductor.py SLUG --answer yes < /dev/null
```

Only `yes` or `y`, trimmed and in any case, approves. The script then commits
`Yes: POINT · "yes" · <date>` to `notes.md` alone and carries on. Any other answer, from the terminal
or `--answer`, stops with exit 2, records nothing and starts no step, so a "no" or a conditional
"yes, but" stays with the human. A spec that is not ready stops with `jflow spec SLUG`, which the
human runs in their own session.

## How each step runs

- **Seat.** The step's model, effort and fallback come from `jflow.py seat`. A seat whose CLI is
  missing or rejects the model moves to its named fallback; a null fallback stops and names the seat.
- **CLI.** `config.json` maps each vendor to `claude`, `codex`, `copilot` or `antigravity`. Point
  `--config` or `$CONDUCTOR_CONFIG` at a file such as `{"schema_version": 1, "clis": {"anthropic":
  "copilot", "openai": "copilot"}}` to change it per machine. `antigravity` runs the `agy` binary,
  so `{"schema_version": 1, "clis": {"google": "antigravity"}}` sends every seat whose vendor is
  `google` to `agy`.
- **Session.** Steps whose `session` is `builder` resume the newest builder session conductor
  started, on the step's seat; a builder that fell back from build's seat, or whose vendor differs
  from the step's seat, keeps its own model. When the CLI's first line says it cannot find that
  session, and the tree was clean before and is unchanged after, a fresh session on that model takes
  over and is told to say so in `notes.md`. Any other failure in a resumed step stops the run.
  `agy` warns that it cannot find a conversation and then runs the prompt in a new one, so conductor
  kills it on that warning before the turn starts, and the takeover follows.
- **Log.** Each start, end, fallback, failed resume, answer and stop is a `"step": "conductor"`
  line in `run.jsonl`; `jflow.py summary` ignores them. Each step's raw output goes to a temp folder
  whose path the script prints.
- **Permissions.** Claude runs with `--permission-mode auto`, Codex 0.169 or newer in a
  permission profile that extends `:workspace` with network, writable git folders, a linked
  worktree's included, and `~/.ssh` and `~/.config/gh` denied, `~/.config/gh` only outside GitHub
  mode; an older Codex stops the run.
  Copilot runs with `--allow-all-tools`. Antigravity runs with `--mode auto`; on an account
  without auto mode, `agy` warns and uses its default mode, in which a headless step still edits
  files and commits. Children keep jflow's locked rules: a child
  that reaches a public or paid action ends its step without it, and conductor stops on no progress.
