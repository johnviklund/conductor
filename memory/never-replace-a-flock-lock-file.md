# Never rename a new file over a flock-based lock file
Applies when: A reader holding an fd from before a conductor restart reported 'stopped' while a new conductor ran. Earlier, a reader found the lock held but read the dead previous conductor's pid.
Root cause: The first fix locked the existing file and then truncated and rewrote its JSON, so the lock appeared before the new content. The second fix wrote a private file and renamed it over the path, which made early readers' flock test a replaced inode.
Fix: Keep one inode for the life of the lock path. Write the JSON in place, then take the exclusive flock. Readers re-open the path and probe with LOCK_SH. Serialize starters on a separate folder lock.
Evidence: dream:github/johnviklund/conductor/issues/25#comment-7446032065, dream:github/johnviklund/conductor/issues/25#comment-7445278251
Occurrences: 1 · Last confirmed: 2026-12-06 · Status: active
