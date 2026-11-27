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

## Answer any other human stop

`--answer` also answers a human stop that has no `wait_point`, such as `[edge]`-only defects, a
defect carried across two checks, rows no fix can prove, or the check cap. Such a stop exits 2 with
jflow's question, which ends "Reply A or B.", and never prompts in a terminal. Once the human has
replied, rerun with the reply:

```bash
python3 <this skill's folder>/scripts/conductor.py SLUG --answer "A" < /dev/null
```

Conductor sends the question and the reply to the builder session, as the human would type it
there. The builder writes the line the reply stands for, such as a `## Accepted` line or
`Checks allowed: N`, and commits it. A builder session that cannot be resumed is taken over as in
*Session* below. Conductor logs an `"event": "answer"` line with the reply in `words`, then carries
on. The reply counts once: if the stop is still there after the builder ends, conductor stops with
exit 2 again. A blank `--answer`, or an `--answer` when `jflow.py next` is not stopped for the human,
exits 1 and starts no session. Jev is never asked at these stops.

## Let Jev approve a wait point

Jev is TypeSafe's decision model, the one `hq` uses. When it is on, conductor asks Jev before it
stops at the `approach`, `edits` or `done` wait point. The `gate` wait point always stays with the
human, and Jev is never asked at other stops, such as a BLOCKED row or the check cap.

Jev is off by default. The skill's `config.json` ships this block:

```json
"jev": {"enabled": false, "model": "jev-1.13.0", "act_above": 0.7}
```

To turn it on, put `{"schema_version": 1, "jev": {"enabled": true}}` in the `--config` or
`$CONDUCTOR_CONFIG` file and set `TYPESAFE_API_KEY`. `model` names the Jev model, and `act_above`,
from 0 to 1, is the lowest confidence Jev may approve at. A `jev` block with a wrong type or an
unknown key stops conductor with exit 1 before any step runs.

Conductor sends Jev one request with the wait point, the stop's text and the run's context, capped
at 20,000 characters. The context is `spec.md` and `notes.md`, or in GitHub mode what `jflow.py show`
prints. The request asks the same question twice, with the two choices in opposite order, because
Jev's answer can depend on the order. Conductor approves only when both answers choose approve and
the lower confidence is at or above `act_above`. It then records `Yes: POINT · "jev (0.90)" · <date>`
the same way as a human yes, and carries on.

In every other case conductor sends nothing to Jev or records nothing, and the human decides as
before. These cases are Jev turned off, no `TYPESAFE_API_KEY`, an `--answer` on the command line,
which keeps Jev out of every stop in that run, the `gate` wait point, answers that disagree, a
confidence below `act_above`, Jev choosing the human, a failed request, and a reply whose
confidence is not a number from 0 to 1. Each Jev call adds a `"step": "conductor"`, `"event": "jev"` line to
the log with `point`, `decision`, `agreed`, `confidence` and `who`, which is `jev` or `human`.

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
- **Log.** Each start, end, fallback, failed resume, Jev call, answer and stop is a `"step": "conductor"`
  line in `run.jsonl`; `jflow.py summary` ignores them. Each step's raw output goes to a
  `conductor-<id>-*` folder in the system temp folder, and the script prints each log's path.
- **Log folder cleanup.** On exit 0 conductor deletes its log folder and the older
  `conductor-<id>-*` folders of the same run. On any other exit it keeps a folder that holds a file
  and prints its path last as `Step logs: PATH`; an empty folder goes. Every run also deletes any
  `conductor-*` folder older than 7 days, whichever run made it.
- **Permissions.** Claude runs with `--permission-mode auto`, Codex 0.169 or newer in a
  permission profile that extends `:workspace` with network, writable git folders, a linked
  worktree's included, and `~/.ssh` and `~/.config/gh` denied, `~/.config/gh` only outside GitHub
  mode; an older Codex stops the run.
  Copilot runs with `--allow-all-tools`. Antigravity runs with `--mode auto`; on an account
  without auto mode, `agy` warns and uses its default mode, in which a headless step still edits
  files and commits. Children keep jflow's locked rules: a child
  that reaches a public or paid action ends its step without it, and conductor stops on no progress.
