# headless-done-wait-point notes

- jflow capitalizes the first letter of a blocker, so stdout reads "Approve the proposed edits" and
  "Approve the approach". Rows 3 and 6 name the phrase in lower case; the tests compare without case.
- A wait-point stop now ends with "To approve, rerun with --answer yes; conductor then commits a
  Yes: POINT line." jflow's blocker no longer names the point, and test_human_stops and
  test_answer_clears_only_its_point look for "Yes: gate" and "Yes: done" in stdout.
- The old stop added "." after the blocker, which already ends "Reply A or B.", so it printed "..". Dropped.
- The unattended notice goes on every done prompt, including the one after `Yes: edits`; done.md
  says to make the edits once a `Yes: edits` line follows them, so the notice does no harm there.
- test_human_stops looked for "row 2 BLOCKED"; current jflow prints "Row 2, BLOCKED". Updated the string.
- Row 6 uses a pre-written `## Approach`, so the build after `Yes: approach` takes over with a fresh
  session: run.jsonl names no builder session yet. The resume path is covered by fix and done tests.
- Fix check-1 defect 1: Ctrl-D at a terminal prompt now counts as a refusal, exit 2, with the stop logged. The refusal test adds "\x04" for both gate and edits; both cases failed before the fix.
