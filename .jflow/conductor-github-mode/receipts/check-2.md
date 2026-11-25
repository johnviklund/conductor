# check-2 @ c24f582c2d3bf516281df9a36adc1f154c19966d · gpt-6.1-sol high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 1` → gate exits 2; approval exits 0; build/check/live/check/done; external log; clean tree |
| 2 | BROKEN | defect 1 |
| 3 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 3` → public repo no/n post nothing; yes/y post one Yes: gate with --confirmed |
| 4 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 4` → fix resumes logged builder; takeover uses same model and GitHub note prompt |
| 5 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 5` → both modes deny ssh; only local mode denies gh |
| 6 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 6` → exits 0/2/1 leave clean tree, no .jflow or log commit, external stop event |
| 7 | PROVED | `cat .github/skills/conductor/SKILL.md` → documents targets, linked-worktree log path, note approvals and gh access |
| 8 | PROVED | `CONDUCTOR_JFLOW=/home/john/.codex/skills/jflow/scripts/jflow.py python3 -m unittest discover -s .github/skills/conductor/scripts/tests` → Ran 20 tests in 147.991s; OK; no skips |

## Defects
- 1. [edge] .github/skills/conductor/scripts/conductor.py:147, Conductor.__init__: caller sets JFLOW_CONFIG=link/../jflow.json with link pointing to actual/nested and GitHub config at actual/jflow.json. os.path.abspath removes link/.. before symlink resolution, selecting a different file. Direct jflow selects build; conductor exits 1 and commits .jflow/demo/run.jsonl. Preserve the config's filesystem meaning when making its path absolute. Ordinary relative paths, spaces and non-symlink parent paths pass. Evidence: `python3 .jflow/conductor-github-mode/drive.py --config-paths` → link/../jflow.json works in jflow; conductor exits 1 and commits .jflow/demo/run.jsonl

## Maybes
- None.
