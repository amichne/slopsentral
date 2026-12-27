# Origin of the workflow graph fixtures

The jobs files came from `gh api` in GitHub CLI 2.89.0 on 2026-12-22.
Each file name ends with the run ID.
The request was `repos/amichne/slopsentral/actions/runs/ID/jobs?per_page=100`.
Only the fields that the parser reads remain.

The workflow files are reduced copies from commit `f0b0433`.
The full files give the same graph as these copies.
