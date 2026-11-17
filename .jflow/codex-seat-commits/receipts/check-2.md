# check-2 @ 0956c2d6cb96da4f0d609c7f83ac358e637306ec · gpt-6.1-sol high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/codex-seat-commits/drive.py real` → COMMIT_RC=0 SSH_RC=2 GH_RC=1; receipt d1372ad committed before conductor's check end. |
| 2 | PROVED | `python3 .jflow/codex-seat-commits/drive.py resume /tmp/seat-real-a08p7h7e` → COMMIT_RC=0 SSH_RC=2 GH_RC=1. |
| 3 | PROVED | `python3 .jflow/codex-seat-commits/drive.py 3` → row 3: PROVED; fresh check and resumed fix carry writable Git directories and both deny rules. |
| 4 | PROVED | `python3 .jflow/codex-seat-commits/drive.py 4` → row 4: PROVED; 0.168 stops, names 0.169, starts no Codex step, logs stop. |
| 5 | PROVED | `python3 .jflow/codex-seat-commits/drive.py direct /tmp/seat-real-a08p7h7e` → HTTP=200 TMP_RC=0 HOME_RC=1. |
| 6 | PROVED | `python3 .jflow/codex-seat-commits/drive.py 6` → claude: baseline and HEAD argv identical, 2 calls; copilot: identical, 3 calls. |

## Defects
- 1. `.github/skills/conductor/scripts/conductor.py`, `argv`: a caller supplies `--repo` pointing to `repo-🚀`, or any ancestor containing a non-BMP character. `json.dumps(d)` emits surrogate escapes in the absolute Git path. These are invalid TOML, so Codex exits before starting a step. It should start with a valid profile and allow the step to commit. Evidence: run, `python3 .jflow/codex-seat-commits/drive.py unicode` → emoji repo: rejected before session start; expected struct PermissionProfileToml.

## Maybes
- none
