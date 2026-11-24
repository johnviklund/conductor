# TODO

- Add a `control` verb that drives a real conductor run in a throwaway repo, real claude build and real codex check, then reads the logs: `drive.py real` from commit c3f7487 (`.jflow/codex-seat-commits/drive.py`). Add it with `verify.maintain`; the repo has no `control` CLI yet, so `verify.create` comes first.
- Push or report the trailing `conductor <slug>: log` commit after `jflow done`: `close()` commits the final `stop` line in `run.jsonl` after `jflow done` already pushed, leaving the branch 1 commit ahead with no notice (seen on `headless-done-wait-point`, `e6c443f`, 2026-11-24).
