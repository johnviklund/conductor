Command: workflow review conductor-skill
Created: 2026-10-31 · claude-opus-5-5
Base:    54817f6
Inputs:  .workflow/conductor-skill/plan.md @ 0cdabaf · .workflow/conductor-skill/patch_plan.md @ 44c0b89
Status:  complete

## Coverage
- [x] T1 — acceptance 4/4 tested and passing: `test_route.py`, 3 methods, 5 cases; AGENTS.md command count 1
- [x] T2 — acceptance 6/6: its Verify passes, 9/9 markers, symlink, name and install line; loop seen live in T4
- [x] T3 — acceptance 5/5: its Verify passes, 6/6 markers; D1 answer and wake-up create and delete seen live in T4
- [x] T4 — acceptance 4/4 via `receipts/t4-live.txt`; rechecked: trial next-step `done` with blocker null, D1 `answered` as `a: "1a"`, both installed copies identical to 44c0b89
- [x] C1-T1 — acceptance 3/3: suite green, 3 tests; dropping `if not entry` turns `test_unmapped_step` red; empty stdin exits 1 with stderr `unknown: Expecting value`, rechecked by hand, no test pins it (C2-1)
- [x] C1-T2 — acceptance 2/2: each marker once. Cycle 1's failing input, traced through `SKILL.md:26,41,45`: the pass after the answer starts the child, and an unchanged pair on the first pass after a child still stops
- [x] C1-T3 — acceptance 2/2: `before any child starts` 1, `selects that ticket` 0. A ticket finished in a manual thread now meets the delete at `SKILL.md:98` before the next child
- [x] B1…B6 delivered, B6 by text only at `SKILL.md:22` · Outcome observed in `~/conductor-trial-2` at 44c0b89 · manual, no verify skill · the fixes touch only loop rules that trial never hit and route.py's error path, so no live rerun · out of scope untouched
- [x] .workflow/ dependency check: one hit, the `reads` string inside fixture `tests/plan-step.json`, unchanged; `route.py` never reads `reads`
Size: +45 code · +41 tests · ratio 0.91 · net +202 · over 1,000: none
Reachability: none new this cycle · guards shown failing: `if not entry`, the `except ValueError` clause, the key lookup and the `if not result` raise, each mutated in a throwaway worktree and red · 2 survivors on the empty-input path (C2-1)
Independence: cross-vendor · writer GPT-6.1 Sol, reviewer Opus 5.5
Threats: decisions.md cells and child output → the conductor · Children and any repo text they read can write the cells. They reach the conductor's prompt and one commit command, and change one row and one local commit, logged in git. `SKILL.md:40,72` treat cells as data; `SKILL.md:87` shell-quotes. Worst case: a crafted ID runs a command if quoting is skipped, with rights a child already has (C1-8).
Threats: child with `runtimeMode: auto` → repo files and push · The child's only input is the next-step `command` (`next-step.py:173`), built from a slug both scripts validate (`SKILL.md:20`, `next-step.py:208`). It can commit and push the run branch, logged in git and its T3 thread. A scan or push failure stops (`SKILL.md:65`); the conductor's own decision commit goes out only with the next child's scanned push. Nothing fails open. The cycle 1 fixes add no boundary.
Escape hatches: none · New dependencies: none, stdlib only · Assertions in earlier tests: unchanged, no test file touched since 44c0b89

## Resolved
| Finding | Sev | Title | Disposition | Resolved |
|---|---|---|---|---|
| C1-1 | P1 | route.py catches step shapes next-step never emits; 5 mutants survive | fix now | @ 30fd6e4 (cycle 2) |
| C1-2 | P2 | The no-progress rule can stop the resume after a human stop on the same ticket | fix now | @ 265adad (cycle 2) |
| C1-3 | P2 | The wait schedule outlives a ticket that clears any other way | fix now | @ 28213ac (cycle 2) |
| C1-4 | P3 | The live conductor ran route.py on a blocked step | defer | settled cycle 1, text @ e88892f |
| C1-5 | P3 | Capability searches repeat every pass | defer | settled cycle 1, text @ e88892f |
| C1-6 | P3 | next-step runs twice per pass | defer | settled cycle 1, text @ e88892f |
| C1-7 | P3 | No path back to a child that asks a question | defer | settled cycle 1, text @ e88892f |
| C1-8 | P3 | The decision ID reaches a shell command | defer | settled cycle 1, text @ e88892f |

## Cycle 2 findings
### P3 — No test pins route.py's empty-input message
- Evidence: in a throwaway worktree, `"unknown"` → `""` at `route.py:34` and dropping `step = {}` at `route.py:27` both leave the suite green. C1-T1's Verify `! printf '' | route.py` checks only the exit code, and a traceback also exits 1. So its third acceptance line, stderr starting `unknown:`, rests on the receipt alone. Only the message can break: the pipe at `SKILL.md:50` still fails and the loop stops.
- Remedy: one test that feeds empty stdin and asserts exit 1, empty stdout and stderr starting `unknown:`.
- Disposition: defer · Resolved: —

### P3 — A wait schedule keeps firing through a following decision
- Evidence: `SKILL.md:98-100` deletes the schedule when a child starts or the run ends. Failing input: the human finishes ticket T2 in a manual `workflow execute` thread, which then writes a waiting decision. Each 30-minute wake reruns next-step, meets the decision and asks it again until the human answers; the first child after the answer deletes the schedule. A following awaiting-human ticket may also get a second schedule, since `:96` reuses the id only "on repeated blocked wakes".
- Remedy: delete the schedule on any pass whose blocker is not its own ticket.
- Disposition: defer · Resolved: —

## Pre-existing / environmental
- The trial's review child reported reasoning effort 30 while `delegate_task` confirmed `xhigh` (`t4-live.txt`). T3 reports that value; nothing in this repo sets it.
- Both installed copies, `~/.agents/skills/conductor` and `~/.claude/skills/conductor`, match 44c0b89 and lack the cycle 1 fixes. Rerun `npx skills add johnviklund/conductor` to pick them up.

## Cycle 2 verdict
Ship as-is. 0 P0 · 0 P1 · 0 P2 · 2 P3 deferred. C1-1 to C1-3 are fixed at every site of their class: route.py has one `except`, the no-progress check sits only at `SKILL.md:45`, and every path from a ticket wait to a child passes the delete at `:98`. No test file changed and the suite stays green at 3 tests. Next is wrap.
