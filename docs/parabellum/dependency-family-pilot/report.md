# Operation Parabellum `dependency-family-contracts` survey report

Generated from `docs/parabellum/dependency-family-pilot/ledger.jsonl` by
`python -m scripts.parabellum_sweep report --package dependency-family-contracts
--ledger docs/parabellum/dependency-family-pilot/ledger.jsonl --output
docs/parabellum/dependency-family-pilot/report.md`.
Do not edit by hand.

Rule package: `dependency-family-contracts` v0.6.12; makeutil `d33acd3ecb8d`.

## Summary

- noncompliant: 4

Findings by rule:

- DF-002: 2
- DF-006: 2
- DF-008: 2

## Repositories

Table 1: Latest verdict and findings per estate repository.

| Repository            | Verdict      | Commit       | Findings                                                                                                                                                                                                                                                                                                                                                                                                                      |
| --------------------- | ------------ | ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| leynos/cuprum         | noncompliant | db4b14dfccc2 | DF-002 (noncompliant) maturin-pyo3: maturin, pyo3 are independently versioned and no member is protected in every declaration by an upper bound, an ignore rule, or a breaking-class ignore rule; add a documented bound or record a reviewed exception (a shared multi-ecosystem group coordinates delivery but does not establish compatibility); migration evidence: <https://github.com/leynos/shared-actions/issues/588> |
| leynos/femtologging   | noncompliant | 33858df8a078 | DF-006 (indeterminate) maturin-pyo3 cannot be judged: no uv entry covers /; DF-008 (noncompliant) pyproject.toml is not monitored by its native uv ecosystem (covered by: github-actions, pip, rust-toolchain); add a native uv entry; DF-006 (indeterminate) pytest-pytest-bdd cannot be judged: no uv entry covers /                                                                                                        |
| leynos/netsuke        | noncompliant | e52d3ef49429 | DF-008 (noncompliant) pyproject.toml is not monitored by its native pip ecosystem (covered by: cargo, github-actions, rust-toolchain); add a native pip entry                                                                                                                                                                                                                                                                 |
| leynos/tei-rapporteur | noncompliant | eaea7024a73a | DF-002 (noncompliant) maturin-pyo3: maturin, pyo3 are independently versioned and no member is protected in every declaration by an upper bound, an ignore rule, or a breaking-class ignore rule; add a documented bound or record a reviewed exception (a shared multi-ecosystem group coordinates delivery but does not establish compatibility); migration evidence: <https://github.com/leynos/shared-actions/issues/588> |

## Repositories by rule

Table 2: Distinct repositories with blocking evidence per rule.

| Rule   | Severity | Noncompliant repositories | Indeterminate-only repositories | Would fail at error |
| ------ | -------- | ------------------------- | ------------------------------- | ------------------- |
| DF-002 | error    | 2                         | 0                               | 2                   |
| DF-006 | error    | 0                         | 1                               | 1                   |
| DF-008 | error    | 2                         | 0                               | 2                   |
