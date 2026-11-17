# codex-seat-commits notes

## Judgement calls
- The profile goes in as two `-c` overrides: `default_permissions="conductor"` and one inline TOML
  table for `permissions.conductor`. It extends `:workspace`, so Codex's own read-only rules for
  `.agents`, `.codex` and `.aws` stay, and reopens only `.git` for writes.
- OpenAI's permissions page says a `sandbox_mode` in any loaded config file wins over
  `default_permissions`. This machine's `~/.codex/config.toml` sets `sandbox_mode = "workspace-write"`,
  yet on Codex 0.169 the `-c` profile took effect: `.git` was writable and gh's config was denied.
  The checker should run row 1 with that user config in place, as it is.
- The version check runs `codex --version` before every Codex start. It is one fast call, and a
  flag to skip it was more code than it saved. A missing codex falls through to the usual fallback.
  An unreadable version stops the run, the same as an old one.
- Only 0.169 was measured. conductor refuses anything older and does not claim what an older Codex
  does with the profile.
- In the real runs, the model declined to run `ls ~/.ssh` because its policy text says the folder is
  denied. A script the model ran, `bash probe.sh`, showed the sandbox itself blocks it: `ls ~/.ssh`
  and `ls ~/.config/gh` exited 2 inside the resumed session and 0 outside. The checker may need the
  same trick for row 1.

## Outside the spec
- The suite failed at the base commit, 30 failures, before any change here. jflow's `record` now
  validates Proof columns and receipt sections, and its wait-point text now reads
  "add `Yes: gate · ...`". Commit "conductor: follow jflow's new wait-point text and record checks"
  updates the fake CLI, the fixtures and conductor's `WAIT` pattern. Without the `WAIT` fix,
  `--answer yes` and a typed yes no longer clear any wait point. It is one line of driver code
  outside this spec's goals.

## Runs by the builder
- Rows 2 and 5, 2026-11-17, real Codex 0.169 with `conductor.argv`: a fresh and a resumed session
  each committed (rc 0); `gh auth status` rc 1; `touch ~/x` rc 1; curl example.com 200; `/tmp` write rc 0.
- Row 1 is left for the checker: a full conductor run with a real claude build.

## Fix after check-1
- Defect 1: in a linked worktree the profile's `.git` rule opened only the pointer file. Codex 0.169
  also keeps the worktree's own folder, `<main>/.git/worktrees/<name>`, read-only. A write rule on the
  main `.git` alone still failed there, measured with `codex sandbox`.
- conductor now reads `git rev-parse --path-format=absolute --git-dir --git-common-dir` once and
  opens each folder by absolute path. In a plain repo both are the same `.git`, so it keeps one,
  because TOML rejects a duplicate key. The `:workspace_roots` `.git` rule is gone; the absolute
  rule covers that case.
- Rerun with real `codex exec` and conductor's new argv, in a linked worktree and a plain repo:
  ADD_RC=0, COMMIT_RC=0, SSH_RC=2, GH_RC=1 in both.
- `argv` now takes the git folders as a sixth argument, and `CODEX_PROFILE` is a template with
  `{dirs}`. The checker's `drive.py` calls the old forms, so its `worktree` and `exec` modes need
  updating before they run again.

## Fix after check-2
- Defect 1: `json.dumps` wrote a character above U+FFFF, such as 🚀 in a repo path, as a surrogate
  pair, and TOML rejects those. `toml_string` now writes such characters as they are and escapes only
  `"`, `\`, control characters and DEL, which TOML requires.
- Rerun with real `codex exec` and conductor's argv in a repo named `repo-🚀`: ADD_RC=0, COMMIT_RC=0,
  SSH_RC=2, GH_RC=1. `drive.py unicode` asserts the old rejection, so it now fails its own assertion:
  Codex starts and answers.
