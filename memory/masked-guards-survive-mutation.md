# A broad `except` and a guard can mask each other, so deleting either one leaves the suite green
Applies when: reviewing or writing error handling that has both a guard (`if not x: continue`) and a wide `except` around the same code.
Root cause: each one absorbs the failure the other would have raised, so a test that passes with both present also passes with either removed.
Fix: mutate each guard and each `except` member by name, not a sampled sweep; narrow the `except` to the error the code raises itself. Exam case: `missed-router-catch-masks-guard` in j-skills-evals.
Evidence: conductor-skill
Occurrences: 1 · Last confirmed: 2026-10-31 · Status: active
Enforced by: judgement
