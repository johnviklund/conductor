# Worklog — bounded, rolling, newest first; points into git, never a source of truth.

## 2026-12-21 · #56 · caller-supplied policy ceilings, verified local routes, sandbox intersection, and safe denial logs · gemini-4-neon
- Added `conductor_policy.py` and `--policy FILE` (versioned JSON outside repo and `.git`, persisted in host-only state) so callers can cap `hosted_agents`, `jev`, `github`, `git_push`, and sandbox ceilings for one run without widening on resume or via repo/`.git`/sandbox overrides. Built-in CLIs count as hosted by default; with `hosted_agents: false`, conductor requires bound local-only loopback routes in host config `routes` (binding `claude` via `ANTHROPIC_BASE_URL`, `copilot` via `COPILOT_PROVIDER_BASE_URL` without `COPILOT_PROVIDERS_CONFIG`, `codex` via conductor-injected `model_provider="conductor_local"` / `base_url` / `CODEX_CONFIG` preserved across ACP preflight probes, and always denying `antigravity`), re-verifying loopback resolution and no-redirect HTTP probes before every call. Policy sandbox ceilings intersect with host sandbox settings across all calls (rejecting non-enforcing `antigravity`), denials log `policy-denied` with safe capability/reason values and zero payload/path/URL/secret/account leaks, `--check --policy` stays read-only, and standalone defaults without saved or supplied policy stay unchanged. Documented in `SKILL.md` with offline tests in `test_policy.py`.
- Commits: 217682a, 2122e27, 6b5628c, 760529c
- jflow: 7 sessions · 3 fix rounds · 7 rows · 0 accepted · check 6 defects · net code +792 · tests +732 · docs +68

## 2026-12-21 · #55 · conductor verification script, strict find_jflow, slirp4netns stub, and pinned CI workflow · gemini-4-neon
- Added `.github/skills/conductor/scripts/verify.py` (documented in `AGENTS.md`) to check JFlow compatibility for `seat` and `next --json --meta`, run an offline standalone fixture through build and independent check, report executed integration and skipped counts, and fail when zero integration tests execute while allowing optional skips. Updated `find_jflow` in `conductor.py` to reject broken `--jflow` or `CONDUCTOR_JFLOW` paths without `HOME` fallback, added a test-only `slirp4netns` stub inside `test_acp_copilot`, updated `test_copilot_home` to use `hide_tool("slirp4netns")` so shared-directory `git` stays usable in CI, and added `.github/workflows/verify.yml` with sibling checkouts for Conductor and `johnviklund/j-skills` pinned at `6c49497c863fea6f4cf75afa465ca648e7f5ea60`.
- Commits: eb12963, 7b22660
- jflow: 5 sessions · 1 fix rounds · 7 rows · 0 accepted · check clean · net code +312 · tests +253 · docs +11

## 2026-12-20 · #45 · hide missing CLIs from PATH without dropping git or breaking git wrappers · gemini-4-neon
- Added `ConductorTests.hide_tool` in `test_conductor.py` so `test_antigravity` and `test_usage_fallback_and_wait_point` hide only the targeted CLI from `PATH` with thin `sh` `exec` forwarders that keep `git` and invocation-relative `../libexec/git` wrappers usable, and added `test_hide_tool_path_layouts` covering shared-with-git, shared-with-wrapped-git, separate-directory, and absent-tool layouts for both `agy` and `claude` without real accounts or running canaries.
- Commits: 6e1a144, 349d632
- jflow: 5 sessions · 1 fix rounds · 3 rows · 0 accepted · check 1 defects · net code +0 · tests +135 · docs +0

## 2026-12-16 · #43 · conductor drops raw finding text on acknowledgement and resumes from exact SHA-256 resubmission · gemini-4-neon
- When a builder acknowledges a finding, conductor strips `text` from `findings.jsonl` and keeps only the finding id and full 64-hex SHA-256 digest, scrubbing legacy acknowledged records as well. After a failed or interrupted fix, conductor stops with exit 1 until the coordinator resubmits an exact UTF-8 byte match with `--finding FILE`, keeps the resubmitted text in memory only while resuming without duplicating commits, and refuses non-matching or lock-contended submissions without writing text. Documented in `SKILL.md`, with file- and GitHub-mode tests. One `[edge]` defect stays open: after a `SIGKILL` following `finding-ack` while another run holds `checkout.lock`, contention skips acknowledgement recovery and queues an unrelated report.
- Commits: df68df3, f87a43d
- jflow: 4 sessions · 1 fix rounds · 6 rows · 0 accepted · check 4 defects · net code +143 · tests +238 · docs +14

