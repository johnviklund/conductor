# Conductor --check must match horizontal whitespace in session IDs without crossing lines
Applies when: --check printed the value when session and id were separated by a tab, two spaces, or a space followed by a tab.
Root cause: The session-key and bare-word patterns required one literal space between session and id, and the gap before a bare value could cross line breaks.
Fix: Match one or more horizontal whitespace characters between session and id and before a bare value. Exclude line breaks from both gaps.
Evidence: dream:github/johnviklund/conductor/issues/44#comment-7749027213
Occurrences: 1 · Last confirmed: 2026-12-16 · Status: active
