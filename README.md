# conductor

A skill and a script that drive one jflow run from build through done. It reads `jflow.py next --json`, runs each step headless in the CLI its seat maps to (`claude -p`, `codex exec`, `copilot -p` or Antigravity's `agy -p`), and stops when the human has to decide.

To run a vendor's seats on Antigravity, map that vendor to `antigravity` in a conductor config, for example `{"schema_version": 1, "clis": {"google": "antigravity"}}`. Conductor then runs `agy` with `--mode auto`.

Conductor can let Jev, TypeSafe's decision model, approve the `approach`, `edits` and `done` wait points; `gate` always stays with the human. It is off by default: the skill's `config.json` holds `"jev": {"enabled": false, "model": "jev-1.13.0", "act_above": 0.7}`. Set `"enabled": true` in a conductor config and set `TYPESAFE_API_KEY` to turn it on. Conductor approves only when Jev chooses approve in both choice orders at a confidence of `act_above` or more; otherwise the human decides. The skill's `SKILL.md` has the details.

Install beside jflow with `npx skills add johnviklund/conductor`. In a repo with a ready jflow spec, run the skill's `scripts/conductor.py SLUG`, or send `conductor SLUG` to an agent session. Standard-library Python 3.9 or later, no other dependencies.
