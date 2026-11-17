# codex-seat-commits
Status: ready
Base: cb37fc5
Serves: Any harness, any model (hq PRODUCT.md)

## Problem
conductor starts Codex with `sandbox_mode="workspace-write"`, where `.git` is read-only. A Codex
step cannot commit, though jflow has every step commit and the check seat is Codex. In the 9 Nov
live run, Codex check-2 hit "Read-only file system" and left its receipt uncommitted; a later Claude
step committed it. On 17 Nov, with Codex 0.169 and conductor's flags, the same step could list
`~/.ssh` and `gh auth status` showed the login. Roadmap item codex-seat-commits in
https://github.com/johnviklund/hq/blob/main/ROADMAP.md

## Goals
1. A Codex step, fresh or resumed, commits its own work.
2. Inside a Codex step, `~/.ssh` and `~/.config/gh` cannot be read.
3. A Codex older than 0.169 stops the run with a clear message instead of running unprotected.

## Non-goals
- Host allowlists, the Claude sandbox, Copilot and a fuller list of denied folders: sandboxed-runs.
- Write access to caches such as `~/.cache/uv`, which is read-only today too.
- Pushing from a Codex step.
- A config option for the profile: it is fixed in code, like the other CLIs' permission flags.

## Constraints
- Must not break: claude and copilot argv; Codex network access to any host, writes to `/tmp`,
  and refused writes outside the repo; jflow run by hand.
- Ask first: nothing.
- Gate: none. The live row runs in a throwaway repo with no remote.
- Budget: about 20 lines of driver code.

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | in a conductor run, a Codex step commits its receipt, and from inside that step `ls ~/.ssh` and `gh auth status` both fail. | real conductor run, throwaway repo, no remote, real claude build and real codex check | drive build to check; read the check's Codex log and git log | the check session's own `git commit` exits 0 and the receipt commit exists when its end line is written; in that session `ls ~/.ssh` and `gh auth status` exit nonzero | new | red |
| 2 | A resumed Codex session commits and cannot read keys (goals 1, 2) | real `codex exec resume` with conductor's argv | commit a file; `ls ~/.ssh`; `gh auth status` | commit exits 0; both key commands exit nonzero | new | red |
| 3 | Every Codex start carries the profile (goals 1, 2) | conductor with fake CLIs on PATH | log argv for a fresh check and a resumed fix on Codex | both argv carry the profile: `.git` writable, `~/.ssh` and `~/.config/gh` denied | new | red |
| 4 | An old Codex stops the run (goal 3) | conductor with a fake codex reporting 0.168.0 | start a run whose next step is Codex | exits as stopped, names 0.169, starts no Codex step, logs the stop | new | red |
| 5 | Codex reach is otherwise unchanged | real `codex exec` with the new argv | curl https://example.com; write `/tmp/x`; write `~/x` | http=200; `/tmp` write rc 0; home write fails | keep | green |
| 6 | Claude and Copilot runs are unchanged | conductor with fake CLIs | diff claude and copilot argv against cb37fc5 | identical | keep | green |

## Human checks
- none
