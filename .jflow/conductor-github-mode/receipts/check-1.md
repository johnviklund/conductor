# check-1 @ d56b95cda7a57b32a2e7f8232de33614c799cc15 · gpt-6.1-sol high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 1` → gate exits 2; approval exits 0; both seats run; external log; clean tree |
| 2 | BROKEN | defect 1 |
| 3 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 3` → no/n post nothing; yes/y post one Yes: gate using --confirmed |
| 4 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 4` → logged builder resumes; takeover keeps model and uses GitHub note prompt |
| 5 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 5` → both modes deny ssh; only local mode denies gh |
| 6 | PROVED | `python3 .jflow/conductor-github-mode/drive.py --row 6` → exit 0/2/1 leave clean tree, no .jflow or log commit, external stop event |
| 7 | PROVED | `cat .github/skills/conductor/SKILL.md` → documents #N, issue URLs, jflow.mode, external log, note approvals and gh access |
| 8 | PROVED | `CONDUCTOR_JFLOW=/home/john/.codex/skills/jflow/scripts/jflow.py python3 -m unittest discover -s .github/skills/conductor/scripts/tests` → Ran 20 tests; OK; no skips |

## Defects
- 1. [use] .github/skills/conductor/scripts/conductor.py, Conductor.attempt: run `JFLOW_CONFIG=jflow.json conductor.py demo --repo repo` from the directory holding an external config with mode github. Parent jflow selects build, but the child changes cwd to repo and resolves the same relative config there. Its record looks for .jflow/demo/spec.md and conductor exits 1. Pass the resolved config path to children so they retain GitHub mode. Evidence: `python3 .jflow/conductor-github-mode/drive.py --relative-config` → parent next=build; child record looks for .jflow/demo/spec.md; conductor exits 1

## Maybes
- None.
