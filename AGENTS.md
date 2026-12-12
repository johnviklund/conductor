# Conductor

## Verifying your work

Run `python3 -m unittest discover -s .github/skills/conductor/scripts/tests`.
During `jflow check`, run only targeted tests. Leave the full suite to `jflow done`.
There is no separate build, typecheck or lint command.

A test or check that isolates Copilot with its own `COPILOT_CACHE_HOME` makes one cache folder per
pass, shares it across every Copilot call in that pass, and deletes it when the pass ends. Each new
cache is about 282 MB, and six of them filled the 3.1 GB per-user `/tmp` quota on 2026-11-26.

## Worktree setup

```sh
python3 --version
```
