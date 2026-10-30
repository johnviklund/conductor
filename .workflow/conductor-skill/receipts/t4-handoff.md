# T4 live trial handoff

## Latest verification

The first trial finished through manually started workflow phases. It failed T4's conductor acceptance lines.
See `receipts/t4-trial-1-failed.txt` for transcript links and literal checks. T4 remains `awaiting-human`.
Preserve the completed trial. A fresh trial must load the conductor skill in the chosen runtime, then exercise delegation and scheduling.
The setup details below describe the original fixture; do not restart its already-done slug as a retry.

## Original preparation

The prerequisite is satisfied. j-skills `origin/main` is `5804f53`, with `model-overrides` landed.
The installed workflow supports `routing.md`; its run checker accepts the trial's review override.
`npx skills add johnviklund/conductor --global --yes --skill conductor` installed conductor beside workflow.
The installer reports success for Codex; its separate PromptScript global-install warning does not affect this trial.

The prepared repo is `/home/john/conductor-trial`, with local bare origin `/home/john/conductor-trial-origin.git`.
Its main branch is pushed at `98a9cdb`. It contains one passing default-greeting test, the unattended brief, waiting D1, and review override `Anthropic · Sonnet 5.5 · xhigh` in `.workflow/trial/routing.md`.
The brief requests one logic ticket and one human-run operator ticket. No live child or wake-up task has started.

## Human action

1. Open a T3 Code thread rooted at `/home/john/conductor-trial`.
2. Send `conductor trial`. It must ask D1 before starting a child.
3. Answer D1 with option a and your own words. Keep the answer for the final receipt.
4. Let the conductor run the phases. At the human-run operator ticket, check its handoff and execute its local receipt command.
5. Reply in that thread after writing the operator receipt, or let the scheduled wake resume it.
6. Let the conductor finish review and wrap. Save its final wrap summary and the evidence below.

The operator receipt is local to the trial at `.workflow/trial/receipts/t2-live.txt`.
Its command must check `greeting.greet("Ada") == "Hello, Ada!"`, then write exactly `approved: Hello, Ada!` followed by a newline.
The execute child supplies the exact command in its handoff. The human runs it to exercise the schedule wait.

## Dry-run proof

`python3 -m unittest discover -s tests` passes 1 test in the trial.
`python3 /home/john/.agents/skills/workflow/scripts/check-run.py trial --repo /home/john/conductor-trial` reports 0 errors and 0 warnings.
`python3 /home/john/.agents/skills/workflow/scripts/next-step.py trial --repo /home/john/conductor-trial --json` returns phase `plan`, command `workflow plan trial`, and `blocker.decision: D1`.
Trial commits passed the secret scan before pushing to the local bare origin.

## Final receipt

After the live run, write `/home/john/conductor/.workflow/conductor-skill/receipts/t4-live.txt` with observed evidence:

- The final next-step JSON has phase `done`, and the conductor printed the wrap summary.
- D1 has Status `answered`, with the human's quoted words in Answer.
- One wake-up task was created and deleted; record its ID and the tool results.
- The conductor's `▶` lines show one child per phase step, with review on `claude-sonnet-5-5`.
- Include the trial thread link and final trial HEAD so the transcript and artifacts can be checked.

Then resume `workflow execute conductor-skill`. The live acceptance lines stay unchecked until that evidence is verified.
