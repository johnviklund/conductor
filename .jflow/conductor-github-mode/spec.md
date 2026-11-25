# conductor-github-mode
Status: ready
Base: e45b803
Serves: A foreman per project

## Problem
`jflow` supports GitHub issue and PR mode, where the spec, notes, receipts, and records live in GitHub comments and `.jflow/` files are forbidden on the branch. `conductor.py` fails on these runs: it rejects `#N` and GitHub issue URLs with `bad slug`, writes its own log to `.jflow/<slug>/run.jsonl`, commits `Yes:` approvals to `.jflow/<slug>/notes.md`, and denies `~/.config/gh` in Codex's permission profile. This blocked the first Software Factory Kanban test on `j-skills#3`. Roadmap item `conductor-github-mode` in https://github.com/johnviklund/hq/blob/main/ROADMAP.md.

## Goals
1. `conductor.py` accepts `#N`, GitHub issue URLs, and plain slugs when `git config jflow.mode` or `JFLOW_CONFIG` sets `mode` to `github`, and drives the run from build through done without touching `.jflow/`.
2. In GitHub mode, `conductor.py` stores its local session log at `<git-dir>/jflow/<id>/conductor.jsonl`, works in linked worktrees, and never stages or commits that log. `<id>` is the issue number for `#N` and issue URLs, or the slug for a plain slug.
3. In GitHub mode, wait-point approvals post `Yes: <point> · "<words>" · <date>` via `jflow.py note --confirmed`, note in the wait-point prompt that approval posts to GitHub, and record nothing on non-yes answers.
4. Builder session resume and failed-resume takeover read `<git-dir>/jflow/<id>/conductor.jsonl`, and takeover prompts in GitHub mode do not tell the session to edit `spec.md` or `notes.md`.
5. In GitHub mode, Codex's permission profile omits `"~/.config/gh"="deny"` while keeping `"~/.ssh"="deny"`; `.jflow/` mode keeps both denied.
6. `.github/skills/conductor/SKILL.md` documents GitHub issue and PR mode: accepted targets, local log path, `jflow.py note` wait-point handling, and Codex `~/.config/gh` access.

## Non-goals
- Creating or managing git worktrees, which belongs to `foreman`.
- Adding a local `gh` proxy or scoped token wrapper, which belongs to `sandboxed-runs`.
- Changing `jflow.py`, `jflow_gh.py`, or `jflow`'s `public_paid_needs_human` rules for child steps.
- Pushing the trailing `conductor <slug>: log` commit in `.jflow/` mode, which is a separate `TODO.md` item.

## Constraints
- Must not break: `.jflow/` mode runs, builder session resume and takeover, model fallback, Copilot dotted IDs and effort retry, Codex denying `~/.ssh` and `~/.config/gh` in `.jflow/` mode, and non-wait-point human stops.
- Ask first: nothing.
- Gate: none.
- Budget: about 80 lines of driver code.

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | `conductor #N` drives a `jflow` run in GitHub issue and PR mode from build through done, keeps conductor's own state outside the git tree, posts `Yes:` approvals via `jflow.py note`, and works with both builder and checker seats without touching `.jflow/`. | `conductor.py` with fake CLIs, fake `gh`, and real `jflow.py` | Run `conductor.py #3` on a ready GitHub-mode spec with a `gate` wait point, then rerun with `--answer yes` | First run exits 2 at `gate`, second posts `Yes: gate` via `jflow.py note` and exits 0, builder and checker seats both run, `.jflow/` does not exist, and `<git-dir>/jflow/3/conductor.jsonl` holds the log | new | red |
| 2 | `conductor.py` accepts GitHub issue URLs and plain slugs when `jflow.mode` is `github`, including inside linked worktrees | `conductor.py` with fake CLIs, fake `gh`, and real `jflow.py` | Run with an issue URL in a linked worktree, and with a plain slug under `git config jflow.mode github` and under `JFLOW_CONFIG` | Each run exits 0, writes logs only to `<git-dir>/jflow/<id>/conductor.jsonl`, creates no `.jflow/` files, and leaves `git status --porcelain` empty | new | red |
| 3 | Public-repo wait-point approvals pass `--confirmed` to `jflow.py note`, and non-yes answers post nothing | `conductor.py` with fake CLIs, fake public-repo `gh`, and real `jflow.py` | At a wait point on a public repo, run `--answer no` and terminal `n`, then approve with `--answer yes` and terminal `y` | Refusals exit 2 with `Not approved` and zero `jflow.py note` calls; approvals pass `--confirmed`, post the `Yes:` note to the PR, and continue | new | red |
| 4 | Builder session resume and failed-resume takeover work in GitHub mode without pointing takeover at `notes.md` | `conductor.py` with fake CLIs, fake `gh`, and real `jflow.py` | Run `conductor.py #3` through a `BROKEN` check and `fix` with resume working and again with `fail_resume=True` | Working resume reuses the builder session id from `conductor.jsonl`; takeover starts a fresh session on the builder's model with no instruction to edit `notes.md` or `spec.md`; both exit 0 with no `.jflow/` files | new | red |
| 5 | Codex omits `"~/.config/gh"="deny"` only in GitHub mode while keeping `"~/.ssh"="deny"` in both modes | `conductor.py` logged Codex argv | Inspect `permissions.conductor` in Codex argv for a `#3` GitHub-mode run and a `demo` `.jflow/`-mode run | GitHub mode has `"~/.ssh"="deny"` and no `"~/.config/gh"="deny"`; `.jflow/` mode has both | new | red |
| 6 | GitHub mode never creates a `conductor ...: log` commit and leaves the working tree clean on exit 0, 1, and 2 | `conductor.py` with fake CLIs, fake `gh`, and real `jflow.py` | Run `conductor.py #3` to exit 0, to exit 2 at a human stop, and to exit 1 on a failing step | No `conductor ...: log` commit exists, `.jflow/` does not exist, `git status --porcelain` is empty, and `conductor.jsonl` logs the `stop` event | new | red |
| 7 | `SKILL.md` documents GitHub issue and PR mode | `.github/skills/conductor/SKILL.md` | Read `.github/skills/conductor/SKILL.md` | Names `#N`, issue URLs, `jflow.mode`, `<git-dir>/jflow/<id>/conductor.jsonl`, `jflow.py note` approvals, and Codex `~/.config/gh` access in GitHub mode | new | red |
| 8 | Existing `.jflow/`-mode behavior stays intact | `test_conductor.py` | Run `python3 -m unittest discover -s .github/skills/conductor/scripts/tests` with `CONDUCTOR_JFLOW` set | All 16 existing tests pass with 0 failures, 0 errors, and 0 skips | keep | green |

## Human checks
- none
