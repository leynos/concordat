# ci-gate-integrity

Audits four ways a gate reads green without checking anything. The audit is
read-only: it never runs a workflow or a recipe.

## Findings

| ID     | What it reports                                                |
| ------ | -------------------------------------------------------------- |
| GI-001 | A test, lint or typecheck step that cannot fail the run        |
| GI-002 | A `uses:` of another repository that is not a full commit SHA  |
| GI-003 | A library with doctests that no command runs                   |
| GI-004 | A gate recipe that discards a gate tool's exit status          |

## What the readers leave out

The rule prefers a missed defect to a false report.

- GI-001 reads only steps that call `make` with a `test`, `lint` or `typecheck`
  goal. Only a literal `continue-on-error: true` and a constant-false `if` are
  reported. Every other condition is left alone.
- GI-003 counts any command in any recipe or workflow that can run doctests,
  reached or not. `cargo test` counts unless a target selector narrows it.
- GI-004 reads the recipes that `test`, `lint`, `typecheck` and `build` reach.
  A command that is not a gate tool may be tolerated, as in `rm ... || true`.
  A line that handles a status itself (`if`, `for`, `exit`, `$$?`, `set -e`)
  is not judged for `;`.
