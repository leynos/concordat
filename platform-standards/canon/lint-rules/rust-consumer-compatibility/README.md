# rust-consumer-compatibility

A new consumer of a Rust library does not inherit its lockfile. These clauses
check that each publicly distributed library is built the way such a consumer
would build it. Only FC-001, the declaration, is judged so far. Every finding
is advisory while the family is piloted.

## FC-001

A library is public when its manifest carries
`[package.metadata.df12.consumer]` or its `publish` names a registry. The rule
reports:

- a library that leaves `publish` unset and has no table: say which it is, with
  `publish = false` or a table;
- a public library with no table, or no `rust-version`;
- a table beside `publish = false`;
- an internal feature without a reason;
- a name in `internal-features` or a feature set that is not a feature;
- a feature that is both internal and in a feature set;
- a feature that reaches an optional dependency and is neither built nor
  internal;
- an unknown key in the table, `feature-sets` or `internal-features`, so that a
  misspelt key cannot silently narrow the check.

A feature is built when `default` or a feature set enables it, directly or
through another feature. Naming a feature internal does not cover what it
enables. A weak `x?/feature` enables nothing by itself.

A feature left out with a reason is not a finding. It is listed in the
envelope, under `crates[].features.exclusions`.

The rule reads manifests only and never runs Cargo. It walks the members of
every governed Cargo surface, path dependencies included, so `.concordat` need
not list them. A member manifest that cannot be read is indeterminate. A
library is a package with a `[lib]` table, or a `src/lib.rs` unless the package
sets `autolib = false`; binary-only packages make no library promise.

## The table

```toml
[package.metadata.df12.consumer]
canary = "consumer/canary.rs"
no-default-features = true
internal-features = [{ name = "loom-tests", reason = "test-only model checking" }]

[[package.metadata.df12.consumer.feature-sets]]
name = "diesel"
features = ["diesel-support"]
```

The consumer check, which is not yet available, will validate the rest of the
table, such as the canary. This rule does not.

A crate that leaves `publish` unset and is already on crates.io, such as
`whitaker-common`, is still told to "say which": the rule reads the manifest,
not the registry. Its `rust-version` is judged only once it has a table.

## Third-party and sample crates

A member under `vendor/`, `third_party/`, `patches/`, `fixtures/`, `examples/`
or `templates/` is not judged: the repository does not publish it.

## Exceptions

One entry per package and clause, in `.concordat`:

```yaml
language:
  rust:
    consumer:
      exceptions:
        - package: example
          clause: FC-001
          reason: Why the package cannot meet the clause yet.
          issue: https://github.com/leynos/example/issues/1
          review_by: 2027-03-01
```

An entry with a missing field, a clause this rule does not have or a package
the repository does not hold is reported and waives nothing. So is an entry
whose review date has passed; the date itself is the last day it holds.
