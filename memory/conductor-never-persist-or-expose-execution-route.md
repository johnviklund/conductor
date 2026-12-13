# Keep conductor execution details and session identifiers out of persistent output
Applies when: Logs and errors exposed execution details and raw CLI output. Restarts reused persisted session identifiers, and failed cleanup left identifiers in step output.
Root cause: Conductor logged execution routes, quoted CLI errors, read session identifiers from logs and performed fallible exit work before pruning output. Untitled permission requests exposed raw tool call identifiers.
Fix: Log only model, effort and step as execution metadata. Number tool calls per step and use those numbers for untitled requests. Write conductor-specific failure reasons, keep sessions in memory, start fresh on the logged model after restart and prune step output first in close().
Evidence: dream:github/johnviklund/conductor/issues/40#comment-7663094510, dream:github/johnviklund/conductor/issues/40#comment-7663094813, dream:github/johnviklund/conductor/issues/40#comment-7663274341, dream:github/johnviklund/conductor/issues/40#comment-7663274664
Occurrences: 1 · Last confirmed: 2026-12-13 · Status: active
