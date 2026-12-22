---
name: conductor
description: >
  Drives one jflow run from build through done without a human typing each step: runs every step
  unattended in its seat's CLI, over ACP or headless, resumes the builder session, and stops for the human at jflow's wait points.
  Run only on an explicit conductor SLUG, conductor #N or conductor ISSUE-URL message; never on casual mentions of conducting work.
---

# Conductor

`conductor SLUG` runs `scripts/conductor.py`, which loops on `jflow.py next SLUG --json` and hands each
step to the seat `jflow.py seat` names: build, check, fix, live and done, back to back, until nothing is
next or the human decides. It needs Python 3.9, git, the `jflow` skill installed beside this one, and the
CLIs the config maps the seats to. For Claude Code and Codex seats it also needs their ACP adapters on
`PATH`, as *ACP* below says.

## Run it

From the target repo, run this unchanged and wait for it to exit:

```bash
python3 <this skill's folder>/scripts/conductor.py SLUG < /dev/null
```

Keep `< /dev/null`: an agent shell can allocate a PTY, which makes the script block on `input()` at
a wait point instead of exiting.

A run outlasts an agent's foreground command limit, 10 minutes in Claude Code, so an agent session
starts it in the background with the longest timeout its harness allows and waits to be woken by
its exit, without polling. If that timeout stops it first, start it again: the run's state is in
git, so it carries on from the step it was on.

Done when the script exits. Report its last line to the human as it stands:

| Exit | Meaning | What to tell the human |
|---|---|---|
| 0 | `next` reports nothing next, usually after done, or `--finding` queued its finding for a running conductor | the run is finished, or the finding is queued |
| 2 | a human stop: a wait point, a BLOCKED row, the check cap, or no ready spec | the decision it names |
| 1 | an error: a step failed, made no progress, or no seat would start | the error |
| 130, 143 | `SIGINT` or `SIGTERM` stopped the run | which step was interrupted |

From a terminal, alias the script as `conductor`. Only one conductor runs on a run at a time, as
*Is it running?* below says.

Five optional flags control usage metadata, steering identity, Kanban gate labels, and caller policy:

- `--lane LANE` names the lane the run belongs to, such as `jflow`. It must be one non-empty line
  that does not look like a secret. Without it, the records have no `lane`.
- `--selection-policy POLICY` says how the seats were chosen: `incumbent`, `challenger`, `fallback`
  or `manual`. A step that fell back from its primary seat records `fallback` whatever the flag
  says. Without the flag, only such a step has a `selection_policy`.
- `--actor ACTOR` names the caller for starter persistence and `--answer` steering checks, as
  *Steering guard* below says. It must be one non-empty line that does not look like a secret.
- `--gate-label LABEL` names the GitHub issue label synced on exit 2 human stops, overriding
  `labels.gate_label`. It must be one non-empty line that does not look like a secret.
- `--policy FILE` loads a versioned JSON policy file outside the repository and `.git`, as
  *Caller policy* below says.

A bad value for any of these flags exits 1 before any step runs. The error never repeats a
secret-like value.

## Caller policy

A trusted caller can cap what one run may reach with `--policy FILE`. Without a saved or supplied
policy, standalone defaults apply unchanged.

```json
{
  "schema_version": 1,
  "permissions": {
    "hosted_agents": true,
    "jev": true,
    "github": true,
    "git_push": true
  },
  "sandbox": {
    "required": false,
    "allowed_hosts": null,
    "allow_write": null,
    "deny_read": [],
    "allow_unix_sockets": null,
    "allow_local_unix_sockets": true
  }
}
```

- **Trust and persistence.** `--policy FILE` must lie outside the repository, its `.git` folder, and
  the common git folder, after resolving symlinks. Conductor rejects `--policy` under any sandbox
  context marker and rejects a `--config` file inside the repository or `.git` while a policy is
  active. On a run, conductor persists the validated policy in its host-only state folder as
  `policy.json`. On resume, an omitted `--policy` keeps the saved ceiling, an equal or tighter
  `--policy` updates it, and any looser `--policy` exits 1 with zero calls. Repo or `.git` files
  never override a saved policy.
- **Permissions and unknown keys.** Conductor rejects unknown keys or unknown permissions before any
  data leaves. Built-in CLIs count as hosted by default. When `permissions.jev` is false, conductor
  skips Jev with zero requests and exits 2 for the human. When `permissions.github` or
  `permissions.git_push` is false, conductor stops with exit 1 before any GitHub or push call.
- **Bound local routes.** When `permissions.hosted_agents` is false, every primary, fallback,
  resumed, and probe call requires a matching entry in the host config's `routes` map with
  `local_only: true` and a loopback `endpoint` URL, bound in the form the real CLI honors. `claude`
  requires `ANTHROPIC_BASE_URL` matching `endpoint` via `endpoint_env` or `env`. `copilot` requires
  `COPILOT_PROVIDER_BASE_URL` matching `endpoint` via `endpoint_env` or `env`, with
  `COPILOT_PROVIDERS_CONFIG` unset. `codex` ignores `OPENAI_API_BASE` and `OPENAI_BASE_URL`, so
  conductor binds `codex` routes itself through `-c model_provider="conductor_local"`,
  `model_providers.conductor_local`, `openai_base_url`, and `CODEX_CONFIG`, and rejects `endpoint_env`
  on `codex` routes. `antigravity` has no local-only provider override and is always denied when
  `hosted_agents` is false. Optional `cli` and `models` fields bind the route further. Before every
  call, conductor re-reads the host config routes, checks loopback resolution, sends a no-redirect
  loopback verification probe, verifies the CLI destination binding matches `endpoint`, and checks
  that child proxy and provider base-URL variables stay on loopback. An unbound local route, a
  hosted fallback, or a local endpoint that redirects to a non-local target exits 1 with zero probe
  or step calls.
- **Sandbox intersection.** Policy sandbox ceilings intersect with host sandbox settings across all
  calls. `required: true` or any policy sandbox ceiling enables the sandbox even when host config
  disables it, intersects `allowed_hosts`, `allow_write`, and `allow_unix_sockets`, unions
  `deny_read`, and intersects `allow_local_unix_sockets`. `claude`, `codex`, and `copilot` enforce
  these limits. `antigravity` cannot enforce policy sandbox limits, so conductor exits 1 with zero
  launches.
