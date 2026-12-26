# dependency-family-contracts

Checks that the dependency relationships the estate has recorded are protected
by the repository's Dependabot configuration. The audit is report-only: it
declares no mutations and writes no configuration. It evaluates an envelope
built by `concordat artefact rule run` from the repository's manifests, locks
and Dependabot configuration, plus the relationship data in
`platform-standards/canon/data/dependency-families.yaml`.

A relationship applies only where the repository declares every member, in any
governed manifest: the Cargo surfaces and the member crates of each governed
workspace root (nested and workspace-inherited dependencies included,
`package =` renames resolved to the published name), and every `pyproject.toml`
outside hidden and vendored trees (nested projects included). Members are read
for these facts only and are not Rust surfaces, so a workspace needs no member
declared in `language.rust.surfaces`. Facts are collected outside policy
evaluation; the policy opens no file and contacts no registry.

Dependabot entries are compared with the branch the checkout is reading. An
entry without `target-branch` applies to the default branch; one naming a
different branch covers nothing here, while one naming the audited branch
counts. When the checkout is detached and its branch is unknown, an entry
carrying `target-branch` makes the affected coverage and monitoring facts
indeterminate rather than reporting missing coverage.

## Rules

- **DF-001** A `family` or `type-identity` relationship whose members no single
  narrow Dependabot group takes ahead of the catch-all, and no narrow group
  could, or whose members an `ignore` rule holds back unevenly: the eligible
  members can still update while the held-back ones stay behind. An ignore rule
  is read per update class, so a rule covering only minor updates splits the
  family in the minor class and leaves the others as the groups left them.
  Dependabot runs one job per covering entry and each job applies its own
  `ignore` rules, so a class is held back only when every job that reaches a
  member ignores it for that class; a workspace member is reached by jobs for
  both its own directory and its workspace root. Holdback reads the same
  relevant jobs as grouping, including a multi-ecosystem entry retained through
  its entry-level group, so an active job cannot be excluded from holdback
  while it is still recorded for grouping. Grouping is judged for every job
  that can update a member in the class: each such job must take every member
  together in one narrow group ahead of the catch-all, so a grouped member job
  cannot hide an ungrouped workspace-root job that can split the family. Each
  relevant job is classified separately: one shadowed job does not hide another
  job that still lacks a narrow family group. Holding every member back within
  a class on every job that reaches it is not a finding. Every update class a
  member can receive is checked, not only the one that breaks the current line.
  A family whose members join one multi-ecosystem group while their entry-level
  groups disagree is indeterminate (DF-006), because Dependabot does not
  document which selection wins. Repair: add a group for the family, or hold
  the whole family back together.
- **DF-002** A `tuple` of independently versioned packages (for example maturin
  with PyO3) with no upper bound and no `ignore` rule that holds a member back
  for the class that can break it. Dependabot runs one job per covering entry
  and each job applies its own `ignore` rules, so every job that reaches the
  member must ignore it for that class: an ignore on one entry beside another
  that still takes the package protects nothing. A group cannot select mutually
  compatible latest versions, an exact pin is the thing a version update
  replaces, and a shared multi-ecosystem group only coordinates delivery: it
  selects no compatible versions and proves no ABI compatibility, so it is not
  protection. An `ignore` rule must name the published package, not an alias. A
  relationship may record `fixed_from` (a member and the release that ended the
  incompatibility): a repository whose requirement floor or locked version of
  that member is at or above it needs no bound. An unknown version is not
  enough, so a repository with no floor and no lock is still reported.
- A declaration the lock cannot resolve to one identity makes its family
  DF-006, even when another member records an edge to it: one resolved boundary
  does not settle a contradictory declaration. Pip's normal absence of a lock
  is not such a failure. A family whose every member a breaking-class `ignore`
  rule holds back on every job that reaches it draws no grouping finding,
  because nothing can move. Holding a class back is evaluated per update class
  across every job that reaches the member, so one job's major ignore does not
  mask another job that ignores only patch.
- **DF-003** A narrow group matches every member of a family, but an earlier
  group takes one of them first. Shadowing is judged in each job that can
  update a member, so a clean narrow group in another job does not excuse it,
  and it starts from every matching narrow group: a catch-all ahead of an
  existing narrow family group is still reported as shadowing rather than as a
  missing group. Each relevant job is classified separately, so a shadowed job
  does not suppress DF-001 for another job that has no narrow family group.
  Repair: move it ahead of the shadowing group.
- **DF-004** A derived input declared in `.concordat` no longer matches its
  canonical value: a copied Makefile variable, recipe, workflow environment
  value or action input has drifted. Repair: update the occurrence, or record
  an override with a rationale and a review trigger.
- **DF-005** A documented compatibility bound in `.concordat` is no longer held
  by the declaration: the declaration now admits a version the bound excluded,
  or has removed its ceiling. Repair: restore the bound, or record the
  migration evidence and update the bound.
- **DF-006** The facts could not be established: no decodable Dependabot
  configuration, a manifest or lock that cannot be read, a Cargo manifest
  outside the governed Rust surfaces that declares a package some relationship
  names or cannot be read (a repository that has not declared
  `language.rust.surfaces` is read at its root only), an exception without a
  rationale and a review trigger, or a type identity whose members the lock
  records only as siblings under one project, with no edge from one member to
  another. Always indeterminate, never compliant.