## 2026-12-16 · #44 · conductor probes commit attribution before build and falls back when a client's shell drops the hook · claude-opus-5-5
- Before `jflow build`, conductor has the build client make one disposable commit in a throwaway repo and checks that the step's post-commit hook recorded it. On a failure it falls back to the next named build seat that passes and keeps an independent checker, or stops before build with a reason. The probe leaves no commit, reflog entry, dirty file, ledger entry or GitHub write, `--check` stays read-only, and redaction masks a keyed value whole. `--attribution CLI:MODEL[:EFFORT]` measured the real clients once: Claude Code FAIL because its shell drops `core.hooksPath`, and Codex, Copilot and agy PASS. Copilot's model and every client's effort were requested, not confirmed.
- Commits: b55492f, 6c3536a, 6d444df, 71d0503, e8da875, 812ad3f
- jflow: 13 sessions · 4 fix rounds · 9 rows · 0 accepted · check 5 defects · net code +201 · tests +238 · docs +30

## 2026-12-13 · #40 · conductor takes acknowledged coordinator findings, attributes commits and keeps execution details out · claude-opus-5-5
- A per-step `post-commit` hook records only the commits each step creates, as step, model, effort, commit IDs and time, in a ledger outside the repo; vendors resolve from jflow's seats at runtime, unknown or unmapped authorship stops the run, and the checker and Jev skip every contributing vendor. `conductor.py SLUG --finding FILE` hands a finding to the builder, which must acknowledge its ID; unacknowledged findings retry with the same ID and acknowledged unfinished ones resume without duplicate fixes. Logs, events, messages and kept files no longer carry CLI, transport, vendor, session IDs or raw CLI output, and builder sessions live only in memory. Row 11 accepted with one open defect: an acknowledged finding whose fix fails keeps its text until done.
- Commits: 2840c87, 20af58b, a9db7b7, 87f48e1, 80d33d0, c1ace92, f6b1cd0, f43aa10, a9e7cfd, 0e9ca00, 493f90a
- jflow: 13 sessions · 9 fix rounds · 12 rows · 2 accepted · check 16 defects · net code +378 · tests +537 · docs +105

## 2026-12-12 · #37 · conductor passes HQ steering doc paths into build, check and fix prompts · claude-opus-5-5
- Conductor reads the `docs` map from the checkout's own `<git-dir>/jflow/<id>/hq-context.json` and lists each path as a JSON string in the build, check and fix prompts, so unattended builders and checkers read the HQ's steering documents. No other HQ field reaches a prompt, a missing or empty context changes nothing, and a malformed file, including a `docs` value that is not a map, stops before any step. Documented in `SKILL.md`, with two regression tests.
- Commits: ca1a3bb, d78b70c
- jflow: 5 sessions · 1 fix rounds · 4 rows · 0 accepted · check 1 defects · net code +30 · tests +66 · docs +12

## 2026-12-08 · #2 foreman · conductor adds PR/fork guards, head-SHA freshness, starter steering, and gate-label sync · gemini-4-neon
- Added live GitHub PR state, fork, and `jflow/<issue>` branch refusal before steps, notes, and syncs, plus head-SHA freshness checks before `check` and before syncing `check` receipts or `pr ready` with `sync-context.json` retry preservation. Added `<git-dir>/jflow/<id>/starter.json` starter persistence and starter-only `--answer` steering checks (`--actor`, `steering.service_accounts`, bot and sandbox blocks), opt-in `--gate-label` and `labels.gate_label` sync on exit 2 and exit 0, config and CLI validation without echoing secrets, disabled defaults in `config.json`, documentation in `SKILL.md`, and unit tests.
- Commits: f8c77fa, feb1968, fcca65b, bdb9187
- jflow: 6 sessions · 3 fix rounds · 7 rows · 0 accepted · check 3 defects · net code +416 · tests +539 · docs +46

## 2026-12-07 · #28 conductor-preflight · conductor adds a read-only --check preflight check · gemini-4-neon
- Added `conductor.py --check [slug|#N|issue URL]` to verify conductor config, resolved sandbox and Jev settings, `jflow` mode and seats (including fallbacks and `other_vendor`), working tree cleanliness with `--no-optional-locks`, `gitleaks`, `gh` auth in GitHub mode, `codex` 0.169+, Linux `slirp4netns` for sandboxed Copilot hosts, and deduplicated ACP handshakes or headless binaries without sending `session/prompt` or mutating git or GitHub. Isolated Codex `TMPDIR`, Codex wrappers, `COPILOT_HOME`, and stderr logs in one deleted temp folder, documented `--check` in `SKILL.md`, and added unit tests.
- Commits: 133019c, 1a5c0da
- jflow: 4 sessions · 1 fix rounds · 8 rows · 0 accepted · check 3 defects · net code +323 · tests +391 · docs +50

