# rust-build-defaults

Audits a Rust checkout against the estate's build standard: the parallel
`rustc` frontend and the `mold` linker as **defaults**, the `rustflags` sources
held equal so neither silently replaces the other, and the codegen backend.
LLVM is the standard backend; Cranelift is an allowed, unrecommended opt-in
until the review on 14 May 2027 (see
[ADR-0004](../../../../docs/adrs/adr-0004-cranelift-is-not-part-of-the-rust-build-standard.md)).
It also audits the builds that replace those defaults: where Cranelift is
configured, a coverage run or dev-profile release build selects LLVM, and a
gate build that assigns `RUSTFLAGS` restates the fast flags.

## The Cranelift policy

The `cranelift_policy` parameter holds the estate's stance as one value, so a
later review flips it rather than rewriting the rule:

| Value                | BD-004                                       | BD-006 | BD-005, BD-007, BD-008           |
| -------------------- | -------------------------------------------- | ------ | -------------------------------- |
| `optional` (default) | off: nothing is required, nothing is flagged | off    | active wherever Cranelift is set |
| `required`           | the backend or a recorded exception          | on     | active                           |
| `forbidden`          | any Cranelift selection is noncompliant      | off    | active                           |

Cranelift is disabled by commenting out its selection, not by deleting it. The
policy reads parsed TOML, so a commented-out `codegen-backend` is not a
selection. A per-package `codegen-backend = "llvm"` override beneath a
Cranelift opt-in is accepted under every value: it is support for a crate
Cranelift cannot compile (zmij needs `llvm.x86.sse2.pmulhu.w`,
rustc_codegen_cranelift#171). Under `optional` and `forbidden`, LLVM on the
`dev` profile is the standard too; only `required` still reports it, as before.
Clauses BD-004 and BD-006 below describe the `required` behaviour.

The sensor is a Conftest/Rego policy evaluated over a
`policy-input/rust-build-defaults` envelope built by
`concordat artefact rule run`. Facts come from TOML parsers, a Markdown heading
walk, the pinned `makeutil parse` report and a YAML decode of each workflow,
never from a textual search: `-Zthreads=8` in a comment is not a configured
flag, and a comment containing the word `channel` is not a pinned channel. Both
mistakes were made while surveying the estate for this rule, which is why the
fixtures include each of them.

## Why the configuration file first, and the Makefile after

The standard is a default because Cargo auto-discovers `.cargo/config.toml`, so
a bare `cargo build` gets it. That is also what makes the clause checkable: a
repository whose flags live behind a `make dev-fast` target has no such file,
and fails on the first two checks alone. BD-001 to BD-006 therefore read only
the files Cargo and rustup discover.

A default holds only where nothing replaces it, and two things do. An assigned
`RUSTFLAGS` replaces every `rustflags` source in the configuration, so a gate
recipe or CI step that assigns it without restating the fast flags turns the
standard off for that build. And `-Cinstrument-coverage` is LLVM-only, so a
coverage run that inherits a Cranelift default fails outright. BD-007 to BD-009
read the Makefile and workflows for those builds. A Makefile `makeutil` refuses
makes only those clauses indeterminate; the others still run. See
[ADR-003](../../../../docs/adrs/adr-0003-rust-build-defaults-reads-the-builds-that-replace-them.md).

## Checks

- **BD-001** (error): every `rustflags` source carries the parallel-frontend
  flag. Applies only where `rust-toolchain.toml` pins a nightly channel;
  `-Zthreads` is a nightly flag, so demanding it of a stable pin would break
  the build rather than accelerate it.
- **BD-002** (error): a target table that applies on Linux carries the linker
  flag, and no source that reaches beyond Linux names it. `mold` ships for
  Linux alone, so naming it unconditionally — or under `cfg(unix)`, which macOS
  builds also take — breaks the platforms it reaches. A target key this policy
  cannot place is `indeterminate`, and while any key is unplaced the policy
  will not conclude that the linker is configured nowhere: the unplaceable
  source might be the Linux table.
- **BD-003** (error): the sources are repeated, not merged. Cargo selects a
  single `rustflags` source rather than merging them — a matching `[target.*]`
  table replaces `[build] rustflags` outright — so a flag named in one source
  and not another vanishes on the platform the other one matches. The linker
  flag is governed by BD-002. Backend flags introduced by a target remain
  scoped to that target: Linux development backends need not reach Windows or
  macOS, nor disjoint Linux architectures. A backend flag in `[build]` is a
  global default and must be retained by every replacing target source. The
  private `policy/scoped_backends.rego` module owns that build-level backend
  check, composing the package's normalized source facts. It does not infer
  which targets must adopt a backend; BD-004's declared-route gap remains
  separate.
- **BD-004** (error): under `cranelift_policy = required`, the backend is the
  development-profile default, or the repository records an exception. Under
  `forbidden` it instead reports any selection of the `codegen_backend`
  parameter's backend, and no recorded exception can waive that refusal; under
  `optional` it reports nothing. Both states are accepted; a repository with
  neither is noncompliant. A package override beneath a profile is not the
  profile's default: Cargo applies it to the named package alone, leaving every
  other development build on the backend it had. An exception document the
  filesystem refused to read decides nothing, and is `indeterminate`.
- **BD-005** (error): a backend selection that Cargo cannot honour, or that the
  estate has not adopted, is noncompliant. A profile key without
  `[unstable] codegen-backend = true` is refused by Cargo; an `[unstable]` key
  under a non-nightly pin stops the file loading for every consumer. LLVM on a
  profile other than `dev` is not a third backend: it is the dedicated coverage
  profile BD-007 accepts, and is not reported. A per-package LLVM override is
  support for a crate Cranelift cannot compile and is never reported. LLVM on
  `dev` is reported only under `required`, where Cranelift is the estate
  backend; under `optional` and `forbidden` LLVM is the standard.
- **BD-006** (error): under `cranelift_policy = required`, the recorded
  exception is current. It is current while it names the pinned toolchain
  channel, or names a dated measurement (`nightly-YYYY-MM-DD` or
  `beta-YYYY-MM-DD`) taken within the last 90 days (`exception_window_days`),
  on any pin. Dependabot moves the pin daily, so an exception that had to name
  today's pin would go stale overnight; the window asks instead that a
  measurement is not old. The age is read against the date the audit ran
  (`evaluated_on` in the envelope), and a measurement dated after it does not
  count. Past the window, a line in the exception section saying what the pin
  is now, whether a measurement was taken on it, and the date any deferral runs
  to is a true statement of the recorded state and satisfies the clause. With
  no channel pinned and no recent measurement the finding is `indeterminate`.
- **BD-007** (error): where Cranelift is the development default (selected by
  the `dev` profile or by `rustflags`), every coverage path and every
  dev-profile release build selects LLVM. A coverage path is any Makefile
  recipe, on any target, that runs `cargo llvm-cov`, and any workflow step that
  runs it directly. A dev-profile release build is a `cargo build`,
  `cargo zigbuild` or `cross build` without `--release`, `-r` or `--profile`,
  in a workflow triggered by `release` or a tag push. A repository with no such
  path is not applicable.

  Root `Cargo.toml` profile selections are normalized at the envelope boundary
  by the existing `concordat.rules.cargo_config.codegen_backends(manifest, [])`
  helper and remain distinct from `.cargo/config.toml` selections. The envelope
  emits nonempty `cargo_manifest_backends` only for valid selections, and uses
  `cargo_manifest_backend_error` for a present but malformed relevant profile,
  package-override, or backend shape. The bounded `profile_backend_error` check
  does not diagnose every Cargo manifest error. For release-profile coverage, a
  direct root LLVM selection proves LLVM; root Cranelift is noncompliant.
  Package Cranelift, active unknown backend facts, or a relevant error leave
  the LLVM proof `indeterminate`; a package-level LLVM override does not prove
  the profile default. A relevant error also makes direct Whitaker isolation
  `indeterminate`. BD-007 and BD-008 consume these normalized facts, not raw
  TOML. BD-007 checks package overrides for the selected profile in both root
  `Cargo.toml` and `.cargo/config.toml`; profile-level LLVM alone cannot prove
  coverage if a relevant package override is unresolved or selects Cranelift.
- **BD-008** (error): a Makefile gate recipe that assigns `RUSTFLAGS` restates
  `-Zthreads=8` (on a nightly pin) and the `mold` linker flag (where the build
  targets Linux). A gate recipe is one in the static closure of `lint`, `test`,
  `typecheck` or `build` (the `gate_targets` parameter). The assignment may be
  a prefix on the recipe, a target-specific assignment, or a Makefile-wide one.
  Coverage recipes and release-profile builds are BD-007's and exempt. Direct
  installer-managed `whitaker` commands are also exempt: their toolchain must
  not inherit repository development flags. Cargo commands and wrappers such as
  Python test runners retain the flag requirement. Global or target-specific
  assignments are checked only where they reach a remaining gate recipe. Direct
  Whitaker routes require a statically known `RUSTFLAGS` boundary and reject
  parallel frontend, Cranelift and mold flags, including explicit encoded-flags
  and profile overrides. Missing or unresolved suite selections are
  indeterminate. Unknown wrappers and executable substitutions receive no
  exemption. A Makefile with no such assignment or suite route is not
  applicable. A route may sit behind `VAR=val` assignments and an `env` prefix
  carrying assignments and `-u NAME` removals, which recognize the route but
  are not isolation: with `RUSTFLAGS` unset Cargo still reads the
  configuration's rustflags, so the route must assign it. Any other `env`
  option leaves the command unrecognized, so it stays a gate build. A prefix
  holding a backslash is not read, and the route is then indeterminate. Cargo
  behind the same prefix is still a gate build. A profile-level Cranelift
  selection in the configuration is proved displaced only by an explicit
  `CARGO_PROFILE_<PROFILE>_CODEGEN_BACKEND=llvm` in the route's own prefix for
  each such profile; a missing override, or one for another profile, stays
  indeterminate, as does a package-override Cranelift selection, which no such
  variable displaces. This check measures explicit Make/configuration facts,
  not the caller's ambient environment; runtime and CI route qualification
  remains separate evidence.

  A note on the override variable: `CARGO_PROFILE_<PROFILE>_CODEGEN_BACKEND` is
  an unstable Cargo key. It takes effect only where unstable codegen backends
  are enabled, which `[unstable] codegen-backend = true` in the checkout's
  configuration does. A route that runs where that configuration is not read
  (after a `cd` out of the checkout) must also set
  `CARGO_UNSTABLE_CODEGEN_BACKEND=true`, as statelet's route does. The policy
  does not require the variable, because it cannot tell which configuration the
  route will read; it only requires the LLVM override to be written.

  `policy/isolated_whitaker.rego` privately owns this suite boundary within the
  package. It composes the existing Make reachability, assignment and flag
  facts; it is not a general shell or Make evaluator. The production policy
  directory loads it alongside the development-route clauses. Public `run_rule`
  tests cover both the exemption and contamination rejection. It consumes the
  normalized root-manifest facts at the envelope boundary and does not navigate
  raw TOML.
- **BD-009** (error): a workflow step that runs a cargo gate build directly
  (`build`, `check`, `clippy`, `doc`, `nextest` or `test`, the
  `gate_cargo_subcommands` parameter) with `RUSTFLAGS` set carries the same
  flags. `RUSTFLAGS` is set by the step's own line or `env:`, the job's or
  workflow's `env:`, or the toolchain action. shared-actions `setup-rust`
  exports its `rustflags` input, `-D warnings` by default, to every later step;
  `rustflags: ''` exports nothing, so the configuration applies.
- **BD-010** (error): a recorded exception is not substantiated. A repository
  that keeps the fast flags out of Cargo's auto-discovered configuration on
  purpose declares that in `.concordat`, as data:

  ```yaml
  language:
    rust:
      build_defaults:
        exceptions:
          - clauses: [BD-002, BD-004, BD-008]
            route: tools/dev-fast/config.toml
            adr: docs/adr-012-linux-dev-fast-routing.md
            rationale: Wheels build in containers that carry no mold.
            review_trigger: Revisit when the wheel images carry mold.
  ```

  A substantiated exception waives its clauses, which must be among
  `waivable_clauses` (BD-001, BD-002, BD-004, BD-008 and BD-009: the clauses
  that ask for the fast flags and the backend to be defaults). It is
  substantiated only while the `route` is a Cargo configuration whose every
  `rustflags` source carries the parallel frontend and one Linux-applicable
  source carries the linker, so the fast path itself still meets the standard;
  the `adr` file exists; and the `rationale` and `review_trigger` are not
  empty. Anything else is a BD-010 finding naming the unmet condition, and the
  clauses keep reporting. BD-003 and BD-005 to BD-007 check what a
  configuration says or what a build does, so no exception excuses them. The
  route can be a fragment that `cargo --config` selects explicitly; the rule
  reads it and does not run Cargo. A declaration the rule cannot read (a
  non-list, a missing field) is an operational failure, never a waiver.
- **CF-001** (error, indeterminate): `.cargo/config.toml` exists but could not
  be read, parsed, or used, so no clause that reads it can be decided. This
  includes a configuration Cargo itself refuses:
  `rustflags = ["-Zthreads=8", 42]` makes Cargo exit, and dropping the
  offending member to read the rest would pass a repository that cannot build
  at all.
- **TC-001** (error, indeterminate): `rust-toolchain.toml` exists but its
  channel could not be classified.
- **AP-001** (error, indeterminate): no `language.rust.surfaces` list was
  declared and the checkout has no root `Cargo.toml`.
- **Not applicable**: a checkout with no `.rs` source (outside hidden and
  vendored trees) has no Rust build to judge, however many `Cargo.toml` files
  it holds. The command boundary empties the surfaces and sets
  `applicability.rust_sources` to false, so no clause and not AP-001 is
  reported. `rust-makefile-baseline` and `rust-dev-build-footprint` read it the
  same way.
- **Not applicable (no governed surface)**: a checkout whose `.rs` files are
  strays (fixtures, test data) is not a Rust repository either. With no
  declared surface, no root `Cargo.toml` and no `Cargo.toml` that a Makefile or
  workflow builds (outside fixture, template, evidence and sample trees), the
  boundary sets `applicability.rust_sources` to false as above. A gated
  non-root manifest, such as a Python project's `rust_extension/Cargo.toml`,
  keeps the checkout in scope, and AP-001 asks for a declaration. See
  `rust_gating.py`.
- **EN-001** (error, indeterminate): the envelope has an unknown schema
  version or kind, or `cargo`/`cargo.surfaces` has an invalid shape.

## The codegen-backend clause

The estate standard is per repository. Cranelift is the development-profile
default in every repository whose own test suite passes under it. A repository
whose suite fails under it records the failing tests as an exception in its
developers' guide and refuses the backend key by contract, and re-measures on
the next toolchain bump. The rule accepts either state and fails a repository
that has neither.

A recorded exception is recognized as a section of a declared document whose
heading names the backend. The heading is structure and can be read reliably;
the prose beneath it cannot, so the policy does not attempt to verify which
tests are named. What it does check is currency: an exception that names the
pinned toolchain, or a dated measurement within the last 90 days, is current
even on an older pin, and one that names neither is stale.

### What the staleness finding does and does not claim

BD-006 reports that the recorded measurement neither names the pinned toolchain
nor falls inside the 90-day window. It does not claim that a fresh measurement
is owed, because whether one is depends on decisions the repository has
recorded elsewhere and this policy cannot read them. netsuke is the case that
made the distinction concrete: the backend is shelved there for six months by
an explicit ruling, with a dated reminder issue, so once the measurement ages
past the window the finding appears without obliging anyone to re-run a
forty-minute suite.

Either way the repository owes the same small thing, which is why the finding
is a finding and not a warning: a line in the exception section giving what the
pin is now, whether a measurement was taken on it, and the date any deferral
runs to. netsuke's deferral runs to 2027-03-21 and is tracked by an issue, so
the finding is cleared by writing those three facts down rather than by
re-running a forty-minute suite. A measurement still inside the window needs no
edit at all.

Clearing it therefore costs an edit, and the property it preserves is worth the
edit: the failure this clause exists to prevent is a guide that quietly
describes a toolchain the repository no longer pins.

A probe crate's unwind result is evidence about the backend, not a verdict on a
repository, so nothing here reads such a probe. netsuke's exception is the
worked example of the difference. It rested on a three-case probe until
2026-09-21, when its whole suite was measured under Cranelift on the pinned
`nightly-2026-08-23`: 6 of 3308 tests fail, three of them spawned-thread panics
that abort the process, and the LLVM control on the same commit passes all of
them. The measurement confirmed the exception, but the rule would have accepted
either outcome without changing, because it asks only that one of the two
states is recorded.

## Builds that replace the default (BD-007 to BD-009)

### Selecting LLVM for coverage

The estate's Cranelift repositories were surveyed on 2026-09-28. Every workflow
coverage step used shared-actions `generate-coverage`. Eight Makefile coverage
recipes ran `cargo llvm-cov` with no selection at all, and two selected LLVM:
statelet with an environment prefix, and thysalion through a variable. On the
pinned `nightly-2026-05-28`, a Cranelift development profile with
`-Cinstrument-coverage` fails with "`-Cinstrument-coverage` is LLVM specific
and not supported by Cranelift".

A coverage path selects LLVM in any of these ways:

- `CARGO_PROFILE_DEV_CODEGEN_BACKEND=llvm`, as a prefix on the command, a
  Makefile-wide `export`, a target-specific assignment on the recipe's target,
  or a single-valued variable that resolves to `llvm`. In a workflow it may
  also come from the step's, job's or workflow's `env:`. Where the `test`
  profile selects Cranelift too, `CARGO_PROFILE_TEST_CODEGEN_BACKEND=llvm` is
  needed as well.
- `-Zcodegen-backend=llvm` in the command's `RUSTFLAGS`. Cargo passes the
  profile's `-Z codegen-backend=cranelift` first and `RUSTFLAGS` after it, and
  rustc takes the last; a probe on the pinned nightly confirmed it.
- `--profile P`, where `P` selects `codegen-backend = "llvm"` in the
  configuration or `Cargo.toml`. `--release` counts too, unless the release
  profile selects Cranelift. A same-profile backend in Cargo configuration
  overrides the root manifest's backend; a different configured profile does
  not displace it. A known same-profile configuration backend also supersedes
  an unknown root profile string. Active unknown backends, malformed root
  facts, and non-LLVM package overrides still prevent a wholly LLVM proof.
- Where only `rustflags` select Cranelift, any assigned `RUSTFLAGS` that does
  not name Cranelift again, because it replaces the source that did.

`cargo --config profile.dev.codegen-backend=...` is not accepted:
shared-actions dropped that form because `cargo llvm-cov`'s child cargo does
not inherit it.

A shared-actions `generate-coverage` step selects LLVM itself. Since v1.3.13
(2026-04-16) the action detects Cranelift in `.cargo/config.toml` or
`Cargo.toml`. It clears any inherited backend variables, then sets both profile
backends to `llvm`, so an override on the step would be ignored. The rule
accepts the step as it stands. It runs offline, so it cannot prove a pinned SHA
is at or after v1.3.13; the estate's pins all are.

A reference the policy cannot substitute (a variable with conditional or
several assignments) and a workflow value holding `${{ }}` make the verdict
`indeterminate` when they could hold the selection.

### Release builds

A release build is out of BD-007's scope when it builds the release profile,
whatever its `RUSTFLAGS`: `cargo build --release`,
`cross +stable build --release`, `--profile`, and shared-actions
`rust-build-release`, which passes `--release` itself. The Makefile `release`
target is out of scope too. The estate builds it through a pattern rule,
`target/%/$(TARGET):`, whose recipe passes
`$(if $(findstring release,$(@)),--release)`, and a static reading can neither
follow a pattern rule nor evaluate `$@`.

### Whitaker routes that follow other commands

An installer-managed Whitaker is recognized when its command starts a segment
of the recipe line, and the segments of `a && b; c || d | e` are read one by
one, so `cd .. && unset X && RUSTFLAGS="" whitaker --all` has an isolated
Whitaker as its last segment. (Until 0.3.0 the second ampersand of `&&` stayed
on the segment it introduced, so no command after `&&` matched.)

A Cranelift profile in the checkout's `.cargo/config.toml` leaves the isolation
unproved, because a `RUSTFLAGS` assignment does not displace a profile backend.
A route that first changes into the parent of the checkout (`cd ..`,
`cd "$(dir $(CURDIR))"` or `cd "$(CURDIR)/.."`) never discovers that file, so a
backend it selects does not reach Whitaker; cabochon keeps its Whitaker
toolchain away from nightly-only configuration this way. The working directory
is tracked in order, as a depth relative to the checkout: a `cd` into a
subdirectory does not count, and neither does `cd crates && cd ..`, since Cargo
finds the file from the checkout; a `cd` the policy does not understand (an
absolute path, `../sibling`) resets the depth to the checkout. A Cranelift
selection in the root `Cargo.toml` still counts, because `--manifest-path`
reads it wherever the route runs.

### Restating the fast flags

An assigned `RUSTFLAGS` value is read as everything it could expand to: its own
text, and every assignment of every variable it reaches. The estate template
assigns `RUST_FLAGS` twice (`?=`, then `:=` prepending `-D warnings`), and
netsuke puts the linker flag behind
`$(if $(filter Linux,$(BUILD_HOST_OS)), $(STANDARD_MOLD_FLAG))`. Both are read
without evaluating Make. The reading over-approximates on purpose: a flag named
under a condition or in one branch counts as restated. The rule proves the
flags are carried; BD-002 governs where the linker applies. Flags are compared
normalized, so `-C link-arg=...` and `-Z threads=8` count. A shell expansion
such as `${RUSTFLAGS:+$RUSTFLAGS }` and a Make function joined onto a flag both
end a token.

In a workflow, the linker flag is demanded only where the job's `runs-on` names
a literal Linux runner (`ubuntu-*`, `ubicloud-*`, or a `linux` label). An
expression such as `${{ matrix.os }}` proves nothing, so it is not demanded
there. `-Zthreads=8` is not demanded of a step that runs a non-nightly
toolchain, through `cargo +stable` or setup-rust's `toolchain` input.

## Spellings the rule accepts

Cargo reads `rustflags` as an array or as one space-separated string, and reads
`-C` and its value as either one token or two. The estate writes the same
linker flag three of those ways today. The policy compares normalized flags, so
all three are the same flag, and a target table keyed on an explicit Linux
triple satisfies the Linux condition exactly as a `cfg(target_os = "linux")`
key does.

Target keys are placed, not pattern-matched. A key is read as a target triple
only when it has three or four components and each is a bare identifier, and it
is placed only when exactly one of those components names an operating system
this reader knows. So `x86_64-unknown-linux-gnu` applies only on Linux,
`aarch64-apple-darwin` applies elsewhere, and `wasm32-unknown-unknown` is
placed through its architecture because it names no operating system at all. A
custom JSON target is a path rather than a triple and is left unplaced, even
when it is named after the triple it derives from; so is `i686-linux-android`,
because which component is the operating system and which the environment is
not decidable from a three-part name.

Among `cfg` expressions, `cfg(target_os = "linux")` applies only on Linux and
`cfg(unix)` applies on Linux and beyond it. Anything this reader will not
evaluate — a negation, a disjunction, a `target_env` predicate — is left
unplaced, because `cfg(not(target_os = "linux"))` contains the Linux predicate
while applying everywhere except Linux, and a substring test reads it exactly
backwards.

## Verdicts

Findings carry a three-valued `verdict`:

- `noncompliant` — the policy proved a violation.
- `indeterminate` — the policy could not prove compliance and fails closed.
  Triggers: an unparsable configuration or toolchain file, a target key that
  cannot be placed on or off Linux, an unreadable exception document, and a
  recorded exception with no pinned channel to measure it against. For BD-007
  to BD-009, also a Makefile `makeutil` refused or recovered from, an
  `include`, a computed `$(MAKE) $(VAR)` or `-C`/`-f` delegation from a gate
  target, and a selection or `RUSTFLAGS` value that cannot be read.

A repository is `compliant` only when the finding set is empty.

## Known limitations

BD-004 proves that a development backend selection or recorded repository
exception exists. It does not prove qualification for every supported target:
the envelope carries target selectors and Linux placement, but no declared
backend-support scope or target-scoped exception evidence. Target-local backend
flags are therefore not proof that all supported development routes use that
backend. Consumers must independently verify their adopted routes; a missing
backend on another supported route remains an audit gap requiring policy-owner
resolution, not an approved exception.

A `makeutil` parse that recovered from a construct it does not understand is
`indeterminate` for BD-007 and BD-008, even where the Makefile is valid. Run
the release concordat's CI pins: makeutil 0.1.0 reports valid Makefiles as
recovered, including any `unexport` directive
([makeutil#25](https://github.com/leynos/makeutil/issues/25)), which 0.1.1
fixed.

BD-009 covers steps that run cargo directly. A `make` step whose recipe assigns
no `RUSTFLAGS` still inherits the toolchain action's export, and neither clause
reports it. A `RUSTFLAGS` a step writes to `$GITHUB_ENV` is not read either.

The linker clause assumes the repository builds for Linux. A repository that
builds for no platform the linker ships on would be reported noncompliant; the
`linker_platforms` parameter exists to make that clause inapplicable, but
per-repository parameter overrides are not yet wired, so today the parameter
can only be changed in this manifest. No such repository exists in the estate.

## Layout

- `rule.yaml` — package manifest (sensor, its declared
  `input: policy-input/rust-build-defaults`, parameters, defaults).
- `policy/` — the Rego policy and its tests: `rust_build_defaults.rego` holds
  BD-001 to BD-006, `build_paths_make.rego` the Makefile half of BD-007 and
  BD-008, and `build_paths_workflows.rego` the workflow half of BD-007 and
  BD-009.
- `fixtures/repos/` — one miniature checkout per behaviour.
- `fixtures/envelopes/` — generated `policy-input/rust-build-defaults`
  envelopes.
- `fixtures/data.json` — the envelope bundle consumed by
  `conftest verify --data`.
- `fixtures/generate.py` — regenerates the envelopes by running the production
  envelope builder over each fixture checkout; rerun it whenever a fixture or
  the builder changes.

## Validation

From the repository root:

```shell
conftest verify \
  --policy platform-standards/canon/lint-rules/rust-build-defaults/policy \
  --data platform-standards/canon/lint-rules/rust-build-defaults/fixtures/data.json
```

Against a real checkout:

```shell
concordat artefact rule run rust-build-defaults --repo /path/to/checkout
```
