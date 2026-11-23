# copilot-work-probe
Status: ready
Base: b0c8bbd
Serves: Any harness, any model (hq PRODUCT.md)

## Problem
`conductor.py` passes `copilot -p` flags that were never live-probed through `conductor.py` in a
linked git worktree. A base probe against Copilot CLI 1.0.114 on 2026-11-23 found two bugs:
1. `conductor.py` passes `jflow`'s default `claude-opus-5-5` unchanged, while Copilot CLI's catalog
   uses dotted Anthropic IDs such as `claude-opus-5.5`, `claude-sonnet-5.5`, and `claude-haiku-4.5`.
   Copilot rejects `claude-opus-5-5` as unavailable.
2. `conductor.py` always passes `--reasoning-effort`, so Copilot exits 1 on models without reasoning
   effort support, including `auto`, `claude-haiku-4.5`, and `gpt-4.1`, with
   `Error: Model "<id>" does not support reasoning effort configuration`.

The personal Copilot account on `mac-mini-old` is on the Free plan, where the catalog reports zero
picker models and Copilot accepts only `--model auto`. Roadmap item `copilot-work-probe` in
https://github.com/johnviklund/hq/blob/main/ROADMAP.md.

## Goals
1. In a throwaway linked git worktree, `conductor.py` drives a real Copilot CLI run through build,
   check, resumed fix, check, and resumed done. Every step commits cleanly.
2. When calling `copilot`, `conductor.py` maps hyphenated Anthropic model IDs such as
   `claude-opus-5-5` to dotted IDs such as `claude-opus-5.5`. Already-dotted and non-Anthropic IDs
   such as `gpt-6.1-sol` pass unchanged.
3. When Copilot says a model does not support reasoning effort configuration, `conductor.py` reruns
   the step without `--reasoning-effort`. Models that support it keep `--reasoning-effort`.
4. Mapping both `anthropic` and `openai` to `copilot` passes each vendor's model ID, effort flag,
   session ID, and resume flag cleanly.

## Non-goals
- Enabling Copilot's `--sandbox` MXC flag or host allowlists, which belong to `sandboxed-runs`.
- Fixing the 14 failing `wait_point` subtests tracked in `TODO.md`.
- Copying any work repo data off the work laptop.
- Changes to `jflow`, Claude Code argv, or Codex argv.

## Constraints
- Must not break: Claude Code and Codex argv; Copilot fallback on unavailable models and
  failed-resume takeover; `jflow` run by hand.
- Ask first: nothing.
- Gate: none. The live row runs in a throwaway linked worktree with no remote.
- Budget: one probe plus about 20 lines in `conductor.py`.

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | In a throwaway linked git worktree, `conductor.py` drives a real Copilot CLI run through build, check, resumed fix, check, and resumed done, committing cleanly at each step | real `conductor.py` and Copilot CLI 1.0.114 in a throwaway linked worktree, no remote, `--model auto` | drive a one-row spec whose first build fails check-1 and passes after fix; inspect git log, git status, and `run.jsonl` | exits 0; tree clean; commits from build, check-1, fix, check-2, done; `run.jsonl` shows `session: "resume"` for fix and done with zero `resume-failed` lines; `jflow next --json` reports `step: null` | new | red |
| 2 | Hyphenated Anthropic model IDs map to Copilot's dotted IDs while dotted and OpenAI IDs pass unchanged | `conductor.py` with fake CLIs, both vendors mapped to `copilot` | run default seats `claude-opus-5-5` at `medium` and `gpt-6.1-sol` at `high`, plus `claude-sonnet-5.5`; inspect logged argv | build and done pass `--model claude-opus-5.5 --reasoning-effort medium`; check passes `--model gpt-6.1-sol --reasoning-effort high`; `claude-sonnet-5.5` passes unchanged; resumed steps carry the build session ID | new | red |
| 3 | A Copilot model that rejects `--reasoning-effort` runs without it, while reasoning models keep it | `conductor.py` with fake CLIs, both vendors mapped to `copilot` | fake `copilot` exits 1 with `does not support reasoning effort configuration` when `--reasoning-effort` is passed to `claude-haiku-4.5`, and accepts `gpt-6.1-sol` with `--reasoning-effort high` | build and done retry without `--reasoning-effort` and exit 0; check receives `--reasoning-effort high`; zero `fallback` lines | new | red |
| 4 | Copilot unavailable-model fallback and failed-resume takeover still work | `conductor.py` with fake CLIs, both vendors mapped to `copilot` | reject `gpt-6.1-sol` so check falls back to `gpt-6-astra`, and fail resume with `Error: No session, task, or name matched` | exits 0; `fallback` line names `gpt-6-astra`; `resume-failed` line logged and fresh session completes the step | keep | green |
| 5 | Claude Code and Codex runs are unchanged | `conductor.py` with fake CLIs | run `test_unattended_run_and_log`, `test_codex_profile`, `test_codex_profile_in_linked_worktree`, and `test_old_codex_stops`, and diff Claude and Codex argv against `b0c8bbd` | all four tests pass and Claude and Codex argv are identical to `b0c8bbd` | keep | green |
| 6 | Real Copilot CLI 1.0.114 error strings still match `REJECTED` and `NO_SESSION` | real `copilot` binary and `conductor.py` regexes | run `copilot -p hi --model nonexistent-model-xyz` and `copilot -p hi --resume 00000000-0000-0000-0000-000000000000` | both exit nonzero; unknown-model text matches `REJECTED`; unknown-session first non-empty line matches `NO_SESSION` | keep | green |

## Human checks
- On the work laptop with Copilot Business or Enterprise, run a throwaway linked-worktree probe with `conductor.py`. Map `anthropic` and `openai` to `copilot` using two real vendor models from the work catalog, such as `claude-opus-5.5` at `medium` and `gpt-6.1-sol` at `high`. Confirm build commits on the first vendor, check commits on the second vendor, and resumed fix commits on the first vendor. Confirm work organization sandbox or permission policy allows `git add` and `git commit` in a linked worktree.