## 2026-12-07 · #27 sandbox-chromium-sockets · conductor allows local Unix sockets in Codex and Claude sandboxes and uses a short Codex TMPDIR · gemini-4-neon
- Added a boolean `sandbox.allow_local_unix_sockets` setting, defaulting to `false`, globally and under `sandbox.repos.<name>`, including linked worktree common-root resolution. When enabled with sandboxing on, Codex sets `dangerously_allow_all_unix_sockets` and Claude Code sets `allowAllUnixSockets`, while denying `/run`, `/var/run` and `/tmp` outside the step's private `TMPDIR` so headless Chromium checks such as `verify-hq` pass without disabling the sandbox. Where `/var/run` symlinks to `/run`, Codex denies `/run` alone because bubblewrap refuses symlink mounts. Sandboxed Codex steps now create a 33-character private `TMPDIR` under `/tmp` with the `conductor-_<tag>-` prefix when `/tmp` is writable, cleaned up on exit 0 and during 7-day pruning, and `SKILL.md` documents the option.
- Commits: ccd50c9, c92dbf3
- jflow: 5 sessions · 1 fix rounds · 7 rows · 1 accepted · check 2 defects · net code +33 · tests +158 · docs +9

## 2026-12-06 · #30 strip-agy-acp-env · conductor strips inherited Antigravity and SSH env vars for agy · gemini-4-neon
- On every `agy` launch, over ACP or headless, fresh or resumed, with the sandbox on or off, conductor strips `SSH_CONNECTION`, `GEMINI_HOME`, `ANTIGRAVITY_APP_DATA_DIR`, `AGY_ACP_FORCE_FILE_STORAGE`, and `SECURE_KEY_CONTAINER_BACKEND` from the child environment while leaving its own environment, `git`, `jflow.py`, and all other CLIs untouched. Documented the five variables in `SKILL.md`, added regression tests, and cleared outer conductor ACP variables in `ConductorTests.setUp` and `fake_acp.py`.
- Commits: bfb5f92, e2b9688
- jflow: 4 sessions · 1 fix rounds · 5 rows · 0 accepted · check clean · net code +7 · tests +123 · docs +4

## 2026-12-05 · #25 run-liveness · conductor holds conductor.lock so readers can tell a live run and a second start is refused · claude-opus-5-5
- While it runs, conductor holds an exclusive `flock` on `<git-dir>/jflow/<id>/conductor.lock`, whose JSON names its `pid`, `started_at`, `slug` and `repo`. A reader's non-blocking shared `flock` tells a live conductor from a stopped, killed or rebooted one. A lifelong non-blocking lock on the run folder makes any second start, `--answer` and `#03` included, exit 1 at once with no writes. The file is never replaced or deleted, and the JSON is written before the file lock, so a held lock always names its holder. External `SIGTERM` to that pid cancels the run as before.
- Commits: 5497ea9, f73d03c, eb580e4
- jflow: 5 sessions · 2 fix rounds · 7 rows · 0 accepted · check 4 defects · net code +47 · tests +157 · docs +39

## 2026-12-05 · #22 conductor-step-usage · conductor records each step's tokens, active time, harness, lane and policy · claude-opus-5-5
- After each step that exits 0, conductor runs `jflow.py usage` with the step's `active_seconds`, the token counts the CLI reported, its harness, and `--lane` and `--selection-policy` when given or on a fallback seat. Tokens come from ACP's `session/prompt` usage, Claude Code's result line, Codex's `turn.completed` lines, agy's JSON and Copilot's `--usage-output-file`. A CLI that reports none gets no `tokens`. Bad or secret-like flags and a failing `jflow.py usage` exit 1. One `[edge]` defect stays open: a `--lane` value that starts with `-` is split when passed on.
- Commits: b783c90, 796ba1c, 124d364
- jflow: 5 sessions · 1 fix rounds · 7 rows · 0 accepted · check 5 defects · net code +115 · tests +331 · docs +29

## 2026-12-01 · #18 acp-steps · conductor runs claude, codex and agy steps over ACP · claude-opus-5-5
- Claude Code, Codex and Antigravity steps run over ACP by default, through `claude-agent-acp`, `codex-acp` and `agy acp`. Conductor answers permission requests itself, prints tool calls as they happen or as `--events json` lines, and cancels a running step on `SIGINT` or `SIGTERM` without syncing its queued writes. `"transport": "headless"` restores `-p` and `exec`. codex-acp ignores a permission profile set only in `CODEX_CONFIG`, so conductor starts its Codex through a `CODEX_PATH` script that adds the profile, and stops any Codex session in another mode. Row 1 proved on the real CLIs at check-6.
- Commits: 1606cc7, 13f62ec
- jflow: 8 sessions · 1 fix rounds · 9 rows · 0 accepted · check 2 defects · net code +349 · tests +392 · docs +61

