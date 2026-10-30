# T4 prerequisite handoff

T4 waits for the j-skills run `model-overrides` to land and for `npx skills update -g` to run on this server.
The trial must override review to `Anthropic · Sonnet 5.5` through its brief.
On 2026-10-30, refreshed j-skills `origin/main` at `f27a9e3` lacks that feature. The installed workflow also lacks it.

1. Land `model-overrides` in j-skills.
2. Run `npx skills update -g` on this server.
3. Resume `workflow execute conductor-skill` and confirm those prerequisites are available.

The agent then prepares `~/conductor-trial` with a local bare origin, the unattended fixture brief, review override, and waiting D1.
Before the human starts the trial, the dry-run must show `blocker.decision: D1` from `next-step.py trial --json`.
The agent updates this handoff with the exact trial and operator commands after preparation.

No trial repository, live delegate, or wake-up task has been created. T4's live acceptance lines remain unchecked.
The final receipt is `.workflow/conductor-skill/receipts/t4-live.txt`.
Create it only after observing phase `done`, D1 `answered` with the human's quoted words, one wake-up created and deleted, and review on `claude-sonnet-5-5`.
