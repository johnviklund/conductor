# copilot-work-probe notes

- Wrong-vendor spec session: the `spec` seat is `anthropic` (`claude-opus-5-5`), and this session ran on `google` (`gemini-4-neon`, effort `high`).

## Build
- The model ID mapping only rewrites `claude-<family>-<major>-<minor>` to `claude-<family>-<major>.<minor>`. IDs with a date suffix or other shapes pass unchanged; no seat uses one today.
- The effort retry happens inside one attempt, with the same session ID, and only when the first output line is Copilot's refusal. Copilot prints it before a session starts, so the rerun cannot repeat work. It logs a `no-effort` line in `run.jsonl`. It is not a fallback, so no `fallback` line.
- The `run.jsonl` `start` and `end` lines keep the seat's own model and effort, as jflow names them.
- Row 2, 3 and 4 share one table test, `test_copilot_for_both_vendors`, which replaces the old copilot test.
- The 14 failing `wait_point` subtests fail the same way at the base; they are a non-goal.
- Row 5: Claude and Codex argv from `argv()` hash the same at `b0c8bbd` and after the change.
- Row 6, real Copilot CLI 1.0.114 on this machine: unknown model prints `Execution failed: Model "nonexistent-model-xyz" is not available.` and exits 1; unknown session prints `Error: No session, task, or name matched '...'` first and exits 1; `--model auto --reasoning-effort medium` prints `Error: Model "auto" does not support reasoning effort configuration (requested: "medium").` and exits 1.
- Row 1, run by the builder on this machine with Copilot CLI 1.0.114, Free plan, `--model auto` for build, check and done, both vendors mapped to `copilot`, in a linked worktree with no remote. The one-row spec told the first build to write `wrong`. conductor exited 0 with commits from build, check-1 (BROKEN), fix, check-2 (PROVED), done and its log; the tree is clean; `run.jsonl` has `session: "resume"` for fix and done, no `resume-failed` line, and a `no-effort` line on every step; `jflow next --json` gives `step: null`. The rerun without the flag kept the same `--session-id`, and Copilot accepted it.
Yes: done · "A" · 2026-11-24