- **Safe denial logs.** Every denial writes a `policy-denied` record to `conductor.jsonl` or
  `run.jsonl` with only a safe `capability` and conductor-authored `reason`, and prints only that
  safe summary to stderr. No denial logs payloads, file paths, URLs, secrets, or accounts.

## Preflight check

Run `--check` before the first unattended run on a repo or host to catch setup mistakes without
sending a prompt:

```bash
python3 <this skill's folder>/scripts/conductor.py --check [slug|#N|issue URL] [--repo DIR] [--config FILE] [--jflow FILE] [--policy FILE]
```

`--check` is read-only. It never sends `session/prompt`, runs the attribution probe, writes to
GitHub, edits repo or git files, takes `conductor.lock`, writes `policy.json`, or writes `conductor.jsonl` or `run.jsonl`. With `--policy FILE` or a saved policy for the target slug, `--check` validates the policy read-only, skips denied seat probes and denied `gh auth status` checks, and exits 1 when a primary seat or policy check is denied.
It places temporary Codex
wrappers, Codex `TMPDIR` folders, isolated `COPILOT_HOME` folders, and stderr logs in one temp
folder and deletes that folder before exit. It never touches `~/.copilot`,
`~/.cache/conductor/copilot/`, or `COPILOT_CACHE_HOME`. One external side effect remains because
`agy acp` creates one empty conversation database under `~/.gemini/antigravity-cli/conversations/`
during `session/new`.

Each check line that quotes a CLI's or `gh`'s own words, such as an ACP error, is redacted first:
emails, key-like tokens, UUIDs and long hex ids and quoted git config pairs never reach the report.
After a session key or an environment name followed by `=` or `:`, the whole value goes: a quoted
value, else the rest of its line, so a path with spaces leaves nothing behind. A session key with no
separator loses the word after it. A session key may hold any run of spaces or tabs between
`session` and `id`, but never a line break, so a key at the end of a line leaves the next line alone.

A `#N` or issue URL target forces GitHub mode. Without a target, `--check` reads `$JFLOW_CONFIG`
anchored to the caller's working directory first, and then falls back to `git config jflow.mode`.
Pairing `--check` with run-only flags such as `--answer`, `--lane`, `--selection-policy`,
`--events`, `--actor`, or `--gate-label` exits 1 before probing.

The report prints:

- Effective conductor config: `transport`, resolved `sandbox` settings for the target repo, `jev`,
  `labels.gate_label`, and `steering.service_accounts`.
- Resolved `jflow` mode and seats for `build`, `check`, `done`, their fallbacks, and
  `other_vendor` when `different_vendors` is true, with each mapped CLI.
- Working tree cleanliness from `git status --porcelain --untracked-files=all`.
- Tool checks: `gitleaks` on `PATH`, `gh` auth status in GitHub mode, `codex` version `0.169` or
  newer when a probed seat uses `codex`, and `slirp4netns` on Linux when a probed seat uses
  `copilot` with `sandbox.enabled: true` and non-empty `allowed_hosts`.
- Deduplicated seat probes keyed by `(cli, model, effort)`. In `acp` mode, each probe runs an ACP
  handshake: `initialize`, `session/new`, Codex's `permission-profile:conductor` mode check, and
  model and `thought_level` selection. Each ACP probe uses the same sandbox settings, `CODEX_PATH`
  wrapper, isolated `COPILOT_HOME`, and `AGY_STRIP_ENV` stripping as a real step, then closes. In
  `headless` mode, each probe checks that the mapped CLI binary is on `PATH` and checks the `codex`
  version.

Exit codes:

- **Exit 0.** Every hard check passed. Warnings still exit 0. Warnings cover `sandbox.enabled:
  false`, a dirty working tree, `jev.enabled: true` with `TYPESAFE_API_KEY` unset, an ACP seat
  offering no `thought_level` option, and failures on a fallback or inactive `other_vendor` seat.
- **Exit 1.** At least one hard blocker failed. Hard blockers cover a non-git repo, missing
  `jflow.py`, invalid conductor or jflow config, `sandbox.allow_write` reaching `~/.ssh` or
  `~/.config/gh`, missing `gitleaks`, and missing or logged-out `gh` in GitHub mode. On the
  primary `build`, `check`, or `done` seats, hard blockers also cover an unmapped vendor, missing
  binary, outdated `codex`, missing `slirp4netns`, or a failed ACP handshake, mode, or model check.

## Is it running?

Each conductor holds three non-blocking locks for as long as it runs, in both modes:

- `<git-dir>/jflow/<id>/conductor.lock` (the run lock in this checkout). `<id>` is the issue number
  for `#N` and issue URLs without leading zeros, so `#03` and `#3` share one lock; for a plain slug,
  `<id>` is the slug.
- `<common-git-dir>/jflow-locks/<canonical-id>/conductor.lock` (shared across all linked worktrees
  of the repository, preventing two worktrees from running the same issue concurrently under `#N`,
  `#0N`, or an issue URL).
- `<git-dir>/jflow/checkout.lock` (per checkout/worktree, preventing two different issues from
  running concurrently in the same checkout while allowing independent linked worktrees to run
  independent issues in parallel).

In a linked worktree, `<git-dir>` is that worktree's own folder under the main `.git`, so git never
sees any lock file and `.jflow/<slug>/` stays clean.

- **The lock.** Before it does anything else to the run, conductor takes a non-blocking `flock` on
  the folder `<git-dir>/jflow/<id>/`, which only conductors take. Then it writes one JSON object
  to `conductor.lock` and only after that takes an exclusive `flock` on the file. A held lock
  therefore always carries its holder's JSON, never an older run's. In the JSON, `v` is `1`, `pid`
  is its process id, `started_at` is a UTC ISO 8601 time, `slug` is the target as given, and
  `repo` is the repo path. No step, `git` or ACP server inherits either lock. Conductor releases
  them after the `stop` line and, in file mode, the log commit and push. It never replaces or
  deletes the file, so a reader that opened it earlier still tests the current lock.
