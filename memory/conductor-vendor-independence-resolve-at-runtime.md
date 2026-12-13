# Enforce vendor independence for every conductor reviewer at runtime
Applies when: The extra reviewer approved edits from its own model, and runs completed despite missing or ambiguous vendor mappings.
Root cause: Independence checks covered only checkers, and the ledger stored vendor assignments that bypassed subsequent lookups.
Fix: Store only the contributing model in the ledger. Resolve its vendor from current jflow seats and stop if the mapping is missing or ambiguous. Skip the extra reviewer when its model contributed code, its vendor contributed code or authorship is unknown.
Evidence: dream:github/johnviklund/conductor/issues/40#comment-7663095436, dream:github/johnviklund/conductor/issues/40#comment-7663095153
Occurrences: 1 · Last confirmed: 2026-12-13 · Status: active
