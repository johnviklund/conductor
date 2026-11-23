# TODO

- Add a `control` verb that drives a real conductor run in a throwaway repo, real claude build and real codex check, then reads the logs: `drive.py real` from commit c3f7487 (`.jflow/codex-seat-commits/drive.py`). Add it with `verify.maintain`; the repo has no `control` CLI yet, so `verify.create` comes first.
- Guardrail: structure — read `jflow next --json`'s `wait_point` field in `conductor.py` instead of the `WAIT` blocker-prose regex, drop the stale wording from `SKILL.md:54`, and restore the 14 failing `test_conductor.py` checks · must fail on 09bade5