- **Liveness.** Open the file and try a shared, non-blocking `flock`, with `LOCK_SH | LOCK_NB`. If
  that raises `BlockingIOError`, a conductor is running, and the JSON names it. If it succeeds, or
  the file is missing, none is running. The kernel drops the lock when the process dies, so this
  holds after a clean exit, `SIGTERM`, `SIGKILL` or a reboot, even though old JSON stays in the file.

  ```python
  import fcntl, json
  with open(path) as f:
      try:
          fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
          alive = False
      except BlockingIOError:
          alive, holder = True, json.loads(f.read())
  ```

- **A second start.** While a conductor runs or is starting, any other conductor on the same run
  exits 1 at once, without waiting. That covers `--answer` reruns and both `#N` and the issue URL.
  Its stderr names the running conductor's `pid` and `started_at`, or says it is still starting. It writes no log line, touches no `outbox.jsonl` or temp
  folder, and runs no `jflow.py`, `git commit` or `git push`. A second start with `--finding` queues
  the finding first, then exits 0 with the same names on stdout, except while an unfinished
  acknowledged finding waits for resubmission: a non-matching `--finding` or a lock-contended
  resubmission exits 1 without writing finding text.
- **Stopping it from outside.** Check that the lock is held, read `pid` from the file, and send
  `SIGTERM` to that pid alone, never to its process group. Conductor stops as *Stopping* under
  *ACP* says, exits 143 and releases the lock.

## GitHub issue and pull request mode

In jflow's issue and pull request mode the run lives in GitHub comments, and the branch holds no
`.jflow/` files. Conductor runs in this mode when its target is `#N` or an issue URL such as
`https://github.com/OWNER/REPO/issues/N`. A plain slug runs in it when `git config jflow.mode` is
`github`, or when the `$JFLOW_CONFIG` file sets `"mode": "github"`. This mode differs in five ways:

- **Log.** Conductor writes its log to `<git-dir>/jflow/<id>/conductor.jsonl`, beside jflow's
  `drive.py`. `<id>` is the issue number for `#N` and issue URLs, and the slug for a plain slug.
  In a linked worktree, `<git-dir>` is that worktree's own folder under the main `.git`. Git never
  tracks the log, so conductor makes no `conductor SLUG: log` commit.
- **Wait points.** A `yes` posts `Yes: POINT · "yes" · <date>` to the pull request with
  `jflow.py note --confirmed`, and the prompt says so. On a public repo that yes is the human's
  approval for the post. Any other answer posts nothing.
- **Takeover.** A fresh session that takes over from the builder posts its note with
  `jflow.py note`. It does not edit `spec.md` or `notes.md`.
- **Stage and sync.** No step holds the GitHub login. Before each step, the answer step included,
  conductor runs `jflow.py stage <slug>` with its own access, which saves the issue, the pull request
  and the jflow comments to `<git-dir>/jflow/<id>/snapshot.json`. Every step then runs with
  `JFLOW_GH_LOCAL=1`, even with `sandbox.enabled` false, and its prompt says to use `jflow.py` and
  never `gh` or `git push`. `jflow.py` queues the step's comments, pull request actions and pushes
  in `outbox.jsonl` beside the snapshot. After a step exits 0, conductor runs `jflow.py sync <slug>`
  once, without `--confirmed`. Sync posts the comments, opens, edits or readies the pull request,
  and pushes `jflow/<issue>` after a `gitleaks` scan. On a repo that sets `confirm_public_writes`,
  sync stops on a public repo, and so does conductor.
- **Pull request and fork guard.** Before running any step against an existing linked pull request,
  before posting a `Yes:` note, and before syncing queued writes, conductor inspects the pull
  request live via `gh`. It refuses closed or merged pull requests, fork pull requests where
  `head.repo` is missing or differs from the base repository, and draft pull requests whose head
  branch is not `jflow/<issue>`, exiting 1 without running the step or syncing `outbox.jsonl`. It
  allows the run's own open same-repo draft `jflow/<issue>` pull request during `build`, `check`,
  `fix`, and `done`.
- **Head-SHA freshness.** Before `check` runs on a linked pull request, conductor checks via `gh`
  and `git` that the remote head SHA equals or is an ancestor of local `HEAD`, refusing diverged or
  externally advanced remote heads with exit 1. Right before `jflow.py sync` after `check`, and
  before syncing `pr ready` at `done` or queued receipts/`pr ready` on a retry (using the saved
  `sync-context.json` snapshot), it re-checks live remote head SHA and local `HEAD`. If the remote
  head moved externally or local `HEAD` changed during `check` or before a retry, it refuses to
  sync, logs a `"event": "stale-head"` line in `conductor.jsonl`, leaves `outbox.jsonl` unsent, and
  exits 1. Normal `build`, `check`, `fix`, `check`, `done` cycles where `fix` adds unpushed local
  commits on top of the remote pull request head stay allowed.
- **Kanban gate-label sync.** Off by default: the skill's `config.json` ships
  `"labels": {"gate_label": null}`. Set `labels.gate_label` in `--config` or `$CONDUCTOR_CONFIG`,
  or pass `--gate-label LABEL`, to opt in. In GitHub mode when set, conductor adds the label to the
  issue on exit 2 human stops, removes it on exit 0 (including when `--answer` clears a stop and
  the run finishes), and leaves labels untouched on exit 1 errors, when unset, and in file mode.
  Unknown keys, non-string or multiline values, or secret-like values in `labels` exit 1 before any
  step or probe.
- **Queue validation and trusted decisions.** Before syncing any item in `outbox.jsonl`, conductor
  validates the entire queue for the current step, repository, issue and PR. Ordinary worker notes
  stay allowed, while control directives (`Yes:`, `Checks allowed:`, unauthorized `Live done:`,
  `jflow:accepted`, `jflow:spec`, wrong targets, or forbidden endpoints/steps) reject the entire
  queue with zero external writes. Human approvals (and Jev approvals for non-gate points when
  enabled) are recorded in a host-side ledger outside the repo and `.git`
  (`$XDG_STATE_HOME/conductor/` or `~/.local/state/conductor/`), bound to repository, issue, spec
  digest, pending question digest and action. Conductor passes that ledger to `jflow.py next` via
  `JFLOW_TRUSTED_DECISIONS` and rechecks pending stop bindings on `--answer`, refusing stale answers
  when the spec or question changed. Live proof rows require a non-none `Gate:` and a bound human
  approval; `Ask first` stops before syncing premature code committed without an approved approach.
