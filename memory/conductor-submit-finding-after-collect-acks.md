# Submit conductor findings after acquiring locks and collecting acknowledgements
Applies when: After a SIGKILL following finding-ack, submitting another report retained raw text and queued the unrelated finding.
Root cause: Conductor.__init__ called submit_finding before acquiring locks and before drive processed pending acknowledgements.
Fix: Defer normal submit_finding to drive after collect_acks. Queue findings in __init__ only on lock contention.
Evidence: dream:github/johnviklund/conductor/issues/43#comment-7777822628
Occurrences: 1 · Last confirmed: 2026-12-17 · Status: active
