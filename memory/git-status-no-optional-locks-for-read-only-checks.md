# Read-only git status can rewrite .git/index
Applies when: A read-only preflight that ran git status rewrote .git/index after a tracked file's mtime changed.
Root cause: By default git status refreshes stat-cache entries in .git/index and writes the index back.
Fix: Pass --no-optional-locks to read-only git status calls and test that .git/index does not change after touching a tracked file.
Evidence: dream:github/johnviklund/conductor/issues/28#comment-7497335440
Occurrences: 1 · Last confirmed: 2026-12-08 · Status: active
