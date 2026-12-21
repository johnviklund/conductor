# Conductor

## Verifying your work

Run `python3 .github/skills/conductor/scripts/verify.py` for full verification, passing `--jflow PATH`
or setting `CONDUCTOR_JFLOW=PATH` when JFlow is not installed in a default location. The script
requires a compatible JFlow install with `seat` and `next --json --meta`, runs the standalone offline
fixture, and fails when zero integration tests execute.

For targeted runs during `jflow check`, pass `-k PATTERN` to `verify.py` or run
`python3 -m unittest discover -s .github/skills/conductor/scripts/tests -k PATTERN`. Leave the full
verification suite to `jflow done`.
There is no separate build, typecheck or lint command.

A test or check that isolates Copilot with its own `COPILOT_CACHE_HOME` makes one cache folder per
pass, shares it across every Copilot call in that pass, and deletes it when the pass ends. Each new
cache is about 282 MB, and six of them filled the 3.1 GB per-user `/tmp` quota on 2026-11-26.

## Worktree setup

```sh
python3 --version
```
