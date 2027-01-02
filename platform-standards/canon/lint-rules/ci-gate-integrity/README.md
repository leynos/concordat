# ci-gate-integrity

Audits four ways a gate reads green without checking anything. The audit is
read-only: it never runs a workflow or a recipe.

## Findings

| ID     | What it reports                                               |
| ------ | ------------------------------------------------------------- |
| GI-001 | A test, lint or typecheck step that cannot fail the run       |
| GI-002 | A `uses:` of another repository that is not a full commit SHA |
| GI-003 | A library with doctests that no command runs                  |
| GI-004 | A gate recipe that discards a gate tool's exit status         |

## What the readers leave out

The rule prefers a missed defect to a false report. A file it cannot read in
full, such as a Makefile that parses only in part or includes other files, is
reported as `not checked` (EN-001), so that silence is not mistaken for a pass.

- GI-001 reads only steps that call `make` with a `test`, `lint` or `typecheck`
  goal. Only a step's literal `continue-on-error: true` and a constant-false
  `if` are reported. A job that tolerates failure as a whole still shows red,
  so it is left alone.
- GI-002 makes one finding per repository, third-party references first. A tag
  counts even where the publisher documents it.
- GI-003 treats a library as covered when any command of the Makefile, the
  Netsukefile or a workflow can run doctests, a step passes a `doctests` input,
  or its manifest sets `doctest = false`. `cargo test` counts unless a target
  selector narrows it.
- GI-003 reads doctests in `///` and `//!` line comments only, not in block
  comments. It ignores a `--doc` inside a `#` comment. Where a repository has
  neither a Makefile nor a Netsukefile, and no workflow runs its doctests, the
  crates are reported as `not checked`.
- GI-004 reads the recipes that `test`, `lint`, `typecheck` and `build` reach.
  A command that is not a gate tool may be tolerated, as in `rm ... || true`. A
  line that handles a status itself (`if`, `for`, `exit`, `$$?`, `set -e`) is
  not judged for `;`.
- GI-004 counts a gate tool only where it is the command run, directly or
  through a launcher such as `uv run`. Where `.SHELLFLAGS` asks for errexit, a
  `;` discards nothing and is not reported.
- A manifest or library source that cannot be read, or lies outside the
  checkout, is "not checked". A Makefile, Netsukefile or workflow command that
  calls a script in the checkout which names `cargo test` counts as running
  doctests, because the script is not interpreted.
- Every `.rs` file below a library's source directory is read; `mod`
  declarations are not followed. A called script that delegates to another
  command without naming `cargo test` is not followed either.