- **DF-007** A `type-identity` relationship whose lock links its members and
  resolves an exchanged type at more than one identity, or whose declaration
  resolves to a different identity from the one the lock links. A relationship
  the lock does not link stays DF-006: two standalone manifests that both
  depend on a crate say nothing about one exchanged type. Repair: align the
  requirement with the version the other members were built against.
- **DF-008** A Python or Cargo surface is not monitored by its native
  ecosystem, or the same Python requirements are covered by both `pip` and `uv`
  entries. Repair: keep one native entry per surface. A pip group's
  `dependency-type` is read against the declaration's effective kind, and
  Dependabot merges a package's requirements in one project into a single
  dependency whose groups are the union, so a package declared in any
  production group is production throughout that project, including when it
  also appears in a development extra. An optional dependency is development
  unless its extra is named `default`, `install_requires` or `dependencies`,
  which Dependabot's pip production check treats as production.
- **DF-009** An action a `dependencies.derived_inputs` entry declares as its
  canonical value is not among that entry's reviewed SHAs. Only registered
  actions are checked: a SHA-pinned action no derived input names is outside
  this rule. Repair: record the review that approved the pin, or move to a
  reviewed commit.

## Exceptions

A repository may deliberately stay on an older generation. Record it in
`.concordat`:

```yaml
dependencies:
  family_exceptions:
    - relationship: pyo3-build-config-family
      rationale: the extension stays on the 0.28 generation
      review_trigger: review when PyO3 0.30 ships
```

An exception that lacks any of the three fields is reported (DF-006) and does
not exempt the relationship.

A repository that documents a relationship without declaring every member
locally can name it in `family_contracts`; the rule then applies it and reports
a missing member (DF-006) rather than silently skipping it.

## Documented bounds

Record a compatibility bound the repository relies on:

```yaml
dependencies:
  protected_bounds:
    - relationship: pyo3-build-config-family
      package: pyo3
      bound: "<0.29"
      rationale: the extension relies on the 0.28 build interface
      review_trigger: review when the extension migrates to 0.30
```

`manifest` and `evidence` are optional. A bound this audit cannot parse, or a
package that is not a member of the named relationship, is indeterminate
(DF-006), never held.

## Derived inputs

Record a canonical value and every place it is copied:

```yaml
dependencies:
  derived_inputs:
    - id: pyo3-version
      comparator: satisfies
      canonical:
        manifest: Cargo.toml
        package: pyo3
      selectors:
        - kind: makefile-variable
          path: Makefile
          variable: PYO3_VERSION
      rationale: one PyO3 line across the build
      review_trigger: review when PyO3 0.29 is adopted
```

`comparator` is `equal` or `satisfies`. Selector kinds are `makefile-variable`,
`makefile-recipe`, `workflow-env`, `action-input` and `action-ref`; each names
the file and the variable, tool or action it reads. A selector the audit cannot
resolve (an unexpanded expression, a missing file, two disagreeing occurrences)
is indeterminate (DF-006). An occurrence may carry an `override` with
`override_rationale` and `override_review_trigger`.

For an action pin, `canonical` names the action instead of a manifest:

```yaml
      canonical:
        action:
          uses: actions/checkout
          path: .github/workflows/ci.yml
      reviewed:
        - sha: 0123456789abcdef0123456789abcdef01234567
          provenance: reviewed in the pinning change
```

## Adding a relationship

Add an entry to `platform-standards/canon/data/dependency-families.yaml` with
its `id`, `kind`, `members` (published package names), `relation`, `owner` and
`provenance`, then a scenario to `fixtures/generate.py` and a test to the Rego
suite. Record only relationships a repository has declared or documented; the
data carries no estate-wide version number.

## What the rule declines to judge

- Every `pyproject.toml` outside hidden and vendored trees is read. A
  standalone nested project uses the `uv.lock` beside it and the Dependabot
  entries for its own directory (an entry for the root does not cover it). A
  project that a root `[tool.uv.workspace]` lists as a member uses the root
  `uv.lock`, its entry for the member owns the edges its declarations carry, a
  lock left beside the member is stale and is not read, and the root's
  Dependabot entry covers it.
- Multi-ecosystem groups are read as coordination evidence: members that all
  join one group the file defines, with `patterns` that take each member,
  arrive as a single pull request. That records coordination but does not clear
  the family check (DF-001, DF-003) unless the entries' own narrow groups also
  agree; when they do not, Dependabot's selection is unverified and the family
  is DF-006. It never protects a tuple (DF-002), because it selects no
  compatible versions and proves no ABI compatibility. An entry that names an
  undefined group, or whose `patterns` miss the member, is left outside it.
  Dependabot builds one job per entry, and each declaration records every
  covering job that can reach it: a multi-ecosystem entry reaches a member
  through its `patterns` or an entry-level group, and each job's selected and
  narrow groups and ignore facts are judged separately. When reachability
  cannot be established, the facts stay indeterminate instead of absorbing the
  member.
- Only the identities and edges the lock records are read; no registry is
  contacted and no updater is run.
- A Python requirement's marker is matched to the target package's lock-edge
  markers by meaning within the lock's `requires-python`, because uv rewrites
  `python_version` tests over `python_full_version` and drops clauses the
  specifier implies. An unrelated package's marker never steers the choice, and
  a declaration that spans several locked identities stays indeterminate rather
  than selecting one fork.
- Whether a failure would follow from an unprotected relationship (runtime
  compatibility) is a matter for the consumer's canary, not this rule.

Regenerate the fixtures with `fixtures/generate.py`.
