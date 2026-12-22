# Attribute commits to each step with a dedicated post-commit hook
Applies when: A step received credit for an outside commit, allowing a reviewer to check its own correction.
Root cause: HEAD ranges include concurrent commits, and a marked reset can move HEAD onto a commit created in a linked worktree. Reflog entries alone cannot establish which process created the commit.
Fix: Give each step a post-commit hook through GIT_CONFIG_PARAMETERS and GIT_CONFIG_COUNT (Claude Code's sandbox shell replaces the first) that records commits its own Git process creates in a file named by the step's environment. Credit only recorded commits and stop before sync if an unaccounted commit appears.
Evidence: dream:github/johnviklund/conductor/issues/40#comment-7661146957, dream:github/johnviklund/conductor/issues/40#comment-7660583510, dream:github/johnviklund/conductor/issues/40#comment-7660051879
Occurrences: 1 · Last confirmed: 2026-12-13 · Status: active
