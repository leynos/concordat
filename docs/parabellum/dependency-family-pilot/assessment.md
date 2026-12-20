# Dependency-family contract pilot assessment

Report-only audit of four pinned consumers against the
`dependency-family-contracts` rule package. No consumer configuration was
written and no scheduled or estate-wide CI was dispatched.

- Date: 2026-12-19.
- Rule package: `dependency-family-contracts` v0.6.16.
- Relationship data:
  `platform-standards/canon/data/dependency-families.yaml`, SHA-256
  `2571ad9b3e3baa6108cba36ff407d50a12a5e544f6f2ea50c1447fb66da70386`.
- Ledger: `ledger.jsonl`; rendered report: `report.md`.

## Input revisions

Each consumer is fetched at the exact commit below, not at its default-branch
head, so the result can be reproduced after the branches move.

| Consumer       | Revision                                   |
| -------------- | ------------------------------------------ |
| cuprum         | `db4b14dfccc270e1387a3fe9713b14e071f2a062` |
| femtologging   | `33858df8a078a861982afc5fd1dbfd733293dd84` |
| tei-rapporteur | `eaea7024a73aa8cb2d7a35c22d0d92fb13ccd14a` |
| netsuke        | `e52d3ef49429392eebeb484aa4d6622ca79782dd` |

## Results

| Consumer       | Verdict      | Findings                                                                                                                          |
| -------------- | ------------ | --------------------------------------------------------------------------------------------------------------------------------- |
| cuprum         | noncompliant | DF-002: no `maturin-pyo3` member is protected in every declaration by a bound, an `ignore` rule or a breaking-class `ignore` rule |
| femtologging   | noncompliant | DF-008: no native `uv` entry; DF-006: `maturin-pyo3` and `pytest-pytest-bdd` are unjudgeable                                      |
| tei-rapporteur | noncompliant | DF-002: no `maturin-pyo3` member is protected in every declaration by a bound, an `ignore` rule or a breaking-class `ignore` rule |
| netsuke        | noncompliant | DF-008: no native `pip` entry                                                                                                     |

Every run since v0.4.1, including the rebased #456 floor evidence and the
v0.6.9, v0.6.10, v0.6.11, v0.6.12, v0.6.13, v0.6.14, v0.6.15 and v0.6.16
corrections to source, lane, consistent per-job holdback and grouping
evaluation across workspace member and root jobs, per-job shadowed and missing
narrow-group diagnostics, tuple-exemption coverage, semantic matching of uv
lock-edge markers under `requires-python`, `dependency-type`, target-branch,
ancestor-workspace, inherited `default-features` and multi-ecosystem precedence
handling, reproduces these verdicts at the same pinned revisions: the collector
corrections changed how facts are established, not which relationship these
four repositories leave unprotected.

## Hypothesis assessment

### H1: broad grouping leaves documented relationships unprotected

- State: **supported (not falsified)**.
- Evidence kind: static rule run over the pinned revisions.
- tei-rapporteur and cuprum: `maturin-pyo3` is a `tuple` of independently
  versioned packages, and neither member carries an upper bound or an `ignore`
  rule for its breaking update class (DF-002). Their existing grouping does not
  protect the relationship the issue names. cuprum was inconclusive before its
  crates were read through the declared workspace; the declaration is present
  and the finding is now specific rather than missing evidence.
- femtologging and netsuke: the root Python surface is covered only by groups
  for other ecosystems (`github-actions`, `rust-toolchain`, and for
  femtologging a `pip` entry). The native ecosystem is not monitored (DF-008),
  so no group protects it at all.
- Confidence: high for the observed configurations, limited to these
  revisions. No repository among the four already protected the relationship,
  so no duplicate rule is proposed.
- Per consumer, at the pinned revision: cuprum DF-002 (H1 supported);
  tei-rapporteur DF-002 (H1 supported); femtologging DF-008 plus DF-006 for the
  unjudgeable tuple (H1 supported for the native-monitoring half, inconclusive
  for the tuple); netsuke DF-008 (H1 unsupported for type identity, because its
  `ortho_config`/`fluent-bundle` pair is not reported: the relationship is
  protected by its lock identity, and only the native Python monitoring is
  missing). H1 is therefore supported for two of the four consumers and
  unsupported or inconclusive for the other two, rather than uniformly
  supported.

### H2: matching the policy prevents relevant failures

- State: **untested**.
- The static run proves authored coverage, bounds and declaration equality. It
  does not prove that a matched family builds or behaves correctly, and this
  pilot ran no mixed-version build.
- Owning work: `shared-actions#588` for executable canaries; the consumer owns
  application semantics. No "grouping fixes everything" claim is made.
- Per consumer: cuprum untested; femtologging untested; tei-rapporteur
  untested; netsuke untested. None had a matched failure reproduced here, so
  none supports H2 at this revision.

