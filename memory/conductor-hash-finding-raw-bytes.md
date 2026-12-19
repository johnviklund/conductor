# Preserve original line endings when hashing conductor findings
Applies when: Resubmitting a CRLF copy of an acknowledged LF finding matched the unfinished finding and marked it done.
Root cause: finding_error used Path.read_text, which translated CRLF to LF before SHA-256 hashing.
Fix: Use Path.read_bytes().decode("utf-8") in finding_error to preserve original line endings before hashing.
Evidence: dream:github/johnviklund/conductor/issues/43#comment-7777823397
Occurrences: 1 · Last confirmed: 2026-12-17 · Status: active