## 2026-11-30 · #16 sandboxed-github-mode · GitHub-mode steps run without the GitHub login, through jflow stage and sync · claude-opus-5-5
- Every step is denied `~/.ssh` and `~/.config/gh` in both modes, and conductor adds no GitHub host. In GitHub mode, conductor runs `jflow.py stage` before each step, runs the step with `JFLOW_GH_LOCAL=1`, and runs `jflow.py sync` after each step that exits 0. A failed sync keeps `outbox.jsonl` for the rerun. A failed or interrupted step's queued writes are never sent.
- Commits: 046350c, 8a8b7c8
- jflow: 5 sessions · 1 fix rounds · 7 rows · 0 accepted · check 1 defects · net code +40 · tests +195 · docs +13

## 2026-11-29 · #4 sandboxed-runs · every conductor step runs in its CLI's own sandbox, and conductor pushes after done · claude-opus-5-5
- By default, Claude, Codex, Copilot and agy steps run in their CLI's own sandbox: writes stay in the repo and git folders, `~/.ssh` is hidden (and `~/.config/gh` outside GitHub mode), and only hosts in the new `sandbox` config block are reachable. Outside GitHub mode, conductor pushes after done from outside the sandbox, with a `gitleaks` scan first when there is no pre-push hook.
- Commits: 012e393, f2367e6, 8a8e839, eb1df47, 53fc6ba, bfec988
- jflow: 6 sessions · 2 fix rounds · 8 rows · 0 accepted · check 3 defects · net code +126 · tests +163 · docs +54

## 2026-11-27 · #7 conductor-answer-non-wait-point · conductor sends --answer to the builder at non-wait-point human stops · claude-opus-5-5
- At a `role: human` stop with no `wait_point`, such as `[edge]`-only defects or the check cap, conductor exits 2 with a rerun-with-`--answer TEXT` hint; on rerun it logs an `answer` event and sends jflow's question and the reply to the builder session as an `accept` step, resumed or taken over, then carries on. The reply counts once, Jev stays out, and a blank or unneeded `--answer` exits 1 before any session.
- Commits: 75a3111
- jflow: 3 sessions · 0 fix rounds · 5 rows · 0 accepted · check clean · net code +15 · tests +91 · docs +19

## 2026-11-27 · #9 temp-cleanup · conductor deletes its step log folders from the temp dir · claude-opus-5-5
- On exit 0 conductor deletes the run's `conductor-<id>-*` log folders; on exit 1, 2 or 130 it keeps a non-empty one and prints `Step logs: PATH`, and deletes an empty one; every run deletes `conductor-*` folders older than 7 days. Tests give conductor its own `TMPDIR`, so the suite leaves no folders behind. `AGENTS.md` states the one-`COPILOT_CACHE_HOME`-per-pass rule.
- Commits: 5b4f646
- jflow: 3 sessions · 0 fix rounds · 7 rows · 0 accepted · check clean · net code +23 · tests +31 · docs +8

## 2026-11-26 · #5 conductor-jev · conductor lets Jev approve the approach, edits and done wait points · claude-opus-5-5
- With `jev.enabled` and `TYPESAFE_API_KEY` set, conductor asks TypeSafe's Jev in both choice orders, `hq`'s request shape, and records `Yes: POINT · "jev (0.90)"` only when both approve at `act_above` or more; `gate`, `--answer`, bad replies and failed requests stay with the human, and each call logs a conductor `jev` event. Off by default. Proved against a local stub only: the live API is the PR's Human check.
- Commits: 023c688 73cbaef
- jflow: 4 sessions · 1 fix rounds · 9 rows · 0 accepted · check 4 defects · net code +70 · tests +190 · docs +33

## 2026-11-25 · #1 antigravity-harness · conductor runs jflow seats on Antigravity's agy · claude-opus-5-5
- A vendor mapped to `antigravity` runs `agy -p --model --effort --output-format json --mode auto`; conductor logs agy's `conversation_id`, resumes it with `--conversation`, kills a resumed agy on its "conversation not found" warning so the takeover runs instead, and falls back on a rejected model or a missing agy. Row 1 proved on real agy 1.5.17 outside the Codex sandbox.
- Commits: 985bbe6 13b55b4 02ff0ee
- jflow: 5 sessions · 1 fix rounds · 8 rows · 0 accepted · check 1 defects · net code +34 · tests +72 · docs +8