### H3: nested, inherited or aliased dependencies escape discovery

- State: **partially refuted**.
- Evidence kind: static rule run plus generator mutation fixtures.
- cuprum's `rust/cuprum-rust/Cargo.toml` and netsuke's
  `build_slice_fixture/Cargo.toml` and `test_support/Cargo.toml` are nested
  manifests that declare catalogue members (`pyo3`, `ortho_config`, `sha2`).
  Each is a member of a workspace the repository declares, so reading members
  through the governing workspace reaches them: cuprum's edges now yield DF-002
  rather than DF-006, and netsuke's fixtures no longer produce a
  missing-evidence finding. Nested members of a governed workspace do not
  escape. Cargo also makes an in-tree path dependency of a member a member
  without a `members` glob; ownership is read with Cargo's own rules, so such a
  crate resolves against the workspace lock and is covered by the root's
  Dependabot entry.
- A nested manifest outside every declared surface and outside every governed
  workspace still escapes, and is reported as DF-006 rather than passing; the
  generator fixtures exercise that boundary along with renamed (`pyo3-serde` to
  `serde-pyobject`), workspace-inherited, optional feature-lane and
  target-specific edges.
- Confidence: high for the workspace-member boundary; medium for a manifest
  reached by neither a surface nor a workspace, whose lock is not read.
- Per consumer: cuprum partially refuted (its nested crate is read through the
  declared workspace, and no DF-006 escapes); femtologging partially refuted
  (its native crate is a real declared member, so only the missing native
  monitoring is reported); tei-rapporteur partially refuted (its renamed bridge
  resolves to the published name); netsuke partially refuted (its nested
  fixtures are read through the workspace, and the `ortho_config` identity is
  linked by the lock). No consumer among the four still hides a catalogue
  member outside every surface and workspace.

## Per-consumer evidence

| Consumer       | Contract kind           | Observed                       | Missing evidence                      | Owning work                |
| -------------- | ----------------------- | ------------------------------ | ------------------------------------- | -------------------------- |
| cuprum         | type identity (PyO3)    | no bound or ignore on a member | migration evidence                    | cuprum#589, concordat#116  |
| femtologging   | tuple, release family   | no native `uv` monitoring      | native Dependabot entry; tuple bounds | femtologging#430           |
| tei-rapporteur | tuple (maturin/PyO3)    | no bound or ignore on a member | migration evidence                    | tei-rapporteur#185         |
| netsuke        | type identity, features | no native `pip` monitoring     | native Dependabot entry               | netsuke#477, concordat#116 |

All four findings are open, consumer-owned work. The pilot writes nothing to
those repositories.

## Observations only

These were read from linked issues and manifests, not reproduced as experiments
here.

- Cyclopts behaviour boundaries (lading#340, ghillie#181, polythene#124) are
  not a numerical co-version requirement and receive no static check.
- Corbusier's authored action-pin equality (#197–201, tracked in #220) is
  represented by the existing CV-005 reader and reviewed pins; runtime coupling
  remains unresolved.
- MXD#626 separates the submitted dependency graph from the graph actually
  executed; provenance must precede any resolving warm-up.
- Wildside Engine#174 records that bincode 3.0.0 is an unsuitable retirement
  release; no decoder vulnerability is claimed.
- typos-config-builder#71 concerns an archived consumer whose current source
  carries a local exception; no redundant migration is proposed.
- Ghillie#32 and concordat#34 show that a package-name and version comparison
  is insufficient without path and group scope.
- cuprum#593 shows one lock exercised through different compiler, command,
  feature and stage subsets; a green production subset does not certify the
  development graph.
- TEI#190 and TEI#148 separate a source-level API break and an observed first
  blocker from dependency causality; static grouping cannot repair either.
- femtologging#430 advances an exact development pin inside an unchanged
  build-system range; constraint form and effective selection matter, and
  textual inequality alone is not drift.

## What the pilot proves and does not prove

- Proves: the policy reads real pinned trees, refuses to pass when facts are
  missing, and reports the four findings above with paths and a smallest repair.
- Does not prove: runtime compatibility, updater scheduling or PR
  classification, or that a group update would succeed.
- No consumer configuration, workflow or dependency was modified.

## Reproducing

```shell
uv run python -m scripts.parabellum_sweep \
  --estate docs/parabellum/dependency-family-pilot/estate.yaml \
  --ledger docs/parabellum/dependency-family-pilot/ledger.jsonl \
  --package dependency-family-contracts
uv run python -m scripts.parabellum_sweep report \
  --ledger docs/parabellum/dependency-family-pilot/ledger.jsonl \
  --output docs/parabellum/dependency-family-pilot/report.md \
  --package dependency-family-contracts
```
