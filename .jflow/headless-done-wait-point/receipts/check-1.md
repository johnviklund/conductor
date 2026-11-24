# check-1 @ cbdacf5017d3f1871a2ab17b3cf7a16d46691183 · gpt-6.1-sol high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/headless-done-wait-point/drive.py 1` → Flag YES and terminal y clear only gate; live/check-2 run; exit 2 at done. |
| 2 | PROVED | `python3 .jflow/headless-done-wait-point/drive.py 2` → Done alone receives the one-line unattended notice, including fix/live flows. |
| 3 | PROVED | `python3 .jflow/headless-done-wait-point/drive.py 3` → Proposals stop ready at edits; flag yes and terminal y resume done to exit 0. |
| 4 | PROVED | `python3 .jflow/headless-done-wait-point/drive.py 4` → 20 refusal cases exit 2; no new CLI calls, Yes lines or answer events. |
| 5 | PROVED | `python3 .jflow/headless-done-wait-point/drive.py 5` → Ready and BLOCKED runs reject --answer yes with exit 1 and no notes writes/calls. |
| 6 | PROVED | `python3 .jflow/headless-done-wait-point/drive.py 6` → Approach stops at exit 2; approval commits notes alone and finishes at exit 0. |
| 7 | PROVED | `python3 .jflow/headless-done-wait-point/drive.py 7` → Instructions list approach/gate/done/edits and omit stale wording. |
| 8 | PROVED | `python3 .jflow/headless-done-wait-point/drive.py 8` → All 10 non-wait-point methods pass with 0 failures and 0 errors. |

## Defects
- 1. [use] `.github/skills/conductor/scripts/conductor.py:265`, `Conductor.drive`: a terminal user presses Ctrl-D at the edits prompt. `input()` raises uncaught EOFError, exits 1 and skips the stop log. Treat absent approval as a refusal, exit 2 and record the stop. Evidence: `python3 .jflow/headless-done-wait-point/drive.py eof` → Ctrl-D at edits exits 1 with EOFError and writes no new stop event; expected exit 2.

## Maybes
- None.