## 2026-11-25 · conductor-github-mode · conductor drives jflow's GitHub issue and pull request mode · claude-opus-5-5
- `conductor.py` takes `#N`, issue URLs and `jflow.mode github` slugs, logs to `<git-dir>/jflow/<id>/conductor.jsonl` with no log commit, posts `Yes:` lines through `jflow.py note --confirmed`, and lets Codex read `~/.config/gh` in that mode only. A relative `$JFLOW_CONFIG` reaches step sessions as an absolute path. Proved on fake CLIs and a fake `gh api` only.
- Commits: d56b95c c24f582 95d3d39
- jflow: 5 sessions · 2 fix rounds · 8 rows · 0 accepted · check 2 defects · net code +47 · tests +188 · docs +20

## 2026-11-24 · headless-done-wait-point · conductor reads jflow's wait_point field and stops at the new edits point · claude-opus-5-5
- `conductor.py` reads `wait_point` from `jflow next --json` instead of matching blocker prose, so `approach`, `gate`, `done` and `edits` stop again. Done prompts say the session is unattended, so done writes `## Proposed edits` and conductor stops at `edits`. Ctrl-D at a prompt refuses. `SKILL.md` names all four points.
- Commits: cbdacf5 f3ad2bf
- jflow: 4 sessions · 1 fix rounds · 8 rows · 0 accepted · check 1 defects · net code +5 · tests +60 · docs +2

## 2026-11-24 · copilot-work-probe · conductor runs Copilot with dotted Anthropic model IDs and without effort on models that refuse it · claude-opus-5-5
- On copilot, `claude-opus-5-5` becomes `claude-opus-5.5`, and a step whose model refuses `--reasoning-effort` runs again without it. A real Copilot CLI 1.0.114 run with `--model auto` went through build, check, fix, check and done in a linked worktree.
- Commits: 58d2c8a 53259da 67068d4
- jflow: 3 sessions · 0 fix rounds · 6 rows · 0 accepted · check clean · net code +15 · tests +27 · docs +0

## 2026-11-18 · codex-seat-commits · Codex steps commit their own work and cannot read ~/.ssh or ~/.config/gh · claude-opus-5-5
- conductor starts Codex in a permission profile that extends `:workspace`, opens the repo's git folders by absolute path, a linked worktree's included, and denies the key folders; Codex older than 0.169 stops the run. Also fixed the fixtures and `WAIT` pattern for jflow's new receipt and wait-point formats.
- Commits: e5e05f1 bace455 0956c2d b4f2e8e
- jflow: 5 sessions · 2 fix rounds · 6 rows · 0 accepted · check 2 defects · net code +28 · tests +50 · docs +2

## 2026-11-10 · conductor-drives-jflow · conductor runs a jflow run headless from build to done in claude, codex or copilot · claude-opus-5-5
- `conductor.py` replaces the T3 loop and `route.py`: it loops on `jflow next --json`, resumes the builder session, uses named fallbacks, stops at wait points, and approves one only on a plain yes.
- Commits: ba4eb98 c4c98ea e521efc 3c9d68b 28844c3 7b65ee7 547224c 750728d 969c02a cefbe84 78e5c99 b61945c ced4aba 0915b3b 67c14f0 f6cd359 55c6eed 1cf5d4a 22bd039 dd4b611
- jflow: 8 sessions · 5 fix rounds · 11 rows · 0 accepted · check 6 defects · net code +234 · tests +362 · docs -34

## 2026-10-31 · conductor-skill · the conductor skill drives one unattended j-skills run from plan to wrap · claude-sonnet-5-5
- `conductor` skill: SKILL.md loop, `route.py` model-to-T3-target router with tests, human-stop and wake-up handling.
- Live trial drove a fixture run to done with a review override; cycle 1 fixed one P1 and two P2.
- Commits: 945b1d9 5023eeb bf461d8 474cf9c 30fd6e4 265adad 28213ac
- Review: ship as-is @ 54817f6
- Run: 4 tickets · 7 sessions · 2 review cycles · 1 deviation · 0 findings overturned · net code +45 · tests +41
- Seats: 0 claude-sonnet-5-5 · 2 claude-opus-5-5 · 3 GPT-6.1 Sol · 4 claude-opus-5-5
- Skills: workflow@62d05781d2ed, conductor@753d27cd4780
- Why: j-skills ROADMAP v3 step 3, an outside conductor that drives runs unattended.