- **Trusted sync provenance and explicit SHA push.** Before the first sync (even before a PR exists),
  conductor persists trusted provenance (`sync-provenance.json`) outside `.git`, recording repo,
  checkout, branch, target ref `refs/heads/jflow/<issue>`, `draft_sha` vs `build_tip_sha`, intended
  commit SHA, and expected remote SHA. On initial sync and every retry, conductor verifies all of
  these and invokes `jflow.py sync` with explicit `--expected-*` guards so git pushes only the
  validated commit SHA. On mismatch or missing provenance, conductor stops with zero writes, leaves
  the queue and user work untouched, and prints a recovery instruction.
- **Candidate-tree proof freshness and final PR verification.** Before syncing `pr ready` or
  `record done` (including retries) and before reporting exit 0, conductor validates the candidate
  commit and working tree against the latest applicable clean receipt using the repo's `done_policy`
  (`bookkeeping_paths`, default `WORKLOG.md`; `protected_paths`, default `PRODUCT.md`, `DESIGN.md`,
  `docs/`). Unverified code, tests, config, uncommitted changes, or unapproved protected paths leave
  the draft in draft with no authoritative `done` record and return to `check`. Before exit 0,
  conductor verifies live via `gh` and `git` that the PR is open, unmerged, on `jflow/<issue>`,
  non-draft, and at the checked `HEAD`. Conductor never auto-merges.
- **Failures.** A failed `stage` stops with exit 1 before the step starts. A failed `sync` stops
  with exit 1, prints the error and how many writes remain queued, and keeps `outbox.jsonl` and
  `sync-provenance.json`. Fix the cause (or restore the expected branch/commit) and rerun: conductor
  verifies provenance and syncs the remaining writes before `jflow.py next`, so the step does not
  run again. A step that exits non-zero, or was interrupted before it ended, is never synced.
- **Upgrading with existing runs.** After upgrading, pre-existing queued writes without trusted
  `sync-provenance.json` stop safely with zero writes until inspected or removed; pre-existing
  untrusted `Yes:` comments on GitHub no longer authorize `live` or `Ask first` without a fresh
  bound `--answer`; existing runs with `WAITING` rows and `Gate: none` stop safely for the human
  instead of executing `live`. Code commits made before conductor kept `contributions.jsonl` have no
  record of their author, so such a run stops with unknown authorship at its next check or
  completion, as *Who wrote the code* says.

## Answer a wait point

A wait point is a stop that `jflow.py next --json` names in its `wait_point` field: `approach`, `gate`,
`done` or `edits`. `edits` comes after an unattended done: conductor tells the done session that no
human is present, so it writes its doc edits under `## Proposed edits` in `notes.md` and stops. In a
terminal the script asks for the answer itself. Otherwise, once the human has said yes to that stop,
rerun it with:

```bash
python3 <this skill's folder>/scripts/conductor.py SLUG --answer yes < /dev/null
```

Only `yes` or `y`, trimmed and in any case, approves. The script then commits
`Yes: POINT · "yes" · <date>` to `notes.md` alone and carries on. Any other answer, from the terminal
or `--answer`, stops with exit 2, records nothing and starts no step, so a "no" or a conditional
"yes, but" stays with the human. A spec that is not ready stops with `jflow spec SLUG`, which the
human runs in their own session.

## Answer any other human stop

`--answer` also answers a human stop that has no `wait_point`, such as `[edge]`-only defects, a
defect carried across two checks, rows no fix can prove, or the check cap. Such a stop exits 2 with
jflow's question, which ends "Reply A or B.", and never prompts in a terminal. Once the human has
replied, rerun with the reply:

```bash
python3 <this skill's folder>/scripts/conductor.py SLUG --answer "A" < /dev/null
```

Conductor sends the question and the reply to the builder session, as the human would type it
there. The builder writes the line the reply stands for, such as a `## Accepted` line or
`Checks allowed: N`, and commits it. A builder session that cannot be resumed is taken over as in
*Session* below. Conductor logs an `"event": "answer"` line with the reply in `words`, then carries
on. The reply counts once: if the stop is still there after the builder ends, conductor stops with
exit 2 again. A blank `--answer`, or an `--answer` when `jflow.py next` is not stopped for the human,
exits 1 and starts no session. Jev is never asked at these stops.

## Send a finding to the builder

A coordinator who finds a defect, during a run or after done has handed the pull request over for
review, sends it to the builder instead of editing the code:

```bash
python3 <this skill's folder>/scripts/conductor.py SLUG --finding FILE < /dev/null
```

`FILE` is a UTF-8 text file of 1 to 50,000 characters holding the finding and its reproduction.
Conductor refuses it with exit 1 when it is empty, too long or holds a key-like value, and with
`--answer` or `--check`.

- **Queue.** Conductor saves the finding in its trusted state folder, `$XDG_STATE_HOME/conductor/` or
  `~/.local/state/conductor/`, outside the repo and `.git`. Its id is `F-` and the first 12 hex
  digits of the text's SHA-256, stored alongside the full 64-hex SHA-256 digest, so the same text is
  never queued twice. The submission changes no code, spec, note or approval.
- **Delivery.** When a conductor already runs on the run, a new finding queues and exits 0, and that
  conductor sends it after its current step. Otherwise this invocation takes the run and sends it.
  Once a build has run, conductor sends each queued finding, oldest first, to the builder session as
  a `fix` step before it acts on `jflow.py next`.
- **Acknowledgement.** The prompt asks the builder, before any work, to write the finding's id to
  the file `$CONDUCTOR_FINDING_ACK` names, `<git-dir>/jflow/<id>/finding-ack`, and to name the id in
  each commit that fixes it. Conductor counts a finding received only from its matching id in that
  file, never from a prompt it wrote to a pipe. It reads the file after the step, whatever its exit,
  and again at the start of the next run, so an acknowledgement a crash left there still counts. As
  soon as a finding is acknowledged, conductor drops its raw text from `findings.jsonl` and keeps
  only its id and full SHA-256 digest, so no quoted account or error detail survives a failed or
  interrupted fix step on disk.
