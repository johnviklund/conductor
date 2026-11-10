# notes: conductor-drives-jflow

- One script, `scripts/conductor.py`, replaces the T3 loop and `route.py`. `SKILL.md` tells an agent to run it; a terminal runs it directly.
- Fallback trigger: a seat counts as "will not start" when its CLI is missing or its output matches the model-rejection messages measured on 2026-11-09 (claude `unrecognized_model` / "issue with the selected model", codex "model is not supported"). Copilot's message is a guess ("model ... not available"). Any other nonzero exit stops the run (row 6).
- Fallbacks come from `jflow.py seat`, since `next --json` carries no fallback. No change to jflow's contract.
- Builder session: conductor finds it from its own `end` lines in `run.jsonl`. A run whose build happened by hand has none, so its first builder step starts fresh with the takeover note.
- A failed resume means the CLI is missing, or the first line of its output is its own unknown-session line (claude "No conversation found with session ID", codex "Error: thread/resume: ... no rollout found", copilot "Error: No session, task, or name matched", measured 2026-11-09) and the tree was clean before the resume and is unchanged after it, apart from conductor's log. A dirty starting tree cannot show whether the session edited it, so it stops (check-4 defect 1). The CLIs print that line before any session output, so a running session's quote never comes first; the tree check covers a session that committed or edited before failing. Each guard has its own test (check-1 and check-2 defect 2, check-3 defect 1). A tool such as mise printing first makes a real rejection stop the run instead of restarting: the safe side.
- Builder model: a resume and its fresh restart use the step's seat, unless the builder ran on a fallback of build's seat or on another vendor than the step's seat; then the builder keeps its own model, with the step's seat as its fallback (check-1 defect 1, check-2 defect 1).
- When the builder fell back to another vendor, a resume keeps the builder's own model, and `next`/`seat` get `--builder-vendor` so check moves to `other_vendor`. Found while testing; covered by `test_builder_on_other_vendor`.
- `--answer` applies only when the first `next` is a wait point; otherwise it exits 1 and runs nothing, so stale words cannot clear a later point.
- Conductor commits its own leftover log lines as `conductor SLUG: log` on exit, so the tree is clean after a stop. The answer commit touches only `notes.md`.
- Permission flags are fixed in code, not config: claude `--permission-mode auto`, codex `workspace-write` with network, copilot `--allow-all-tools`. Open: whether `auto` lets done push on a real repo with a remote; row 11 has no remote.
- Tests use the installed jflow skill and skip when it is missing. The `fake_cli.py` stand-in calls the real `jflow.py record`, so row 7 compares real summaries.
- Open: no trigger test for the new description; the skill's install copy in `~/.agents/skills/conductor` is a separate folder and is not updated by this change.
- Row 11, run by the builder on 2026-11-09 in a throwaway repo with no remote: real claude and codex drove build, check-1 (a real BROKEN row), a resumed fix, check-2 and done; `next` says Status: done, the tree is clean, 14 conductor lines. It took a repo `.jflow/config.json` naming `claude-opus-5-5`: Claude Code 2.1.321 returns 404 for jflow's default `claude-opus-5.5`, and with the null build fallback conductor stopped on the first try, as designed. Codex accepts `gpt-6.1-sol` and `gpt-6-astra`.
- The human chose to fix jflow's default Claude seat name in jflow itself, outside this run (2026-11-09): j-skills branch `jflow-claude-model-id`, commit d53d8d1, not pushed. Row 1's literal `claude-opus-5.5` holds until the installed jflow updates; the tests read the build model from jflow's config, so they pass with either.
- Refusals, the human's decision on check-1's Maybe (2026-11-09): only `yes` or `y`, trimmed and in any case, records a `Yes:` line and continues, from the terminal and from `--answer`. Any other answer stops with exit 2, records nothing and starts no step. The terminal path is tested through a pseudo-terminal from the standard `pty` module.

Checks allowed: 6
The human approved a fourth check with "option A" on 2026-11-09.
The human approved a fix and fifth check with "option A" on 2026-11-09.
The human asked for yes-only refusal handling and authorized a sixth check on 2026-11-09: "I authorize one additional check, raising Checks allowed to 6."
Yes: done · "option A yes procees" · 2026-11-10
