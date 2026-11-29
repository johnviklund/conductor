# TODO archive

- Guardrail: structure — read `jflow next --json`'s `wait_point` field in `conductor.py` instead of the `WAIT` blocker-prose regex, drop the stale wording from `SKILL.md:54`, and restore the 14 failing `test_conductor.py` checks · must fail on 09bade5 — done 2026-11-24 · headless-done-wait-point
- In `.jflow/` mode, push or report the trailing `conductor <slug>: log` commit after `jflow done`: `close()` commits the final `stop` line in `run.jsonl` after `jflow done` already pushed, leaving the branch 1 commit ahead with no notice (seen on `headless-done-wait-point`, `e6c443f`, 2026-11-24). — done 2026-11-29 · #4
