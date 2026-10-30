# conductor

A skill that drives unattended j-skills workflow runs through T3 Code. It reads `next-step.py --json` from j-skills and hands each phase to the model the JSON names.

Install beside j-skills with `npx skills add johnviklund/conductor`.
In a T3 Code thread for the target repo, run `conductor SLUG` for a brief with `Mode: unattended`.
