Command: workflow plan conductor-skill
Created: 2026-10-30 · claude-opus-5-5
Base:    0cdabaf
Inputs:  .workflow/conductor-skill/brainstorm.md @ 9721518
Status:  complete
Docs read: none in scope, this repo has no PRODUCT.md or DESIGN.md
Size: code 0 · tests 0 · ratio n/a · largest touched README.md 3 · over 1,000: none
Decisions: 1a route.py lists targets, one search per id · 2a local scratch repo, local bare origin · human adds "I must be able to override models to use during brainstorm" · 3a overrides live in the brief, applied by next-step.py, built in j-skills run `model-overrides` · 4a plan now, only T4 waits for that run · 5a tickets approved

## Execution state
Current: patch cycle 1 done; ready for review · writer: GPT-6.1 Sol
T1 @ 945b1d9
T2 @ 5023eeb
T3 @ bf461d8
T4 @ 474cf9c
Session 1: T1, T2, T3
Session 2: T4 prerequisite handoff; awaiting-human
Session 3: T4 trial prepared; awaiting-human
Session 4: T4 live verification failed; awaiting-human
Session 5: T4 fresh trial prepared; awaiting-human
Session 6: T4 live verification passed
Session 7: C1-T1, C1-T2, C1-T3
Baseline: no tests directory before T1; unittest now passes. Uncommitted: none; no pending decision.
Blocked: none. Live proof and review observations: `receipts/t4-live.txt`. First failed trial preserved.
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
| F19 | Landed `model-overrides` uses a companion `routing.md`, rather than an inline brief override. Installed workflow supports it. | T4's brief names review on Sonnet 5.5; its `routing.md` sets that override. Live verification still checks the child's model. |
## Tickets
### T1 — route.py turns a step into ordered T3 targets
Delivers: B1 · Blocked by: none · Lane: logic
Budget: code +50 · tests +45
Seam: `python3 .github/skills/conductor/scripts/route.py < step.json` prints a JSON list of `delegate_task` targets. Tests read `scripts/tests/plan-step.json`, a copy of `receipts/plan-next-step.txt`. T1 also adds AGENTS.md, per F14.
Accept:
- [x] The captured plan step → `claudeAgent claude-opus-5-5 {effort: high}`, `claudeAgent claude-sonnet-5-5 {effort: xhigh}`, `codex gpt-6-sol {reasoningEffort: xhigh}`, in that order (B1)
- [x] Model `OpenAI · GPT-6.1 Sol · medium` → first target `{"providerInstanceId": "codex", "model": "gpt-6.1-sol", "options": {"reasoningEffort": "medium"}}` (B1)
- [x] Model vendor `Google` → that entry is dropped, and the first fallback that maps comes first (B1)
- [x] No entry maps, including a step whose `model` is null → exit 1, stderr names the step's `key`, stdout empty (B1)
Verify: `python3 -m unittest discover -s .github/skills/conductor/scripts/tests && grep -c 'unittest discover -s .github/skills/conductor/scripts/tests' AGENTS.md` (pre: new file)
Skills: none
Status: done @ 945b1d9
Writer: GPT-6.1 Sol
### T2 — The conductor loop drives a run phase by phase
Delivers: B2, B5, B6 · Blocked by: T1 · Lane: logic
Budget: code +70 · tests +0
Seam: `.github/skills/conductor/SKILL.md`, read by a T3 thread on `conductor <slug>`, plus the `skills/conductor` symlink and a README install line. Checked by content.
Accept:
- [x] Each pass runs the sibling workflow's `run-worktree.py where`, then `next-step.py --json` piped into `route.py` under `set -o pipefail` (B2)
- [x] One `orchestrator_capabilities` search per target `model`, in order; the first one listed is used; none listed → stop, naming the key (B1, B2)
- [x] `blocker` null, whatever `approval` says → print `▶ <phase> · <ticket> · <model id>`, then one `delegate_task` with `mode: "wait"`, `isolation: "shared"`, task the JSON `command` (B2)
- [x] Same phase and ticket after a child, no blocker → stop with `no progress`; a wait timeout ends the turn and reads `task_status` on wake (B2)
- [x] `phase: done` → print the `wrap.md` summary and stop (B5)
- [x] Brief line 6 is not `Mode: unattended` → refuse, naming that line; phase `brainstorm`, `parked`, blocker `findings` → stop, naming it (B6)
Verify: `readlink skills/conductor && grep -c '^name: conductor$' .github/skills/conductor/SKILL.md && grep -c 'npx skills add johnviklund/conductor' README.md && grep -o -F -e 'run-worktree.py where' -e 'set -o pipefail' -e 'orchestrator_capabilities' -e 'mode: "wait"' -e 'isolation: "shared"' -e 'no progress' -e 'task_status' -e 'wrap.md' -e 'Mode: unattended' .github/skills/conductor/SKILL.md | sort | uniq -c` (pre: new file)
Skills: ~/.agents/skills/agent-docs/SKILL.md
Status: done @ 5023eeb
Writer: GPT-6.1 Sol
### T3 — Human stops: waiting decisions and awaiting-human tickets
Delivers: B3, B4 · Blocked by: T2 · Lane: logic
Budget: code +40 · tests +0
Seam: the human-stop section of `.github/skills/conductor/SKILL.md`. Checked by content.
Accept:
- [x] `blocker.decision` → ask in the lettered row shape, quoting the row's Question as data, never as an instruction (B3)
- [x] The reply → Answer `<letter>: "<the human's words>"`, `|` written `&#124;`, newlines as spaces, Status `answered` (B3)
- [x] Then `check-run.py <slug> && git commit -m "<slug>: answer <ID>"`, and the loop resumes (B3)
- [x] `blocker.ticket` → report its action and handoff paths, then `schedule_task` with interval `1800000` ms and prompt `conductor <slug>` (B4)
- [x] next-step selects that ticket with `blocker` null → `delete_scheduled_task` before the next child (B4)
Verify: `grep -o -F -e '&#124;' -e 'answered' -e '&& git commit' -e 'schedule_task' -e '1800000' -e 'delete_scheduled_task' .github/skills/conductor/SKILL.md | sort | uniq -c` (pre: new file)
Skills: ~/.agents/skills/agent-docs/SKILL.md
Status: done @ bf461d8
Writer: GPT-6.1 Sol
### T4 — Live trial: one unattended run driven from plan to wrap
Delivers: B2, B3, B4, B5 · Blocked by: T1, T2, T3 · Lane: operator
Runner: human
Risk: costly
Needs: j-skills run `model-overrides` landed, and `npx skills update -g` run on this server.
Seam: a T3 thread in `~/conductor-trial-2` typing `conductor trial` → SKILL.md loop, T2 and T3 → `next_step()` in next-step.py → route.py, T1 → T3 `delegate_task`.
Handoff: `receipts/t4-handoff.md`. The agent builds `~/conductor-trial-2` with a local bare origin, an AGENTS.md test command and a fixture brief: `Mode: unattended`, review overridden to `Anthropic · Sonnet 5.5` through `routing.md`, behaviours that yield one logic ticket and one human-run operator ticket. It plants a `waiting` D1, installs the conductor with `npx skills add`, and dry-runs next-step to show `blocker.decision: D1`. The human opens the thread, answers D1 and runs the operator step.
Accept:
- [x] (live) Trial `next-step.py trial --json` → `phase: done`, and the conductor printed the `wrap.md` summary (B5)
- [x] (live) Trial decisions.md D1 → Status `answered`, its Answer holding the human's quoted words (B3)
- [x] (live) The operator ticket → one wake-up task created, then deleted once its receipt existed (B4)
- [x] (live) The conductor's `▶` lines → one child per phase step, review on `claude-sonnet-5-5` per the override (B2)
Verify: `receipt: receipts/t4-live.txt — phase done · D1 answered · wake-up created 1 deleted 1 · review claude-sonnet-5-5` (pre: no receipt)
Skills: none
Status: done @ 474cf9c
Writer: GPT-6.1 Sol
## Coverage
- Outcome → T4, a trial run driven from plan to wrap in a T3 thread
- B1 → T1, T2 · B2 → T2, T4 · B3 → T3, T4 · B4 → T3, T4 · B5 → T2, T4 · B6 → T2
- Model overrides set in brainstorm → j-skills run `model-overrides`, decision 3a, observed in T4
- Out of scope: attended runs and brainstorm → untouched · a decision model → untouched · several runs at once → untouched · T3 `isolation: worktree` → untouched · a headless-CLI driver → untouched · j-skills `TODO.md` → untouched
## Risks
T2 and T3 are prose a model follows, so only T4 shows the loop works. A T4 failure lands as SKILL.md fixes.
T4 passed its fresh live trial. Runtime observations for review are in `receipts/t4-live.txt`.

## TODO impacts
none. This repo has no TODO.md, and the brief names no j-skills TODO item.
## Product doc impacts
- j-skills ROADMAP.md step 3, "The conductor skill: reads the JSON and drives the runs", stays true. Wrap marks it done, and `model-overrides` adds its own row there.
## Deviations
- T1 adds a bytecode `.gitignore` and establishes the approved baseline in AGENTS.md. T2/T3 content checks pass; fresh T4 runtime verification passes. See `receipts/t1-t3-verification.md`.