- **Retry and resume.** A finding the builder never acknowledged stays queued with its text, and the
  next run sends it again with the same id; a step that ends without the acknowledgement stops with
  exit 1. When an acknowledged finding's fix fails, and on any later run without the matching
  `--finding FILE`, conductor stops with exit 1 and prompts the coordinator to resubmit the original
  finding report with `--finding FILE`. When the coordinator resubmits a report whose exact UTF-8
  SHA-256 digest matches the unfinished finding, conductor keeps the text in memory only (never
  writing it to `findings.jsonl`), sends a resume prompt with the same id telling the builder to look
  for work already done with `git log --grep=<id>` and do only what is left, and marks the finding
  `done` once the step ends cleanly. If the resumed fix fails or is interrupted again, no raw finding
  text is left on disk. While an unfinished acknowledged finding waits for resubmission, a
  non-matching `--finding FILE` is refused with exit 1 before anything is written to `findings.jsonl`,
  and a matching resubmission while another conductor holds the run lock exits 1 without writing text
  instead of claiming the running conductor will deliver it.
- **Records.** `findings.jsonl` holds `submitted`, `acknowledged`, `done` and `returned` events, each
  update an atomic rewrite under a lock file beside it. Once a finding is acknowledged, done or
  returned, its records keep only the id and full SHA-256 digest and drop the text, which may quote
  accounts, errors or file names.
- **No authority.** A finding approves no wait point, raises no check limit, accepts nothing and
  changes no spec, and its prompt tells the builder so. When the builder still writes a `Yes:`,
  `Checks allowed:` or `Live done:` line or changes `spec.md` after a finding, conductor stops with
  exit 1 and records no decision. In GitHub mode the queue validation refuses those lines before
  they are sent. The gate, the check cap and every other stop stay in force.
- **After done.** In GitHub mode the fix changes the code under the ready pull request, so jflow asks
  for a fresh check and done runs again. A `.jflow/` run whose spec says `Status: done` cannot be
  checked again, so conductor returns the finding undelivered with exit 1 and asks for a new run.

## Who wrote the code

Each step's git runs with a `post-commit` hook, set as `core.hooksPath` through both
`GIT_CONFIG_PARAMETERS` and `GIT_CONFIG_COUNT`, because Claude Code's sandbox shell replaces the first
and keeps the second. The hook writes each commit the step's own git creates to a record file that only
the step's environment names, `CONDUCTOR_STEP_COMMITS` in `<git-dir>/jflow/<id>/`. Wrappers in that hooks
folder run the repo's own hooks as before. Commit, amend, cherry-pick and rebase picks run the hook; a
reset, checkout or fast-forward creates no commit and runs none. After the step, conductor credits the
step with the new commits on the branch that are in its record. It writes them to `contributions.jsonl`
in its trusted state folder as `step`, `model`, `effort`, `commits` and `at`, and nothing else: no
vendor, CLI, transport or session. Conductor trusts no other record of authorship: git author names
and commit trailers never establish a vendor.

- **Vendors at runtime.** Conductor works out each contributing model's vendor when it needs it, from
  every seat, fallback and `other_vendor` in jflow's config. A model that maps to no vendor, or to
  several, stops the run with exit 1 before a check or completion, and the stop says to give it
  exactly one vendor there.

- **Outside commits during a step.** A new commit missing from the step's record came from another
  process: someone working in the checkout, or a commit made in another worktree or clone that the
  step reset, checked out or fast-forwarded onto. Conductor stops with exit 1 right after that step,
  before it syncs or pushes anything, as for unknown authorship below. A step's own non-fast-forward
  `git merge` runs `post-merge`, not `post-commit`, so its merge commit stops the run the same way. A
  CLI that drops both git variables, or `CONDUCTOR_STEP_COMMITS`, from its commands' environment, or
  a sandbox that cannot write `<git-dir>/jflow/<id>/`, makes every commit it writes look outside.

- **Attribution probe.** Before it sends `jflow build` to a seat, conductor starts that seat's CLI as
  for the step, with the same sandbox and hook, and asks it to run one shell command: an empty commit
  in a throwaway repo under `<git-dir>/jflow/<id>/`. The seat passes when the hook records that
  commit. The throwaway repo, its hooks and its record are deleted at once, so the branch, its reflog,
  the checkout, `git worktree list`, `contributions.jsonl` and GitHub never see the probe. Each probe
  logs an `"event": "attribution"` line with `result` `pass` or `fail`, the model, the effort and a
  safe `reason`; nothing the CLI printed is shown, logged or kept. A seat whose shell drops
  `core.hooksPath` or `CONDUCTOR_STEP_COMMITS` gets no build prompt: build moves to the seat's named
  fallback, which is probed in turn, and its usage records `selection_policy` `fallback`. With `different_vendors` true, a build seat whose vendor
  would leave no check seat on another vendor with a mapped CLI is passed over the same way, without
  a probe. When no seat is left, conductor stops with exit 1 before build, names each seat's reason
  and says what to change. A missing CLI or a refused model falls back as for any step. The probe
  costs one short model turn per build seat tried.

- **Measuring a client.** `conductor.py --attribution CLI:MODEL[:EFFORT] [--attribution ...]
  [--repo DIR]` runs the same probe on each named client, `claude`, `codex`, `copilot` or
  `antigravity`, with `medium` effort unless given, and prints `PASS` or `FAIL` and a safe reason for
  each. Run it in a disposable repo; it leaves no commit or file in the checkout and writes its log
  to `<git-dir>/jflow/attribution/conductor.jsonl`. Exit 0 means every client passed. It spends one
  real model turn per client.

- **Unknown authorship.** Before each check and before it reports a run complete, conductor lists
  the commits since the spec's `Base` that change code, which is any path outside the `.jflow/` run
  files. When a step it ran made none of them, as with a hand edit or another tool's correction, it
  stops with exit 1 and names the commits. To recover, move them to another branch, `git reset
  --keep` the branch to before them, and send what they change with `--finding`, so the builder
  makes the change.
