# mutation-testing-baseline

Audits that a repository's tests are measured by scheduled mutation testing.
The sensor is a Conftest/Rego policy evaluated over a
`policy-input/mutation-testing-baseline` envelope built by
`concordat artefact rule run`.

## Check

**MT-001** (warning) applies to each language the checkout holds with tests:

- **Rust:** a `Cargo.toml` anywhere in the tree, with a test attribute in a
  `.rs` file below it.
- **Python:** a `setup.py`, or a `pyproject.toml` with `[project]` or
  `[tool.poetry]`, with a `def test_` in a `test_*.py` or `*_test.py` file
  below it. A `pyproject.toml` that only configures tools is not a project.

Vendored, build, hidden, `examples`, `fixtures`, `templates`, `testdata` and
`third_party` directories are not read.

For each such language a job must call
`leynos/shared-actions/.github/workflows/mutation-cargo.yml` (Rust) or
`mutation-mutmut.yml` (Python), pinned to a full commit SHA, from a workflow
that has a `schedule` and a `workflow_dispatch` trigger and no `pull_request`,
`pull_request_target` or `merge_group` trigger. `shared-actions` may call its
own workflows by path, without a ref. A job disabled with `if: false` does not
count. Where no other call for a language complies, a workflow that cannot be
read, or a call whose reference is an expression, is indeterminate.

The rule reads files only. It does not say whether the runs pass, or how many
mutants survive.

## Exemptions

The `exemptions` parameter names a `repository`, an optional `language` and a
`reason`; without `language` the whole repository is exempt, and a blank reason
voids the entry. Most entries have one of two reasons:

- **The product is Rust: the Python is CI and test tooling only.** Mutating it
  would measure the tests of the tooling, not of the product.
- **No working caller.** The shared workflows cannot run this code: a Rust
  workspace whose manifest is not at the root, or Python that the tests cannot
  observe being mutated, or a Python project not managed by uv.

A repository with no meaningful test suite, a prototype, a mockup or an
upstream fork may also be exempt, with that reason.

## Regenerating the fixtures

```shell
uv run python \
  platform-standards/canon/lint-rules/mutation-testing-baseline/fixtures/generate.py
```
