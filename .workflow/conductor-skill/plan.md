Command: workflow plan conductor-skill
Created: 2026-10-30 · claude-opus-5-5
Base:    0cdabaf
Inputs:  .workflow/conductor-skill/brainstorm.md @ 9721518
Status:  drafting

Docs read: none in scope, this repo has no PRODUCT.md or DESIGN.md
Size: code 0 · tests 0 · ratio n/a · largest touched README.md 3 · over 1,000: none
Decisions: 1a route.py lists targets, one search per id · 2a local scratch repo, local bare origin · human adds "I must be able to override models to use during brainstorm": pending 3 where overrides live, 4 order

## Execution state
<filled by execute>

## Findings
| # | What is true | What it changes |
|---|---|---|
| F1 | The run lives in the private repo `johnviklund/conductor`, and `gh repo view` reports PRIVATE. The session started in j-skills. | Ticket paths are relative to this repo. Nothing commits to j-skills. |
| F2 | `next-step.py --json` gives `model` and each `fallback[]` entry as `{vendor, name, effort}`, with names as ROUTING.md writes them. This run's real output: plan, Opus 5.5 · high, fallback Sonnet 5.5 · xhigh, then GPT-6 Sol · xhigh. | `route.py` reads that JSON on stdin and never parses ROUTING.md, since `model()` in next-step.py already does. |
| F3 | T3 targets: Anthropic is provider `claudeAgent` with option `effort`. OpenAI is provider `codex` with option `reasoningEffort`, whose default is `low`. | `route.py` always sets the provider's effort option. The tests cover both providers. |
| F4 | T3 model ids: `claude-opus-5-5`, `claude-sonnet-5-5` turn dots into hyphens. `gpt-6.1-sol`, `gpt-6-sol` keep the dots. | `route.py` maps names by a per-vendor rule. The tests cover all four ROUTING.md models. |
| F5 | `orchestrator_capabilities` with no search returns a short list that leaves out GPT-6 Sol, a fallback. `search: gpt-6-sol` finds it. `search: claude` still omits 5 models. | B1 cannot read the default list. Availability needs one search per model id, see decision 1. |
| F6 | No routed model has a context option. Only Opus 4.6 has `contextWindow`. | `route.py` ignores `context`. |
| F7 | `approval` is `human` for plan, execute:operator and fix:operator. B2's `approval: auto` test would never start plan, against D5. unattended.md turns those stops into `waiting` rows in decisions.md. | The conductor starts a child whenever `blocker` is null and ignores `approval`. |
| F8 | next-step has a third blocker kind, `findings`, for a review with open findings and no patch plan, at next-step.py:146. It also returns phases `parked` and `brainstorm`. | Any other blocker or phase stops the loop and names it. |
| F9 | `delegate_task` with `mode: wait` times out after 10 minutes by default. The child keeps running, and `task_status` must wait until completion wakes the thread. | On a timeout the conductor ends its turn, reads `task_status` when woken, and never starts a second child. |
| F10 | An execute child that leaves a ticket `awaiting-human` returns the same phase and ticket, now with a blocker. | The loop handles a blocker first. "No progress" means no blocker and the same phase and ticket. |
| F11 | `schedule_task` has no one-shot trigger, only `interval` of at least 60 s, `fixed_time` or `webhook`. It posts to the current thread by default. | B4's wake-up is a 30-minute interval task, removed with `delete_scheduled_task` on resume. |
| F12 | Execute may move a run into `.worktrees/<slug>`, per worktrees.md. next-step needs `--repo <checkout>`. | Each loop pass runs `run-worktree.py where <slug>` before next-step. |
| F13 | `decisions()` in check-run.py:174 rejects an unknown status, and next-step then exits 1. A pipe in a cell is written `&#124;`. | B3 edits one row, then runs `check-run.py <slug> && git commit`. |
| F14 | This repo has no AGENTS.md. Execute's baseline takes its test command from AGENTS.md, per phase-3-execute.md:25. | T1 adds a short AGENTS.md with the unittest command. |
| F15 | npx skills installs workflow and conductor side by side in `~/.agents/skills/`. This server's workflow copy had no unattended.md until `npx skills update -g` ran today. git reads this private repo over https without a prompt. | The conductor finds `next-step.py` in the `workflow` folder beside its own. The trial installs with `npx skills add`. |
| F16 | check-run.py counts `*.md` files as receipts, line 65, so a SKILL.md ticket measures 0 code lines. | SKILL.md tickets budget their Markdown lines for size only and verify by `grep`. |
| F17 | Reuse search: this repo has no code yet, so no helper exists to reuse. j-skills tests use stdlib unittest. | `route.py` tests use unittest under `.github/skills/conductor/scripts/tests/`. |
| F18 | j-skills has no per-run model choice. ROUTING.md is global, `next-step.py --routing` takes one file, and phase-0-brainstorm.md writes no models. check-run.py:708 warns on a top-level run file outside its artifact list. | A brainstorm-time override needs a new place to live, see decision 3. |
