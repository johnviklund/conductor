# conductor-github-mode notes

- Mode detection copies jflow_gh.github_mode's rule in about ten lines rather than importing jflow_gh:
  `#N` and issue URLs always, else `$JFLOW_CONFIG`'s `mode`, else `git config jflow.mode`. Importing
  would tie conductor to a private helper and its SystemExit errors. jflow.py still reports a bad config.
- `<git-dir>` is `git rev-parse --git-dir`, so in a linked worktree the log is under
  `.git/worktrees/<name>/jflow/<id>/`, as jflow's `drive.py` is. The id is the issue number for `#N`
  and URLs, the slug otherwise.
- GitHub-mode approvals always pass `--confirmed`, private repo or public. The prompt says the yes posts
  to GitHub, so the yes is the human's approval for that post; on a private repo the flag does nothing.
  Conductor does not look up whether the repo is public.
- The temp output folder is named from the run id, not the raw target: a URL target held slashes and
  made mkdtemp fail. Found by the URL test.
- Tests: `fake_gh.py` is a small stub of `gh api` covering only the endpoints jflow_gh.py calls on
  these runs. The fake CLI's GitHub branch posts receipts, notes and records through the real jflow.py.
  Four tests cover rows 1 to 6: gate and approval (rows 1, 3, 5, 6 exit 2 and 0), targets (row 2),
  resume and takeover (row 4), failed step (row 6 exit 1).
- Fix for check-1 defect 1: conductor makes `$JFLOW_CONFIG` absolute in its own environment at start, so
  jflow.py and every step session, which run in the repo, read the same file and keep GitHub mode.
  The JFLOW_CONFIG case of test_github_targets now uses a relative path from another folder; it fails
  without the fix.
- Fix for check-2 defect 1: conductor now prefixes the working folder with os.path.join instead of
  os.path.abspath, which folded `link/..` before the symlink resolved and named another file. The
  JFLOW_CONFIG case of test_github_targets now uses `link/../jflow.json` through such a symlink, which
  covers the plain relative path too; it fails without the fix.