- **Independent checker.** With jflow's `different_vendors` true, every vendor that wrote a code
  commit is a contributor, the latest builder and any checker that committed included. Conductor
  takes jflow's check seat chain, or the `other_vendor` chain when the check seat's vendor is a
  contributor, and skips every seat in it whose vendor is a contributor, fallbacks included. Each
  check logs an `"event": "independence"` line with the contributing models as `contributors` and
  the skipped seats' models as `skipped`. Jev, the extra reviewer at wait points, follows the same
  rule: conductor never asks it when its model is a contributing model, when its vendor is unknown or
  is a contributing vendor, or when the run's authorship is unknown or unmapped. When no seat is
  left, or the last eligible one will not start, conductor stops with exit 1 and says to add a seat
  on another vendor. With `different_vendors` false, the check seat is jflow's, as before.

## Steering guard

Conductor persists the run's starter identity in `<git-dir>/jflow/<id>/starter.json` on first start
from `--actor`, or else the authenticated `gh` user in GitHub mode or the local OS user in file
mode. On `--answer`, it resolves the caller actor the same way and exits 1 before recording or
sending the answer if any of these hold:

- The caller actor is empty or cannot be identified.
- The actor matches a bot pattern such as `*[bot]`, `app/*`, `bot/*`, or `bot`.
- The process runs under sandbox or system markers such as `JFLOW_GH_LOCAL=1`, `CONDUCTOR_SANDBOX`,
  `CODEX_SANDBOX`, `CLAUDE_SANDBOX`, `COPILOT_SANDBOX`, or `INITIAL_AGENT_MODE=permission-profile:conductor`.
- The actor matches neither the recorded starter nor an allowlisted non-sandbox account in
  `steering.service_accounts`.

The skill's `config.json` ships `"steering": {"service_accounts": []}`. Add clean non-bot service
accounts under `steering.service_accounts` in `--config` or `$CONDUCTOR_CONFIG` when an outer
automation legitimately forwards human replies. Unknown keys, non-list or non-string entries,
multiline entries, or secret-like values in `steering` exit 1 before any step or probe.

## Let Jev approve a wait point

Jev is TypeSafe's decision model, the one `hq` uses. When it is on, conductor asks Jev before it
stops at the `approach`, `edits` or `done` wait point. The `gate` wait point always stays with the
human, and Jev is never asked at other stops, such as a BLOCKED row or the check cap.

Jev is off by default. The skill's `config.json` ships this block:

```json
"jev": {"enabled": false, "model": "jev-1.13.0", "act_above": 0.7, "vendor": null}
```

To turn it on, put `{"schema_version": 1, "jev": {"enabled": true}}` in the `--config` or
`$CONDUCTOR_CONFIG` file and set `TYPESAFE_API_KEY`. `model` names the Jev model, and `act_above`,
from 0 to 1, is the lowest confidence Jev may approve at. `vendor` names the vendor of Jev's model, such
as `typesafe` for the default model. With jflow's `different_vendors` true, conductor asks Jev only when
it knows that vendor, from `vendor` or from a jflow seat for the model, and no model that wrote the
run's code shares it, so set `vendor` to let Jev approve. A `jev` block with a wrong type or an
unknown key stops conductor with exit 1 before any step runs.

Conductor sends Jev one request with the wait point, the stop's text and the run's context, capped
at 20,000 characters. The context is `spec.md` and `notes.md`, or in GitHub mode what `jflow.py show`
prints. The request asks the same question twice, with the two choices in opposite order, because
Jev's answer can depend on the order. Conductor approves only when both answers choose approve and
the lower confidence is at or above `act_above`. It then records `Yes: POINT · "jev (0.90)" · <date>`
the same way as a human yes, and carries on.

In every other case conductor sends nothing to Jev or records nothing, and the human decides as
before. These cases are Jev turned off, no `TYPESAFE_API_KEY`, an `--answer` on the command line,
which keeps Jev out of every stop in that run, the `gate` wait point, answers that disagree, a
confidence below `act_above`, Jev choosing the human, a failed request, a reply whose
confidence is not a number from 0 to 1, and, under `different_vendors`, a Jev `model` that wrote code
in the run, shares a vendor with one that did, or has no known vendor, as *Who wrote the code* says;
those log `error` as `contributor`, `vendor unknown`, `vendor conflict` or `authorship unresolved`. Each Jev call adds a `"step": "conductor"`, `"event": "jev"` line to
the log with `point`, `decision`, `agreed`, `confidence` and `who`, which is `jev` or `human`.

## ACP

Conductor runs `claude`, `codex`, `copilot` and `antigravity` steps over ACP, the Agent Client Protocol: JSON-RPC
on the server's stdin and stdout. Claude Code and Codex have no ACP server of their own, so install
their npm adapters, `@agentclientprotocol/claude-agent-acp` and `@agentclientprotocol/codex-acp`, so
that `claude-agent-acp` and `codex-acp` are on `PATH`. Conductor never downloads them. A Codex step
also needs `codex` 0.169 or newer on `PATH`, because conductor points codex-acp's `CODEX_PATH` at a
script that runs it. Copilot runs `copilot --acp`. Antigravity runs `agy acp --stdio`.

Each step sends `initialize`, then `session/new`, or `session/load` with the session id this conductor
process holds when it resumes the builder, then sets the seat's model and effort, then sends one
`session/prompt`. Session ids stay in memory and reach no record. A missing adapter, or a model or effort
the server refuses, moves the seat to its fallback, never to `-p` or `exec`. A failed
`session/load` hands over to a fresh session on the builder's model, as *Session* below says. Claude
and Codex take the model and effort at launch. `copilot` and `agy` take them through
`session/set_config_option` (Copilot maps dashed Claude names such as `claude-opus-5-5` to dotted
`claude-opus-5.5`), and a model with no effort option runs at its default and logs `no-effort`.

Conductor answers each `session/request_permission` itself, without reading stdin: it picks the
`allow_once` option, else `allow_always`, else the first option, and logs a `permission` line. The
sandbox below limits what the allowed tool can reach.

