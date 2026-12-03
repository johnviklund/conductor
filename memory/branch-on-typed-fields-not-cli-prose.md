# Expose typed CLI state for orchestration
Applies when: Conductor missed approval stops after the blocker wording changed. In a separate failure, a session quoted a resume error and conductor ran the fix twice.
Root cause: The orchestrator inferred state from human-facing text and mixed subprocess output.
Fix: Emit and consume a typed field such as wait_point in jflow next --json. For third-party resume errors without a structured signal, require a recognized startup diagnostic and a clean, unchanged worktree before retrying. Stop on ambiguity.
Evidence: dream:jflow/conductor/conductor-drives-jflow, dream:jflow/conductor/headless-done-wait-point
Occurrences: 1 · Last confirmed: 2026-11-29 · Status: active
