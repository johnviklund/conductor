# T4 fresh trial handoff

## Complete

The fresh live trial passed verification on 2026-10-31. See `receipts/t4-live.txt`.
The preparation and human steps below are retained as the handoff record.

## Preparation

The human approved a fresh trial after the first attempt failed verification.
The completed first repo remains `/home/john/conductor-trial` at `77d49bdab2b3903398fcccfb19c9125fba29eb10`, with a clean tree.
Its evidence remains in `receipts/t4-trial-1-failed.txt`.

The fresh repo is `/home/john/conductor-trial-2`, with local bare origin `/home/john/conductor-trial-2-origin.git`.
Main is pushed at `c222f0e`. The fixture is restored from the original seed in a new repository with a valid new Base.
It contains one passing default-greeting test, an unattended brief, waiting D1, and `review | Anthropic · Sonnet 5.5 | xhigh` in `.workflow/trial/routing.md`.

Both `/home/john/.claude/skills/conductor` and `/home/john/.agents/skills/conductor` contain SKILL.md and route.py identical to this repo.
Both have a sibling workflow/scripts/next-step.py. The Claude Code installation gap is repaired.
These file checks prove installation, not runtime invocation. The fresh thread must actually load conductor.
No live child or wake-up task has started in this retry.

## Human action

1. Open a fresh T3 Code thread rooted at `/home/john/conductor-trial-2`.
2. Send `conductor trial`. Verify that the agent reads the conductor skill and asks D1.
3. Answer D1 with option a and your own words.
4. Let that same conductor thread start the phases. Its dispatch lines must appear before child delegation.
5. At the operator wait, run the local command in its handoff, then reply in the conductor thread or let its scheduled wake resume it.
6. Let the conductor finish review and wrap, then provide its thread link to `workflow execute conductor-skill`.

If it asks you to launch individual `workflow` phases, stop and report that response. Manually running those phases does not verify conductor.
The operator receipt is `.workflow/trial/receipts/t2-live.txt` inside the fresh repo.
Its command checks `greeting.greet("Ada") == "Hello, Ada!"`, then writes exactly `approved: Hello, Ada!` followed by a newline.
The execute child supplies the exact command. The human runs it to exercise the schedule wait.

## Preparation proof

Fresh trial unittest passes 1 test. check-run reports 0 errors and 0 warnings.
The Claude sibling workflow's next-step JSON returns phase `plan`, command `workflow plan trial`, and `blocker.decision: D1`.
The fixture passed gitleaks before its push to the local bare origin. The first repo still passes 2 tests and is unchanged.

## Final receipt

After observing the live evidence, the executor writes `.workflow/conductor-skill/receipts/t4-live.txt` in the conductor repo:

- Final next-step JSON has phase `done`, and the conductor printed the wrap summary.
- D1 is `answered`, with Answer in the required `a: "<human's words>"` format.
- Exactly one wake-up task was created and deleted; record its ID and tool results.
- Dispatch lines and tool results show one child per phase step, with review on `claude-sonnet-5-5`.
- Include the conductor thread link and final fresh-trial HEAD.

The evidence passed; T4 is complete. The first failed trial remains preserved.