**Tool calls.** While a step runs, conductor prints `  tool TITLE started` and `  tool TITLE
completed` or `failed` as the server reports each tool call. `--events json` prints one JSON object
per line on stdout instead, and moves every other line to stderr. Each object has `"v": 1`, `event`,
`ts` (ISO 8601 UTC), `step` and `n`, plus the fields below. `call` numbers the step's tool calls from
1 in the order they start, in place of the CLI's own tool id. No event names the CLI, the transport or
a session.

| `event` | Fields |
|---|---|
| `step_start` | `model`, `effort` |
| `step_end` | `code` (null when the CLI is missing) |
| `tool_start` | `call`, `title`, `kind` |
| `tool_update` | `call`, `status` |
| `tool_end` | `call`, `status`: `completed` or `failed` |
| `permission` | `call`, `option_id`, `decision`: `allow` or `reject` |
| `cancel` | `signal` |

Headless steps print only `step_start` and `step_end`.

**Stopping.** `SIGINT` or `SIGTERM` during an ACP step sends `session/cancel` for its session, waits
up to 5 seconds for the turn to end, then kills the server's process group. Conductor logs an
`interrupted` line with no `end` line, never runs `jflow.py sync` for that step, and exits 130 for
`SIGINT` or 143 for `SIGTERM`. In GitHub mode a rerun then stops on the step's `outbox.jsonl`, as
*Failures* above says.

**Headless.** To run steps headless as before, with `claude -p`, `codex exec`, `copilot -p` and
`agy -p`, set `{"schema_version": 1, "transport": "headless"}` in the `--config` or
`$CONDUCTOR_CONFIG` file. `transport` is `acp` by default. Any other value stops conductor with exit
1 before any step runs. Headless steps print no tool calls.

## How each step runs

- **Seat.** The step's model, effort and fallback come from `jflow.py seat`. A seat whose CLI is
  missing or rejects the model moves to its named fallback; a null fallback stops and names the seat.
- **CLI.** `config.json` maps each vendor to `claude`, `codex`, `copilot` or `antigravity`. Point
  `--config` or `$CONDUCTOR_CONFIG` at a file such as `{"schema_version": 1, "clis": {"anthropic":
  "copilot", "openai": "copilot"}}` to change it per machine. `antigravity` runs the `agy` binary,
  so `{"schema_version": 1, "clis": {"google": "antigravity"}}` sends every seat whose vendor is
  `google` to `agy`. When launching `agy` over ACP or headless, conductor strips `SSH_CONNECTION`,
  `GEMINI_HOME`, `ANTIGRAVITY_APP_DATA_DIR`, `AGY_ACP_FORCE_FILE_STORAGE`, and
  `SECURE_KEY_CONTAINER_BACKEND` from the child environment. Those inherited variables can divert
  `agy` away from the user's keyring login. Conductor leaves them untouched for all other CLIs and
  subprocesses.
- **Session.** Steps whose `session` is `builder` resume the newest builder session this conductor
  process started, on the step's seat; a builder that fell back from build's seat, or whose vendor
  differs from the step's seat, keeps its own model. Conductor keeps session ids in memory only, so
  after a restart the builder continues in a fresh session on the model its log names, told to take
  the branch and the saved work. Over ACP, a failed `session/load` happens before any
  prompt is sent, so a fresh session on that model takes over whenever the working tree is unchanged
  (even if pre-existing untracked or modified files are present), and is told to say so in `notes.md`.
  Headless resumes still require an unknown-session line with the tree clean before and unchanged
  after. Any other failure in a resumed step stops the run. A headless `agy` warns that it cannot
  find a conversation and then runs the prompt in a new one, so conductor kills it on that warning
  before the turn starts, and the takeover follows.
- **HQ documents.** `hq` writes the run's HQ to `<git-dir>/jflow/<id>/hq-context.json` before
  conductor starts. In a linked worktree that is the worktree's own git dir, so each worktree
  reads its own run's file. Conductor tells the build, check and fix steps to read each path in
  its `docs` map, listed one per line as a JSON string. No other field of the file reaches a
  prompt, and the spec, live, accept, done and answer steps get no HQ paths. A missing or blank
  file, or an empty `docs` map, leaves every prompt as it was. A file that is not JSON, or whose
  `docs` is not a map of names to paths, stops conductor with exit 1 before any step runs.
- **Log.** Each start, end, fallback, failed resume, permission, interruption, Jev call, answer and stop is a `"step": "conductor"`
  line in `run.jsonl`; `jflow.py summary` ignores them. A step's lines name its step, number, role,
  model and effort, never its CLI, transport, vendor or session. Each step's raw output goes to a
  `conductor-<id>-*` folder in the system temp folder while the step runs. Conductor reads it for
  token counts and resume errors, and never quotes it: a failed step's error gives the model, the exit
  code and a reason conductor wrote itself.
- **Usage.** After each step that exits 0, conductor runs `jflow.py usage <slug> --step STEP` with
  the step's model and effort, `--active-seconds`, and the token counts the CLI reported (never the
  harness or CLI name). It adds `--n` when the step has a number, `--lane` when given, and
  `--selection-policy` when the step fell back or the flag was given. `active_seconds` is the
  wall-clock time of the CLI run alone, rounded to 2 decimals. It leaves out `stage`, `sync`, `next`,
  Jev and any wait for the human. Tokens come from the
  `session/prompt` reply's `usage` over ACP. Headless, they come from Claude Code's final `result`
  object, the sum of Codex's `turn.completed` lines, and the `usage` object in `agy`'s JSON. Headless
  Copilot gets `--usage-output-file` with a file in the step's log folder, outside the repo, and
  conductor sums its `modelMetrics`. Codex and Copilot count cached input inside their input, so
  conductor records input as the uncached rest. A counter that is not a non-negative integer is
  left out, an explicit `0` stays, and a CLI that reports none gets no `tokens` at all, never zeros.
  The step's `end` line in the log carries the same `active_seconds` and `tokens`, and
  `selection_policy` when it has one. In file mode the record goes into `run.jsonl` and
  the log commit. In GitHub mode it queues with `JFLOW_GH_LOCAL=1` before the step's `sync`, which
  posts it to the pull request. A failed or interrupted step records no usage. When `jflow.py usage`
  itself fails, conductor stops with exit 1 and its error. In GitHub mode that happens before the
  sync, so a rerun sends the step's queued writes first, as after a failed sync.
