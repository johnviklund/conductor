# headless-done-wait-point
Status: ready
Base: cfd1bbd
Serves: none

## Problem
`jflow next --json` moved wait-point detection out of `blocker` prose into a top-level `wait_point` field and added a fourth wait point, `edits`, for `## Proposed edits` written by an unattended `jflow done`. `conductor.py` still parses `blocker` with the old `WAIT` regex, so it never detects any wait point: `--answer yes` exits 1 with `--answer given, but nothing waits for a Yes: line`, terminal prompts never appear, and 14 checks in `test_conductor.py` fail on `cfd1bbd`. In addition, `conductor.py` sends `jflow done <slug>` without telling the session it is unattended, and `SKILL.md` still uses the old `add a Yes: POINT` wording and omits `edits`. Tracked in `TODO.md`.

## Goals
1. `conductor.py` reads `wait_point` from `jflow next --json` instead of matching `blocker` prose, so `approach`, `gate`, `done` and `edits` wait points stop with exit 2, accept `yes` or `y` from `--answer` or a terminal, commit only `Yes: <point> · "<words>" · <date>` to `notes.md`, and continue.
2. When `conductor.py` runs `done`, it appends a one-line unattended notice to the `done` prompt so a headless session writes `## Proposed edits` to `notes.md` instead of waiting in chat.
3. When unattended `done` commits `## Proposed edits` to `notes.md`, `conductor.py` stops with exit 2 at `edits`, and approving with `yes` or `y` commits `Yes: edits` and resumes the builder session for `done` until exit 0.
4. Any non-yes answer at any wait point stops with exit 2, records nothing, and starts no step; `--answer yes` when no wait point is active exits 1 and starts no step.
5. `SKILL.md` drops the stale `add a Yes: POINT` wording and names all four wait points: `approach`, `gate`, `done` and `edits`.
6. All `test_conductor.py` checks pass against current `jflow`.

## Non-goals
- Letting `--answer` accept custom edit text or non-yes consent phrases.
- Changing `jflow.py` or `jflow` reference docs.
- Changing Claude Code, Codex or Copilot flags or session-resume rules.
- Adding the `verify.create` or `control` CLI item from `TODO.md`.

## Constraints
- Must not break: unattended build-check-done runs, builder session resume and takeover, model fallback, Copilot dotted IDs and effort retry, Codex permission profile, and non-wait-point human stops.
- Ask first: nothing.
- Gate: none.

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | `conductor.py` reads `wait_point` from `jflow next --json` instead of `blocker` prose, clearing `gate` and stopping at `done` | `conductor.py` with fake CLIs and real `jflow.py` | Run `gate_fixture` with `--answer "  YES \n"` and terminal `" y\n"` | Exits 2 at `done`, commits `Yes: gate` to `notes.md` alone, runs `live` and `check-2`, logs `answer` for `gate`, and stops at `done` | new | red |
| 2 | Unattended `done` receives a one-line unattended notice in its prompt | `conductor.py` with fake CLIs | Run an unattended build-check-done fixture and inspect logged argv | The `done` prompt starts with `jflow done demo` and states the session is unattended; `build`, `check`, `fix` and `live` prompts do not | new | red |
| 3 | Unattended `done` proposing `## Proposed edits` stops at `edits`, and `yes` commits `Yes: edits` and resumes `done` to exit 0 | `conductor.py` with fake CLIs and real `jflow.py` | First `done` commits `## Proposed edits` to `notes.md`; run `conductor.py`, then rerun with `--answer yes` and again in a terminal with `y` | First run exits 2 with `approve the proposed edits` in stdout and leaves `Status: ready`; second run commits `Yes: edits` to `notes.md` alone, resumes the builder session for `done`, sets `Status: done`, and exits 0 | new | red |
| 4 | Non-yes answers at `gate` and `edits` record nothing and start no step | `conductor.py` with fake CLIs and real `jflow.py` | At `gate` and `edits`, run `--answer` and terminal input for `"No, do not run"`, `"go ahead"`, `"yes please"`, `"n"` and `""` | Every case exits 2 with `Not approved` in stdout, makes zero CLI calls, writes no `Yes:` line, and logs zero `answer` events | new | red |
| 5 | `--answer yes` with no active wait point exits 1 and writes nothing | `conductor.py` with fake CLIs and real `jflow.py` | Run `conductor.py --answer yes` on a ready spec with no blocker and on a run stopped at a `BLOCKED` row | Both exit 1 with stderr stating nothing waits for a `Yes:` line, zero CLI calls, and no `notes.md` commit | keep | green |
| 6 | `conductor.py` handles the `approach` wait point via `wait_point` | `conductor.py` with fake CLIs and real `jflow.py` | Fixture with `Ask first: schema` and `## Approach` in `notes.md`; run `conductor.py`, then `--answer yes` | First run exits 2 with `approve the approach` in stdout; second run commits `Yes: approach` to `notes.md` alone and runs through `done` to exit 0 | new | red |
| 7 | `SKILL.md` drops the stale `add a Yes: POINT` wording and lists all four wait points | `.github/skills/conductor/SKILL.md` | Read `## Answer a wait point` in `SKILL.md` | Contains no `add a \`Yes: POINT` wording and names `approach`, `gate`, `done` and `edits` | new | red |
| 8 | Existing non-wait-point runs still pass | `test_conductor.py` | Run all 10 non-wait-point test methods in `test_conductor.py` | All 10 tests pass with 0 failures and 0 errors | keep | green |

## Human checks
- none
