# notes: conductor-drives-jflow

- One script, `scripts/conductor.py`, replaces the T3 loop and `route.py`. `SKILL.md` tells an agent to run it; a terminal runs it directly.
- Fallback trigger: a seat counts as "will not start" when its CLI is missing or its output matches the model-rejection messages measured on 2026-11-09 (claude `unrecognized_model` / "issue with the selected model", codex "model is not supported"). Copilot's message is a guess ("model ... not available"). Any other nonzero exit stops the run (row 6).
- Fallbacks come from `jflow.py seat`, since `next --json` carries no fallback. No change to jflow's contract.
- Builder session: conductor finds it from its own `end` lines in `run.jsonl`. A run whose build happened by hand has none, so its first builder step starts fresh with the takeover note.
- A failed resume means a nonzero exit with no new commit; a resumed step that committed and then failed stops instead of starting over.
- When the builder fell back to another vendor, a resume keeps the builder's own model, and `next`/`seat` get `--builder-vendor` so check moves to `other_vendor`. Found while testing; covered by `test_builder_on_other_vendor`.
- `--answer` applies only when the first `next` is a wait point; otherwise it exits 1 and runs nothing, so stale words cannot clear a later point.
- Conductor commits its own leftover log lines as `conductor SLUG: log` on exit, so the tree is clean after a stop. The answer commit touches only `notes.md`.
- Permission flags are fixed in code, not config: claude `--permission-mode auto`, codex `workspace-write` with network, copilot `--allow-all-tools`. Open: whether `auto` lets done push on a real repo with a remote; row 11 has no remote.
- Tests use the installed jflow skill and skip when it is missing. The `fake_cli.py` stand-in calls the real `jflow.py record`, so row 7 compares real summaries.
- Open: no trigger test for the new description; the skill's install copy in `~/.agents/skills/conductor` is a separate folder and is not updated by this change.