- **Log folder cleanup.** On every exit conductor deletes its log folder, the older
  `conductor-<id>-*` folders of the same run, and that run's short Codex `TMPDIR` folders in `/tmp`:
  a step's raw output can name its CLI, session and account. Every run also deletes any
  `conductor-*` folder older than 7 days in the system temp folder and `/tmp`, whichever run made it.
- **Permissions.** Over ACP, conductor allows each permission request itself, as *ACP* says.
  Headless, Claude runs with `--permission-mode auto`, Codex 0.169 or newer in a permission
  profile that extends `:workspace`, and Antigravity with `--mode auto`. On an account without auto
  mode, a headless `agy` warns and uses its default mode, in which a step still edits files and
  commits. An older headless Codex stops the run. Headless Copilot runs with `--allow-all-tools`. Each step also runs in
  its CLI's sandbox, as *Sandbox* below says. Children keep jflow's locked rules: a child that
  reaches a public or paid action ends its step without it, and conductor stops on no progress.

## Sandbox

Each step runs in the sandbox its CLI ships, so an unattended step can write only in the repo and
its git folders, cannot read `~/.ssh` or the GitHub login, and reaches only the hosts you list.
Conductor builds no sandbox of its own.

| CLI | How conductor sandboxes it |
|---|---|
| `claude` | `sandbox` and Read deny rules as `disallowedTools` in `session/new`'s `_meta.claudeCode.options`, or headless per-session `--settings`: OS sandbox on, fail if it cannot start, no unsandboxed escape, strict host allowlist, local binding, git folders writable, key folders denied to Bash and to the Read tool |
| `codex` | over ACP, in `CODEX_CONFIG` with `INITIAL_AGENT_MODE=permission-profile:conductor`, and as `-c` flags in the `CODEX_PATH` script; headless, as `-c` flags: `features.network_proxy` on and the `conductor` profile: a domain allowlist, local binding, writable git folders, denied key folders, and a short private `TMPDIR` under `/tmp` per step, with `/tmp` read-only by default or denied under `allow_local_unix_sockets` |
| `copilot` | `--sandbox` and a run-scoped `COPILOT_HOME` in `~/.cache/conductor/copilot/`, holding only the policy: no bypass, the same folder rules, loopback, and no outbound network unless hosts are listed |
| `agy` | `agy acp --sandbox`, with no `--settings`, which `agy acp` rejects; headless, `--sandbox` and `--settings` with `enableTerminalSandbox: true` and `allowNonWorkspaceAccess: false` |

codex-acp 2.12.1 lists only the permission profiles its Codex app-server starts with, and applies
`CODEX_CONFIG` to sessions alone. Without the `CODEX_PATH` script, it cannot find the `conductor`
mode and quietly runs in `agent` mode. So conductor checks the mode each Codex session reports. Any
mode other than `permission-profile:conductor` stops the run with exit 1 before the prompt is sent.

`agy` has no host allowlist, so an Antigravity step keeps its network. Over ACP it also loses the
`allowNonWorkspaceAccess: false` setting, so only `--sandbox` limits its terminal. Copilot on Linux needs
`slirp4netns` to reach a listed host; without it, a Copilot step with hosts listed stops with exit 1.
Copilot's run-scoped home leaves `~/.copilot/settings.json` unchanged and makes no new
`COPILOT_CACHE_HOME`.

The skill's `config.json` holds the defaults. A `sandbox` block in the `--config` or
`$CONDUCTOR_CONFIG` file changes them:

```json
{"schema_version": 1, "sandbox": {
  "enabled": true,
  "allowed_hosts": ["pypi.org", "files.pythonhosted.org"],
  "allow_write": ["~/.cache/pip"],
  "deny_read": ["~/.aws"],
  "allow_unix_sockets": [],
  "allow_local_unix_sockets": false,
  "repos": {"my-app": {"allowed_hosts": ["registry.npmjs.org"]}, "/home/me/legacy": {"enabled": false}}
}}
```

- `allowed_hosts` lists the hosts a step may reach. It is empty by default, which blocks every host
  but loopback. A local app answers only the command that started it, so conductor tells check to
  start and drive the app in one command.
- `allow_write`, `deny_read` and `allow_unix_sockets` take absolute paths or paths under `~/`.
- `allow_local_unix_sockets` is `false` by default and works globally or under `repos`. On Linux,
  Codex and Claude Code block `socket(AF_UNIX)` in seccomp before a path exists, so
  `allow_unix_sockets` path lists do not apply there. When `true` with the sandbox on, Codex enables
  `dangerously_allow_all_unix_sockets` and Claude Code enables `allowAllUnixSockets`, letting
  headless Chromium use sockets in `TMPDIR`. Conductor also denies `/run`, `/var/run` and `/tmp`
  outside the step's private `TMPDIR` so host sockets stay unreachable. Where `/var/run` symlinks to
  `/run`, Codex denies `/run` alone because bubblewrap refuses symlink mounts, and each sandbox
  isolates host abstract sockets.
- `repos` keys a repo by its folder name, its resolved path, or for a linked worktree its common repo root. A repo's lists add to the global
  ones, and its `enabled` and `allow_local_unix_sockets` values win.
- `enabled: false` drops the sandbox flags from Claude, Copilot and `agy`, and leaves Codex on its
  baseline profile with an open network.
- `~/.ssh` and `~/.config/gh` are always denied, in both modes. An `allow_write` path inside
  either one stops conductor with exit 1. Conductor adds no host of its own: `github.com` and
  `api.github.com` are reachable only when `allowed_hosts` lists them. So does an unknown key or a wrong type, before
  any step runs.

Conductor tells sandboxed Claude steps to stage files by name. On Linux the sandbox leaves mask
files in the repo while a command runs, so `git add -A` exits 128.

**Push.** Outside GitHub mode, conductor tells done not to push. Once done has run and the log
commit is in, conductor pushes the branch from outside the sandbox to `origin`,
or to the first remote when there is no `origin`. It always runs `gitleaks` on the commits
the remote lacks first, even when a `pre-push` hook exists. A repo with no remote is not pushed. A missing `gitleaks`, a finding, or a failed
push stops with exit 1.
