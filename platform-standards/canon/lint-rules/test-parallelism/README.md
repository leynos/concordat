# test-parallelism

Audits that a repository's tests and linters run in parallel, and that every
run that stays serial names what it shares. The audit is read-only. It
evaluates a `policy-input/test-parallelism` envelope built by
`concordat artefact rule run`; it never runs a test.

## Why

A serial test run is the commonest large cost in the estate's CI: a 22 minute
serial pytest suite, a nextest group limited to one thread for a shared cluster
the library no longer shares, 246 `#[serial]` sites in one repository. Each
began as a sensible guard and outlived its reason. The rule makes a serial run
a named decision with a reason, which is reviewable, instead of a default
nobody chose.

## Findings

| Id     | Meaning                                                                                                                                                                                                    |
| ------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| TP-001 | A `pytest` run has no xdist workers: no `-n` on the command line, in `PYTEST_ADDOPTS` or in the configuration's `addopts`, or `-n 0`, `-n 1` or `-p no:xdist`.                                             |
| TP-002 | A Rust test run is pinned to one thread: `--test-threads=1`, `NEXTEST_TEST_THREADS=1`, `RUST_TEST_THREADS=1`, `nextest -j 1`, or a nextest test group (`max-threads = 1`) or profile (`test-threads = 1`). |
| TP-003 | `#[serial]` has no key, which is never compliant; or `#[serial(key)]` has no "stays serial because" comment in the three lines above it and no exemption. A key alone is not a reason.                     |
| TP-004 | A `pylint` run has no `--jobs` (or `--jobs 1`) and the configuration sets no `jobs`.                                                                                                                       |
| TP-005 | Indeterminate: a file, include or matrix the audit could not read.                                                                                                                                         |

A command that holds a word the audit could not resolve is indeterminate under
its own rule id, unless a resolved flag already settles it: a visible `-n auto`
is parallel whatever follows.

## What is read

- The root `Makefile` and the files it `include`s. Every recipe line of every
  rule is read, not only those `make test` reaches, because CI calls targets by
  name. Variables are resolved statically through `=`, `:=`, `?=` and `+=`, so
  `$(PYTEST_XDIST_ARGS)` is read as the flags it holds. A variable assigned
  under a Make condition, by `!=`, or in a `define` block has no one value and
  stays unresolved.
- Every workflow and composite action, once per matrix combination with
  `${{ matrix.name }}` filled in. A step's environment is the workflow's, then
  the job's, then the step's own.
- `pyproject.toml`, `pytest.ini`, `tox.ini`, `setup.cfg`, `.pylintrc` and
  `pylintrc`, for `addopts` and `jobs`.
- `.config/nextest.toml`, for serial test groups and profiles.
- Every `.rs` file outside `target`, `vendor`, hidden and similar trees, for
  `#[serial]`. A `//` comment line is not an attribute.

For the shared `generate-coverage` action, an explicit `pytest-workers` input
overrides the default of `auto`. Empty, zero and one are serial. A computed
matrix leaves literal commands readable and unknown counts indeterminate.

Doctest-only runs and `-p no:xdist` runs are not exempt.

## Exemptions

The `exemptions` parameter lists runs that stay serial. Each entry gives the
`repository` (`owner/name`, read from the `origin` remote), a `site` and a
`reason` naming the shared resource. A blank reason voids the entry.

| Site                                  | Names                                                             |
| ------------------------------------- | ----------------------------------------------------------------- |
| `Makefile:<target>`                   | A recipe of the Makefile (or `mk/x.mk:<target>` for an include).  |
| `<workflow path>:<job>`               | A job of a workflow, such as `.github/workflows/ci.yml:coverage`. |
| `.config/nextest.toml:<group>`        | A nextest test group.                                             |
| `.config/nextest.toml:profile.<name>` | A nextest profile.                                                |
| `<source path>`, `serial(<key>)`      | A keyed `#[serial]` file, or every use of one key (TP-003 only).  |

An unkeyed `#[serial]` cannot be exempted: key it or remove it.

The default exemptions hold the df12 pylint plugin (`df12-python-lints`), which
cannot yet run under `--jobs`; remove the entry when the release that fixes it
(df12-python-lints#24) is pinned.

## Severity

Findings carry `warning` severity so the package ships as an estate survey; the
`severity` parameter raises them to `error`. An envelope defect is always an
error.

## Limits

Variables a Make condition or `$(shell ...)` decides are unresolved, not
guessed. A workflow expression other than a matrix reference is unresolved. A
script that wraps a test runner is not read. `.cargo/config.toml` and an
exported Makefile variable that sets `NEXTEST_TEST_THREADS` are not read.
