# nested-cargo-cold-build

Audits the nested builds a repository's own tests start inside their timed
bodies. The audit is read-only. It evaluates a
`policy-input/nested-cargo-cold-build` envelope built by
`concordat artefact rule run`; it never runs Cargo, and it never reads the
network.

## Why

A timed test that compiles pays for whatever the target directory does not
already hold. When nothing has filled it, the test body compiles every
dependency inside its own deadline and times out although its assertion is
sound. That failure is hard to diagnose: the timeout names the test, not the
cold build, so the person or agent reading it tends to raise the limit, and the
next cold run hits the new one.

leynos/rstest-bdd hit this three times (issue
<https://github.com/leynos/rstest-bdd/issues/910>): `cargo-bdd`'s CLI smoke
test at 180 s, the trybuild suite at 20 minutes and the feature-rebuild test at
300 s. None of them built into a temporary directory. Each built into a shared
or crate-local target that the timed body was the first to fill. The fix
(<https://github.com/leynos/rstest-bdd/pull/916>) prepares the artefacts in a
named test outside the timed body, stamps them, and makes the timed test refuse
to run when the stamp is missing or stale. leynos/ortho-config
(<https://github.com/leynos/ortho-config/issues/611>) had the other defect: a
target directory named after each scenario's temporary directory, so no run
could reuse another's build and eleven of fifteen trees held the identical cold
build.

The rule asks for the fix up front rather than detecting a cold build after the
fact, which a text scan cannot do. It ships at `warning` severity so the estate
can be surveyed first; promotion to `error` is the one-line parameter change
recorded in `docs/roadmap.md` (DF12-109).

## Checks

- **NC-009** (severity from the `severity` parameter, `warning` by default): a
  command in test scope that compiles, or may, builds into a private target
  directory. The finding is reported at the file and line of the command.
- **NC-010** (same severity): a test source compiles in a timed test, and the
  repository declares no preparation outside it. The finding is reported once
  per file, at its first compile, and names every kind of build the file starts
  (`cargo`, `trybuild`, `macrotest`, `helper`). The message says what to do and
  links two examples. When the Makefile's `test` target runs a command whose
  word is a Make reference the reader cannot resolve, that command may be what
  prepares the build, so the file is reported as indeterminate (EN-001)
  instead: no visible preparation is then unknown, not a fact.
- **NC-010 per pass** (same severity, except the in-suite warning below): a
  test pass of the Makefile's `test` target that no preparation of its own
  flags precedes, in a repository whose preparation is declared in the Makefile
  or in the suite. The finding is reported at the Makefile line of the pass.
- **EN-001** (same severity, indeterminate): a command that compiles sets its
  target directory from a value the reader cannot follow; a `cargo` command
  with an unseen subcommand has no declared preparation and no compile beside
  it in its crate; or the envelope carries a problem fact (a source the reader
  could not decode).
- **EN-001** (always `error`, indeterminate): the input is not a schema-1
  `policy-input/nested-cargo-cold-build` envelope, a fact carries a target
  state this policy does not know, or a fact is missing a field its finding
  needs. This says the rule could not run, not that the repository is unsafe,
  so the `severity` parameter cannot turn it off.

- **NC-010, the prepared folder left** (same severity, indeterminate): in a
  crate that declares a preparation gate or preparation test, a test takes
  `CARGO_TARGET_DIR` away from a child process (`env_remove`, `remove_var`, or
  a filter that drops the variable), in its own body or a function of the same
  file, runs a child, and calls no gate. The child may be a tool that builds, as
  `cargo-bdd` is in <https://github.com/leynos/rstest-bdd/issues/1072>. A
  child that only asks `cargo metadata`, and a re-run of the test binary, are
  not reported.
- **NC-015** (always `warning`): a test target runs a compiling `cargo` command
  and fixes a wall-clock limit of its own, so the limit also counts the wait
  for a compile slot (<https://github.com/leynos/rstest-bdd/issues/1087>). A
  preparation module is not reported. Nor is a target that declares a
  preparation gate or test and does nothing to make Cargo compile again (moving
  a source time, `cargo clean`, a fresh `tempdir_in` directory). The remedy is
  to move the compile into preparation, or to observe the result without
  compiling.

The skip is decided per test target: the gate call or preparation test must be
in the target that compiles. A gate elsewhere in the crate covers nothing. The
reader cannot tell which builds a preparation makes, so a compile that the
target's preparation leaves out is not reported. rstest-bdd's `prelude_fixture`
is one: its preparation skips the compile-fail fixture, whose own targets are
then compiled inside the limit.

Reading text has further limits, accepted because NC-015 only ever warns:

- the folder is read as taken only when it is named (`env_remove`,
  `remove_var` or a filter): `env_clear` also wraps children that build
  nothing, as rstest-bdd's `baseline_output` tests do, and a
  `.env("CARGO_TARGET_DIR", ..)` override may name the prepared folder;
- functions are matched by name within one file, so two inline modules that
  define the same name are read as one function;
- a test target is taken from the path (`tests/<stem>`), not from its `mod`
  imports, so a module shared from `tests/common` is judged on its own;
- `cargo metadata` or `current_exe` anywhere in a function excuses every child
  that function runs; and
- another program's argument is discounted only when its command is built with
  a literal name in the same statement.

Both are text readers. They match the limit and the command per test target,
and follow calls within one file only.

## What counts as a private target (NC-009)

The reader replays the calls a test makes on one command. Within one source of
the target, the last write wins, as the NC-007 reader does for
`CARGO_NET_OFFLINE`. Across sources, precedence decides and write order does
not: cargo takes the target from `--target-dir`, then `CARGO_TARGET_DIR`, then
`CARGO_BUILD_TARGET_DIR` (cargo reads the last as `build.target-dir`), then the
workspace default. Words after `--` belong to the program cargo runs and are
not read. The reading is one of five states:

- `private`: the value derives from `tempfile::tempdir()`, `TempDir`,
  `tempdir_in`, `mkdtemp` or a `NamedTempFile`, or from a `uuid`, `SystemTime`,
  `process::id()` or a random source. A name bound to one of those in the same
  function counts, followed through three levels of `let` bindings; a `TempDir`
  parameter counts. The same applies when the command's working directory is
  temporary, the command passes no `--manifest-path` (which moves the default
  target to that workspace), and the command can inherit no target: an
  `env_clear()`, or an `env_remove` of **both** `CARGO_TARGET_DIR` and
  `CARGO_BUILD_TARGET_DIR`, with no target set afterwards and no environment
  call the reader cannot read.
- `unknown`: a target is set from a value the reader cannot follow, such as the
  result of a function in another file; it was set before a call the reader
  cannot see through; only `CARGO_BUILD_TARGET_DIR` is set while an inherited
  `CARGO_TARGET_DIR` may take precedence (cargo reads that one first); or an
  environment call the reader cannot read (`.envs(extra)`, `.env(key, value)`)
  may have set a target. This is reported as indeterminate, never as a pass and
  never as a private target. An argument call the reader cannot see (one made
  on only some paths, or handed to another function) may carry `--target-dir`,
  so it leaves the target unknown too, and no `env_clear()` or later variable
  settles it, because `--target-dir` beats every variable. An element of its
  source the reader cannot read is taken as a value only when an option that
  consumes one precedes it (`"--out-dir", path`, `"--manifest-path", path`: an
  option the reader knows takes a value, and not one given its value inline as
  `--out-dir=x`); anywhere else (`[flag, path]`, `["--release", flag]`,
  `["--timings", flag]`, an option the reader has not heard of, `.args(extra)`,
  a handoff) it may be the flag. A `--` that already sent the rest of the line
  to the program cargo runs ends the question. An option spelled out before a
  conditional argument call is not relied on either: the call's own argument
  may already have been the value the option was waiting for, so a later
  unreadable word is taken as the flag rather than as that value. A helper's
  own parameter, including every name a destructuring pattern binds, is unknown
  in the same way: it holds what the caller passed, and an unrelated binding of
  the same name in the caller is never read in its place.
- `dedicated`: a fixed `target/...` directory inside the crate
  (`CARGO_MANIFEST_DIR` joined with `"target/..."`), or a fixed path under the
  system temporary directory (`env::temp_dir().join("scenario")`). It persists
  between runs, so it is warm the second time; whether the first time is paid
  for is NC-010's question, not NC-009's. The system temporary directory is
  shared by every run, so only a unique name inside it is private.
- `shared`: the value reads `CARGO_TARGET_DIR`, `cargo metadata`'s
  `target_directory`, or joins a relative path out of the crate to the workspace
  `target`.
- `inherited`: nothing the command does picks a target, so it builds where its
  parent builds.

`env_remove("CARGO_TARGET_DIR")` alone does not make a command private. It
leaves `CARGO_BUILD_TARGET_DIR` free to name a shared directory, as the review
of whitaker's RFC 0006 observed
(<https://github.com/leynos/whitaker/pull/505#discussion_r4349239940>), so the
reader needs both removals or an `env_clear()`. An `env_clear()` followed by a
write to a target variable reads the write, because that is what the harness in
rstest-bdd does after clearing the environment.

A command that starts a program other than `cargo` is read too, when its chain
sets `CARGO_TARGET_DIR`, `CARGO_BUILD_TARGET_DIR` or `--target-dir`: a test
that runs `cargo-orthohelp` with a target in its environment builds through
that program's own cargo, and the target it passes is the one that matters.
Such a command compiles as far as the reader can tell (`unknown`), so it is
judged.

A command that compiles nothing (`cargo metadata`, `cargo config get`,
`cargo fetch`, `cargo package --list`) is not judged, whatever target it names.

## What counts as prepared (NC-010)

NC-010 does not try to prove a build is cold: a text scan cannot know what an
earlier step left in a target directory. It asks that a test which compiles
declares where the compile work is paid for. A source that compiles in a timed
test is one of:

- a `cargo` command whose arguments start a compile (`build`, `check`, `test`,
  `run`, `package`, `clippy`, `doc`, `rustc`, `install`, `publish`, `bench`,
  `miri`, `nextest`, `llvm-cov`, `rustdoc`). `package --list` and any command
  carrying `--unit-graph` compile nothing and are not builds. A command whose
  subcommand the reader cannot see (`cargo(args)`, `.args(subcommand)`) is a
  build only in a crate that visibly compiles elsewhere through one of the
  other routes here; anywhere else it is reported as indeterminate, because the
  arguments are as likely `metadata` as `build`;
- a `trybuild::TestCases` reference, or a `macrotest::expand*` call. Both build
  in a directory of their own under the target (`<target>/tests/trybuild`,
  `<target>/tests/macrotest`) that the outer build never warms, so each is a
  nested build wherever the outer one runs;
- a call, in a file under a test directory, to a function listed in the
  `compiling_calls` parameter. A harness that builds a binary on the caller's
  behalf hides the `Command` from the reader, so the repository names the
  function.

The compile is *prepared* when any one of these holds:

1. **A nextest setup script.** A `[scripts.setup.<name>]` table the file defines
   is run by a `[[profile.<p>.scripts]]` rule whose `filter` is `all()` or
   names the test binary or the crate's package. Nextest runs it before the
   tests it covers, so the build is paid for outside any test's deadline. Only
   `all()` and a union (`|`, `+`, `or`) of `binary(..)`, `binary_id(..)` and
   `package(..)` selectors are evaluated, each against its own kind of name: a
   `binary(..)` or `binary_id(..)` selector against the test binary's name and a
   `package(..)` selector against the crate's package name, so `package(=ui)`
   does not cover a binary called `ui` in package `app`. A matcher is evaluated
   as nextest reads it (`=text` equal, `~text` contains, `/regex/`, `#glob`,
   and plain text a glob), not searched for the name, so
   `package(/^app[0-9]+$/)` does not cover package `app`. A `binary_id` is the
   package and binary joined by `::` (`app::ui` for `app/tests/ui.rs`), so
   `binary_id(=ui)` names package `ui`'s library, not that binary. A filter
   that negates (`not binary(ui)`), subtracts (`all() - binary(ui)`), intersects
   (`binary(ui) & test(=one)`) or uses another predicate names a binary
   without selecting all of it, so it never counts as coverage and the reader
   reports it as indeterminate. So does a glob using braces or backslash
   escapes, which nextest reads with `globset` and the reader does not (a
   regular expression or an `=` or `~` matcher may hold both). Only a rule in
   the `default` profile counts, because every profile inherits it and a plain
   `cargo nextest run` selects it: a rule under `profile.ci` runs only under
   `--profile ci`, and a rule with a `platform` restriction may not run on the
   platform under test, so each is reported and neither counts. The
   configuration is read only when its path resolves inside the checkout; a
   symlink (to the file or to a directory above it) that leaves it is reported
   and not followed. A support file that is not a test binary of its own
   (`tests/common/cargo.rs`, `tests/support/mod.rs`) is covered when every test
   binary that reaches it through `mod` or `#[path]`, directly or through other
   support files, is covered. A file that no target reaches, or that a library
   or an uncovered binary also reaches, is not: the script would not run before
   every test that pays for the build.
2. **A named preparation test in the same crate.** A test function (carrying
   `#[test]`, `#[rstest]`, `#[test_case]` or a `::test` attribute) whose name
   matches a pattern in `preparation_gates.tests`. An ordinary function of the
   same name is not a test and prepares nothing. The test compiles what the
   timed tests would otherwise compile, and the nextest configuration gives it
   a budget of its own, first in file order, in the same serial test group.
3. **A preparation gate called in the same crate.** A call to a function in
   `preparation_gates.functions`: a function that fails the timed test, naming
   the preparing command, when the artefacts are missing or stale.

4. **A Makefile preparation.** The Makefile's `test` target compiles before it
   tests, so every nested build the checkout starts has been paid for outside
   the timed run. That holds when a prerequisite of `test`, an earlier recipe
   line, or an earlier command on the test line joined by `&&` runs a cargo
   command that compiles without running the tests (`build`, `bench`,
   `test --no-run`, `nextest run --no-run`, `nextest archive`; `check` and
   `clippy` leave only metadata, so they do not warm a build), directly or
   through a target it names (`$(MAKE) prepare-nested-builds`). The compile
   must stop the target when it fails: an ignored-error line (`-cargo build`), a
   `;` or `||` join, a command inside an `if` and a build that comes after the
   test command prepare nothing, and a Makefile that declares `.ONESHELL` or
   `.IGNORE`, or assigns `MAKEFLAGS`, is not read. A build after `||` runs only
   when the command before it failed, so it prepares nothing either. A target
   that runs tests before it builds is not a preparation, and `make -C`, `-f`
   and `-n` goals are not followed: another directory's or Makefile's targets
   are not this one's, and a dry run builds nothing. Make does not order
   sibling prerequisites (`make -j` runs them together), so
   `test: run-tests prepare` proves nothing for `run-tests`, while
   `test: prepare` with the tests in the recipe, or `run-tests: prepare`, does.
   A line that picks `nextest run` or `test` by probing the machine is read in
   both branches, and the preparation must hold in each. The reader fails
   closed: it counts a line only in the forms described here, exactly.
   `make -t`, `-q` and `-i`, a group of goals on one make line, a `VAR=value`
   override on it, a goal the shell computes, prerequisites that read in
   alternative ways or that the expansion could not resolve, a prerequisite or
   earlier `make` goal that may run tests without preparing for them, and a
   preparation target not declared `.PHONY` in every reading (a file of that
   name makes Make skip it), and a target with several rules or a conditional
   rule (Make combines the first and the second may not be the active one) are
   not preparation. The preparation must build with the same features and
   profile as the tests, or it fills a different directory (it can even
   overwrite the binaries the tests use). The rule cannot check that, and the
   repository's own review must.

The defaults for 2 and 3 are the names rstest-bdd chose
(`nested_fixture_preparation$`; `ensure_prepared`, `ensure_prepared_with`,
`ensure_prepared_with_probe`, `prepare_now`, `prepare_now_with_probe`). They
are one example of a general convention, not a special case: a repository that
prepares under other names lists them in the two parameters instead of taking
an exemption. A preparation test and a gate are matched to a source by crate
(the nearest `Cargo.toml` at or above it), not file by file, because one
crate's preparation test commonly stamps several test binaries.

The rule does not check that the preparation is correct, only that it exists.
Whether the preparation test sits in the right serial group, and whether a
timeout is long enough, are NC-004 and NC-005's business
(`nested-cargo-nextest`).

## What counts as prepared for each pass (NC-010)

The checks above ask that a preparation exists. rstest-bdd showed that is not
enough: its Makefile prepared the first `make test` pass (`--all-features`) and
ran a second pass with `--no-default-features`, which builds a different
feature graph, so the second pass compiled cold inside its timed tests and
timed out. A preparation warms a pass only when both build the same thing.

For every repository whose preparation is declared in the Makefile, a named
in-suite test or a gate (a repository whose every build a nextest setup script
covers is left to the script, which nextest runs before each nextest pass; a
plain `cargo test` pass never runs it, so each pass records its runner and a
`cargo test` pass that only a script prepares is reported), the reader walks the
`test` target in Make's order and judges each *pass*: an unfiltered
`cargo nextest run`, `cargo-nextest nextest run` or `cargo test`.

- **Signature.** A pass and a preparation are the same build when their package
  selection (`-p`, `--workspace`, `--exclude`, `--manifest-path`), features
  (`--features`, `-F`, `--all-features`, `--no-default-features`), `--target`,
  cargo profile (`--release`, `--profile` for `cargo test`, `--cargo-profile`
  for nextest) and build-affecting environment (`RUSTFLAGS` and its variants,
  `CARGO_TARGET_DIR`, `RUSTUP_TOOLCHAIN`, `CARGO_PROFILE_*`) are equal after
  Make's variable expansion. Nextest-only options (`-E`, `--profile`, `-j`),
  the order of features and `--locked` are not part of it. A Make reference the
  expansion left, and an option the reader does not know, are kept as opaque
  words: the same words on both sides leave the commands equal, and a pass
  whose signature holds any and matches nothing is indeterminate, never
  unprepared.
- **Preparation.** An earlier command, certain to have run first (the same
  conditions as the Makefile preparation above: not in a conditional, not after
  `||` or `;`, not on an ignored-error line, in a `.PHONY` target), with an
  equal signature, that is either *compile-only* (`--no-run`, `build`, `bench`,
  `nextest archive`) or a *filtered real run* (`-E`, `--filterset`, `--test` or
  a test name, as in rstest-bdd's `-E 'test(/nested_fixture_preparation$/)'`).
  A filtered run is read as preparation and never judged as a pass, because the
  reader cannot know which tests its filter leaves. A run that selects only
  `--lib`, `--doc`, `--bin`, `--example` or `--bench` compiles what it runs and
  never reaches the integration tests that hold the nested builds, so it counts
  as a compile, not as a real run. A run limited to `--test NAME` warms only
  the nested builds that test binary compiles: the pass records the names, each
  build records the `tests/<name>.rs` binaries whose module tree reaches its
  file (a support module several binaries import is covered by a run of any of
  them), and a trybuild or macrotest build only other binaries compile is
  reported as still cold. A build nothing was seen reaching is reported as
  `EN-001`, neither warmed nor cold. A run limited by a filter expression or a
  test name rules no file out. An outside run of an in-suite preparation test
  counts for the pass whose flags it carried and for no other. A help request
  (`--help`, `-h`) builds nothing and prepares nothing.
- **Order.** Make orders a rule's prerequisites before its recipe and does not
  order sibling prerequisites, so a pass inside one prerequisite sees only what
  ran before the rule. `$(MAKE) goal [VAR=value]` is followed with the override
  in force, which is how one parametrized preparation target prepares each pass
  (rstest-bdd's `prepare-nested-fixtures PREPARE_FLAGS=...`). An
  `if probe; then A; else B; fi` that picks the runner prepares when both
  branches prepare the same signature; a preparation in one branch only does
  not.
- **`--no-run` alone does not warm trybuild.** `trybuild` and `macrotest` build
  in a directory of their own under the target (`<target>/tests/trybuild`,
  `<target>/tests/macrotest`), which a compile of the outer crate never fills:
  a whitaker contract took 58 s after `--no-run` and 2 s on the next run, and
  the thysalion, ddlint and peregrine-web equivalents 291 s to 1.9 s, 123 s to
  21 s and 79 s to 5.6 s. So when the repository has a trybuild or macrotest
  build, a pass prepared only by a compile is reported; run the nested-build
  tests for real before the timed pass with the same flags, as whitaker's
  `make warm-test-builds` does.

Findings, all `NC-010` unless stated, reported at the pass's Makefile line:

- the pass has no preparation of its own signature although other
  preparations ran before it (the rstest-bdd shape), at the configured severity;
- the pass has only a compile of its signature and the repository has a
  trybuild or macrotest build, at the configured severity;
- the pass has no preparation at all and the only declaration is a named test
  or gate inside the suite, which runs under the harness's own timeout. This is
  always a `warning`, whatever `severity` says;
- `EN-001` when the reader cannot tell: an unresolved signature, a command word
  the expansion left, a target with several or conditional rules, or a Makefile
  the reader does not follow (`.ONESHELL`, an include).

`RUSTFLAGS` is compared as its words in order, and `RUSTFLAGS` in the
environment differs from `CARGO_BUILD_RUSTFLAGS`: they are separate signatures
even when they resolve to the same words, because cargo reads them with
different precedence. The check reads only the Makefile's `test` target. A
repository whose test target lives in a Netsukefile is out of scope, not clean
(the reader does not parse it; see
`docs/rfcs/rfc-0004-netsukefile-support.md`), and a CI step that runs cargo
directly, bypassing `make test`, is not read either (no finding yet).

`--target-dir`, `--config`, `-Z`, `-C` and a `+toolchain` selector are part of
the signature, with their values, because each changes where or how cargo
builds. An unresolved Make reference as an option's value stays in the
signature beside its option.

The limits are stated, not guessed at: the target selectors `--tests` and
`--all-targets` are not compared, and neither are Makefile-level `export`s or
target-specific variables that give two targets different `RUSTFLAGS`; a
command the reader cannot lex, or whose test run hides behind a `make -C`, is
not a pass. The workflows' test commands are not read, only the Makefile's
`test` target.

## What counts

- **Test scope** is the one `nested-cargo-offline-tests` reads: `tests` and
  `test_support` directories, whole-file test modules, `#[cfg(test)]` modules
  and the files they declare. Fixture package sources are excluded: they are
  input to a nested build, not the code that starts one.
- **Each process is judged by what the command carried when it started**, and a
  helper that returns a `Command` is read at its call sites, exactly as NC-007
  reads them. A run that adds an argument the reader cannot read is kept as its
  own fact even when its offline state matches an earlier run, because the
  unreadable word may select a different target. So is a run that adds a literal
  `--target-dir` or `--manifest-path`, each of which moves where cargo builds,
  or that supplies a `--target-dir` the run before left waiting: that word is
  the flag's value, not a harmless addition. A command a helper builds whose
  call sites live in another file is read at its definition and its subcommand
  is `unknown`.
- **Names resolve inside one function.** A target value is read through the
  `let` bindings of the function that builds the command, signature included (a
  parameter typed `TempDir` counts), so another test's binding of the same name
  cannot change the answer. A name bound to different expressions within that
  function is not tracked and reads `unknown`.
- **Calls the reader cannot see through** (a handoff such as
  `configure(&mut cmd)`, an `envs(..)` list it cannot read, a conditional call)
  turn an earlier target reading into `unknown` rather than keeping it, because
  the unseen call may have replaced it.

## Exemptions

An exemption is the NC shape `{repository, path, rationale, review_trigger}`.
`repository` is the `owner/name` slug read from the `origin` remote, and `path`
is the exact repository-relative file: an exemption suppresses the findings for
that file and no other. `rationale` and `review_trigger` must be non-blank; the
policy ignores an entry that leaves either blank, because an exemption nobody
must revisit is not a record. Exemptions are separate from those of the other
nested-cargo packages: a file exempt from NC-007 or NC-004 is not exempt here.

An exemption suppresses **NC-009 and NC-010 only**. Evidence the reader could
not establish stays reported, so an exempt file cannot hide the rule's own
uncertainty.

The defaults record netsuke's `tests/locale_stub_ui_tests.rs`, which builds a
generated two-crate workspace of path dependencies under a temporary root on
purpose, to prove that Cargo honours a separate target and build directory.

## What the rule declines to judge

- **How long the cold build takes.** That is a measurement, and NC-005's
  timeouts are the bound. This rule asks only that preparation be declared.
- **A target value computed in another file.** The reader follows `let` bindings
  in the function that sets the target and does not follow a call into another
  function or module; such a value is `unknown` and reported as indeterminate.
  Whitaker's RFC 0006 made the same choice and listed ortho-config's
  `scenario_target_dir` as the case it declines.
- **Whether a shared target is warm.** An inherited or shared target is not a
  finding by itself; NC-010 is where an unprepared build in one is reported.
- **Non-test sources.** A `cargo` spawn in library or binary code is outside the
  reader's scope.
