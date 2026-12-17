# Conductor

Conductor coordinates AI coding agents on one change. Once you agree on a plan, it starts the builder, hands the result to a fresh reviewer, and sends any defects back to the builder. It pauses when it needs your decision.

For example, suppose an export should contain only the rows visible in a filtered table. The builder adds a download button. The reviewer tries it and finds that the file still contains every row. Conductor returns that finding to the original builder and starts another review after the fix.

## Where it fits

- [J Skills](https://github.com/johnviklund/j-skills) provides **jflow**, the instructions and scripts that track the plan, tests, and next step.
- **Conductor** reads that next step and starts the right coding tool. You can run it in a single repository.
- [HQ](https://github.com/johnviklund/hq) lets you start and follow these runs across several repositories.

## Setup

You'll need Python 3.9 or later, Git, [Gitleaks](https://github.com/gitleaks/gitleaks), and the coding tools you plan to use. For GitHub issues and pull requests, sign in with `gh auth login`.

1. [Install J Skills](https://github.com/johnviklund/j-skills#setup), then install Conductor alongside jflow for the same coding assistants.

   ```sh
   npx skills add johnviklund/conductor -g -a claude-code codex github-copilot -s conductor -y
   ```

2. Set up the tools that will build and check your change. Conductor uses the Agent Client Protocol (ACP) by default. Claude Code and Codex need adapters. For the default pairing, install both and make sure `codex` is version 0.169 or newer.

   ```sh
   npm install -g @agentclientprotocol/claude-agent-acp @agentclientprotocol/codex-acp
   ```

3. From the project you want to change, [check the setup](.github/skills/conductor/SKILL.md#preflight-check). Adjust the path if you installed the skill elsewhere.

   ```sh
   python3 ~/.agents/skills/conductor/scripts/conductor.py --check
   ```

## Run one change

Send these messages to your coding assistant **one at a time**. Start with the plan.

```text
jflow spec export-csv
Let users download only the visible rows of a filtered table as a CSV file.
```

Once you've agreed on the behavior and tests, send this message.

```text
conductor export-csv
```

For a GitHub issue with a ready jflow spec, use `conductor #42` with your issue number instead. Review the test results and any open questions before merging.

| Script exit | What to do |
|---|---|
| `0` | Read the final message. A normal run has no steps left. |
| `2` | Read the question. [Resume the same run with your answer](.github/skills/conductor/SKILL.md#answer-a-wait-point). |
| `1` | Check the reported error before retrying. |
| `130` or `143` | The run was interrupted. Check the last step before resuming. |

## How it works

- **Coding tools.** Claude Code, Codex, Copilot CLI, and Antigravity can run steps. Use `--events json` for a stream of tool calls and decisions, or set `"transport": "headless"` to use the command-line tools directly. See [ACP and adapters](.github/skills/conductor/SKILL.md#acp).
- **Permissions.** Conductor answers tool permission requests automatically. Review the [sandbox settings and limits](.github/skills/conductor/SKILL.md#sandbox) before an unattended run. Network controls vary by tool. Antigravity lacks a host allowlist, and Copilot needs `slirp4netns` on Linux for allowed hosts.
- **GitHub writes.** In [GitHub mode](.github/skills/conductor/SKILL.md#github-issue-and-pull-request-mode), agents queue updates locally. Conductor syncs them after a successful step. A failed sync keeps the queue for retry. A failed or cancelled step's updates stay unpublished.
- **Approvals.** [Optional Jev decisions](.github/skills/conductor/SKILL.md#let-jev-approve-a-wait-point) are off by default. When enabled, Jev can approve the approach, edits, and completion. A step marked `gate` always needs a person.

See the [skill instructions](.github/skills/conductor/SKILL.md) for configuration, recovery, and sending findings to a running builder.
