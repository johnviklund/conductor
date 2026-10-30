Command: workflow review conductor-skill
Created: 2026-10-31 · claude-opus-5-5
Base:    44c0b89
Inputs:  .workflow/conductor-skill/plan.md @ 0cdabaf
Status:  complete

## Coverage
- [x] T1 — acceptance 4/4 tested and passing: `test_route.py`, 3 methods, 5 cases; AGENTS.md command count 1
- [x] T2 — acceptance 6/6: its Verify passes, 9/9 markers, symlink, name and install line; loop seen live in T4
- [x] T3 — acceptance 5/5: its Verify passes, 6/6 markers; D1 answer and wake-up create and delete seen live in T4
- [x] T4 — acceptance 4/4 via `receipts/t4-live.txt`; rechecked: trial next-step `done` with blocker null, D1 `answered` as `a: "1a"`, both installed copies identical to HEAD
- [x] B1…B6 delivered, B6 by text only at `SKILL.md:22` · Outcome observed in `~/conductor-trial-2`: plan through wrap, one child per step · manual, no verify skill · out of scope untouched
- [x] .workflow/ dependency check: one hit, the `reads` string inside fixture `tests/plan-step.json`; `route.py` never reads `reads`, so nothing depends on `.workflow/`
Size: +45 code · +41 tests · ratio 0.91 · net +200 · over 1,000: none
Reachability: `route.py` → `SKILL.md:48`, run live in T4 · `test_route.py` → unittest discover in AGENTS.md · `skills/conductor` → `npx skills add` · guards shown failing: 13 of 18 `route.py` mutants killed, 5 survive (C1-1)
Independence: cross-vendor · writer GPT-6.1 Sol, reviewer Opus 5.5
Threats: decisions.md cells and child output → the conductor · Children and any repo text they read can write the cells. They reach the conductor's prompt and one commit command, and change one row and one local commit, logged in git. `SKILL.md:39,70` treat cells as data; `SKILL.md:85` shell-quotes. Worst case: a crafted ID runs a command if quoting is skipped, with rights a child already has (C1-8).
Threats: child with `runtimeMode: auto` → repo files and push · The child's only input is the next-step `command` (`next-step.py:173`), built from a slug both scripts validate (`SKILL.md:20`, `next-step.py:208`). It can commit and push the run branch, logged in git and its T3 thread. A scan or push failure stops (`SKILL.md:63`); the conductor's own decision commit goes out only with the next child's scanned push. Nothing fails open.
Escape hatches: none · New dependencies: none, stdlib only · Assertions in earlier tests: none existed

## Cycle 1 findings
### P1 — route.py catches step shapes next-step never emits; 5 mutants survive
- Evidence: whole-file sweep of `route.py`, 18 mutants, 5 survive: drop `KeyError`, `TypeError` or `AttributeError` from `route.py:33`, drop the `isinstance` at `route.py:34`, drop `if not entry` at `route.py:10`. That guard and `AttributeError` mask each other; dropping both is killed. Effort is always filled (`next-step.py:33`, `check-run.py:194`), a null model always comes with `fallback: []` (`next-step.py:172,184`), and nothing emits a non-dict step.
- Remedy: `except ValueError as error:` and `key = step.get("key", "unknown")`. Tried in a throwaway worktree: suite green, empty stdin still exits 1 naming `unknown`, and dropping `if not entry` is then killed.
- Disposition: fix now
- Resolved: —

### P2 — The no-progress rule can stop the resume after a human stop on the same ticket
- Evidence: `SKILL.md:44` stops when a completed child leaves phase and ticket unchanged. `SKILL.md:24` keeps the last phase and ticket across turns. Failing input: an execute child on UI ticket T3 stops with a waiting D2 (`unattended.md`, Always stop). The human answers, then next-step returns execute T3 with blocker null, which `:44` stops on while `:86` says its child applies the answer. A directly dispatched operator ticket meets the same conflict with `:96`. T4 missed it: the T1 child also prepared T2, so the resume dispatched T2 after T1 (`t4-live.txt`, positions 22 and 35).
- Remedy: compare only on the first pass after a child completes; a handled human stop clears the stored phase and ticket.
- Disposition: fix now
- Resolved: —

### P2 — The wait schedule outlives a ticket that clears any other way
- Evidence: `SKILL.md:96` deletes the 30-minute wake only once next-step selects that same ticket with blocker null. If the human finishes the ticket in a manual `workflow execute` thread, as in the first trial (`t4-trial-1-failed.txt`), next-step selects the next step and a child starts. The schedule then posts `conductor <slug>` every 30 minutes until done, each a cold turn beside a pending child.
- Remedy: delete the retained schedule before any child starts; this replaces the rule at `:96`.
- Disposition: fix now
- Resolved: —

### P3 — The live conductor ran route.py on a blocked step
- Evidence: `t4-live.txt`, position 5: route.py exit 1 on D1's blocked step, then recovery. `SKILL.md:40,45` already order the blocker first; one added reason, that next-step clears model and fallback on a blocker, may stop a repeat.
- Disposition: defer · Resolved: —

### P3 — Capability searches repeat every pass
- Evidence: `t4-live.txt` notes repeats. `SKILL.md:51` "For each target in order" can read as searching every target. Search in order, stop at the first match, and reuse it per model id for the thread.
- Disposition: defer · Resolved: —

### P3 — next-step runs twice per pass
- Evidence: `SKILL.md:36` and `SKILL.md:48` call it separately; one call piped into route.py would do.
- Disposition: defer · Resolved: —

### P3 — No path back to a child that asks a question
- Evidence: `SKILL.md:61-62` routes child questions to the human, but never says how the answer reaches the child. Unattended children rarely ask, per `unattended.md`.
- Disposition: defer · Resolved: —

### P3 — The decision ID reaches a shell command
- Evidence: `SKILL.md:84-85` puts the ID in a commit message, guarded only by shell quoting. Validating it like the slug at `:20` closes it.
- Disposition: defer · Resolved: —

## Pre-existing / environmental
- The trial's review child reported reasoning effort 30 while `delegate_task` confirmed `xhigh` (`t4-live.txt`). T3 reports that value; nothing in this repo sets it.

## Cycle 1 verdict
Patch cycle needed. 0 P0 · 1 P1 · 2 P2, both small · 5 P3 deferred. Acceptance holds for T1 to T4 and the Outcome is real: the conductor drove a trial run from plan to wrap. The P1 is waste in `route.py`'s error handling; the two P2s are loop rules in `SKILL.md` that the trial never hit. Fix tickets C1-T1 to C1-T3 are in `patch_plan.md`.
