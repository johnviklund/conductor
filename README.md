# conductor

A skill and a script that drive one jflow run from build through done. It reads `jflow.py next --json`, runs each step headless in the CLI its seat maps to (`claude -p`, `codex exec` or `copilot -p`), and stops when the human has to decide.

Install beside jflow with `npx skills add johnviklund/conductor`. In a repo with a ready jflow spec, run the skill's `scripts/conductor.py SLUG`, or send `conductor SLUG` to an agent session. Standard-library Python 3.9 or later, no other dependencies.
