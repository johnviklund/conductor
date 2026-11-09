# conductor-drives-jflow
Status: ready
Base: c5c5bd8

## Problem
Every jflow step waits for the human to type the next command, though `jflow.py next --json`
already names the step, seat and wait points. Conductor drives only `workflow`, only inside T3,
and its router cannot read jflow's JSON. Roadmap item 1.5 in
https://github.com/johnviklund/hq/blob/main/docs/jflow-standalone-and-hq-roadmap.md

## Goals
1. One command, `conductor <slug>`, in a repo with a ready spec runs build, check, fix and done back
   to back, each headless in the seat's CLI (`claude -p`, `codex exec`, `copilot -p`) on the model
   and effort `jflow.py seat` names.
2. Fix, accept, live and done resume the builder's session; a failed resume starts fresh on the
   builder's model and is logged.
3. It stops for the human at every human stop from `next` and at a spec step. When the human
   answers a wait point, it commits the `Yes:` line and carries on.
4. A seat that will not start uses its named fallback; a null fallback stops with the reason.
5. Each start, fallback, stop and answer is a conductor line in `run.jsonl`, so the trial can tell
   conductor-driven runs apart. Conductor may drive real runs before the trial verdict.
6. Standard-library Python 3.9, any terminal, no T3 and no hq.

## Non-goals
- Jev, hq project config, lanes, foreman, T3 threads or schedules.
- `workflow` support and `next-step.py` routing: removed.
- Running the spec step.
- Changes to jflow.

## Constraints
- Must not break: jflow run by hand without conductor; `jflow.py summary`; the three j-skills suites.
- Ask first: any change to jflow's `next --json`, `seat` or `flow.json` contract.
- Which CLI runs a seat comes from conductor's own config: default `anthropic` to Claude Code and
  `openai` to Codex; the work laptop maps both to Copilot.
- Gate: none. The live row runs in a throwaway repo with no remote.

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | Build, check, done run unattended on their seats (goal 1) | `conductor <slug>` on a fixture repo with fake CLIs on PATH | fake CLIs log argv | build gets `claude -p` with `--model claude-opus-5.5 --effort medium`; check gets `codex exec` with gpt-6.1-sol at high; no human prompt between steps; run ends at `step: null` | new | red |
| 2 | Builder-session steps resume (goal 2) | same | a fix after a failing check | fix gets `--resume <build session id>`; on a failed resume, a fresh `claude -p` on the builder model plus a log line | new | red |
| 3 | Human stops halt it (goal 3) | same | spec not ready; `Yes: gate` missing; a BLOCKED row; the check cap | prints the blocker, or tells the human to write the spec; starts no CLI; exits as stopped | new | red |
| 4 | An answer clears only its point (goal 3) | same | answer the gate stop | one commit touching only `notes.md` adds `Yes: gate · "<words>" · <date>`; `next` moves past the gate and no other point | new | red |
| 5 | Fallback is named, never silent (goal 4) | same | fake codex rejects sol | check runs on gpt-6-astra and a log line names it; with a null fallback it stops naming the seat | new | red |
| 6 | A failed step stops it (goal 1) | same | CLI exits nonzero; `next` unchanged after a step | stops with the error or "no progress"; starts no further step | new | red |
| 7 | The log is readable (goal 5) | `run.jsonl`, `jflow.py summary` | after row 1, diff summary with and without conductor lines | conductor lines exist for each start and stop; summary numbers match | new | red |
| 8 | Work laptop can use Copilot | conductor config | map both vendors to copilot, rerun row 1 | each step gets `copilot -p --model … --reasoning-effort …` | new | red |
| 9 | Python 3.9, standard library only (goal 6) | the driver and its tests | run under uv's Python 3.9 | pass; no non-stdlib import | new | red |
| 10 | `workflow` support is gone | conductor repo | grep `next-step.py` and `workflow` in skill and scripts | no hits; `SKILL.md` describes the jflow loop | new | red |
| 11 | Works with real CLIs | throwaway repo with a one-line spec | real `claude` and `codex` drive build to done | `next` reports done; receipt and conductor lines exist; the human typed nothing but wait points | new | red |

## Human checks
- The first real product run driven by conductor: does it save the babysitting?
- Copilot on the work laptop, which this machine cannot prove.
