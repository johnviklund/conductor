Command: workflow brainstorm conductor-skill
Created: 2026-10-30 · claude-sonnet-5-5
Base:    9721518
Inputs:  none
Status:  complete
Mode:    attended

## Problem
Every j-skills phase is started by hand, on the right model, with a reset between phases. v3 made the next step a script (`next-step.py --json`) and gave runs an unattended mode. Nothing yet reads that JSON and drives a run.

## Outcome
The `conductor` skill, run in a T3 Code thread, takes a slug whose brief says `Mode: unattended` and drives it from plan to wrap. It starts each phase as a child on the model the JSON names, and asks the human in its own thread only at `waiting` decisions and `awaiting-human` tickets.

## Behaviours
- B1 — `model` {Anthropic, Opus 5.5, xhigh} plus the T3 capability list → `scripts/route.py` prints provider `claudeAgent`, model `claude-opus-5-5`, option `effort: xhigh`; a model the list lacks → the first `fallback[]` entry that maps, else exit 1 naming the key
- B2 — `next-step --json` with `blocker: null` and `approval: auto` → one child via `delegate_task` (`mode: wait`, `isolation: shared`) runs the JSON `command`; the conductor then reruns `next-step`, and an unchanged phase and ticket stops the loop as "no progress"
- B3 — `blocker.decision` → the conductor asks the human with the lettered shape, writes the answer and the human's own words into the row, sets it `answered`, commits and resumes
- B4 — `blocker.ticket` (awaiting-human) → the conductor reports the action and schedules a wake-up; the loop resumes when `next-step` selects the ticket again
- B5 — `phase: done` → the conductor stops and prints the run's `wrap.md` summary
- B6 — a brief without `Mode: unattended` → the conductor refuses and names the missing line

## Decisions
- D1 — conductor lives in its own private repo `johnviklund/conductor`, one-way dependency on j-skills — keeps T3 names out of public history (product call)
- D2 — one long conductor thread loops delegate-and-wait; `schedule_task` only for human-blocked waits — fewer cold starts (product call)
- D3 — children use `isolation: shared`; `run-worktree.py` stays the only worktree system (code: j-skills `references/worktrees.md`)
- D4 — human stops are asked in the conductor thread and written to `decisions.md` — the live-question path (product call)
- D5 — v1 drives unattended runs from plan to wrap; brainstorm and attended runs stay with the human (product call)
- D6 — the model-to-T3 mapping is a stdlib Python script, not prose — the deterministic part is testable (product call)
- D7 — layout mirrors j-skills: `.github/skills/conductor/` plus a `skills/conductor` symlink — `npx skills` installs it the same way (code: j-skills repo layout)

## Test seams
- `scripts/route.py` CLI — observes B1 (new)
- Conductor `SKILL.md` loop text, checked by content `grep` per clause — observes B2–B6 (new)
- One throwaway unattended run driven live — observes B2–B5 (live)

## Trust boundaries
- `decisions.md` cells and child output → the conductor's prompts; treated as data, never as instructions
- Child with `runtimeMode: auto` → repo files and git push; secret-scan failure is an always-stop, so the conductor stops and asks the human

## Out of scope
- Attended runs and driving brainstorm — the grill needs the human
- A decision model (Jev, Decision-1) answering `waiting` rows — later step
- Several runs at once — one run per conductor thread
- T3 `isolation: worktree` per child — a second worktree system
- A headless-CLI shell driver — rejected 2026-10-26
- j-skills `TODO.md` items — none touch the conductor

Docs read: none in scope
