# TODO

- Add a `control` verb that drives a real conductor run in a throwaway repo, real claude build and real codex check, then reads the logs: `drive.py real` from commit c3f7487 (`.jflow/codex-seat-commits/drive.py`). Add it with `verify.maintain`; the repo has no `control` CLI yet, so `verify.create` comes first.
- In `.jflow/` mode, push or report the trailing `conductor <slug>: log` commit after `jflow done`: `close()` commits the final `stop` line in `run.jsonl` after `jflow done` already pushed, leaving the branch 1 commit ahead with no notice (seen on `headless-done-wait-point`, `e6c443f`, 2026-11-24).
- Simplify: `test_refusal_records_nothing` runs 24 full conductor fixtures (2 wait points × 6 answers × 2 input paths), 39 s of the 143 s suite. Test the yes/y answer check directly and keep one end-to-end refusal for `--answer` and one for terminal input · retro conductor-github-mode, 2026-11-25
- Antigravity on an account without auto mode: `agy --mode auto` falls back to the default mode. On 1.5.17 a headless step there still edited and committed, but a later `agy` whose default mode prompts would stall the step. Recheck on each new `agy` version · #1
