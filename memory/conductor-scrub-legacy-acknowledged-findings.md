# Scrub legacy acknowledged findings in conductor
Applies when: After an upgrade, an acknowledged failed finding retained raw text and an account marker in findings.jsonl on a plain rerun.
Root cause: collect_acks removed text only when writing a new acknowledgement, leaving previously acknowledged records untouched.
Fix: Call scrub_acknowledged_findings from collect_acks and submit_finding to backfill SHA-256 digests and remove text from acknowledged, done, and returned records.
Evidence: dream:github/johnviklund/conductor/issues/43#comment-7777821842
Occurrences: 1 · Last confirmed: 2026-12-17 · Status: active
