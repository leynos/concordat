# concordat Users' Guide

For the internal module boundaries behind this CLI — the XDG layout, credential
resolution order, cache/execution API split, and the rule-run and Parabellum
sweep contracts — see [`docs/developers-guide.md`](developers-guide.md).

## Overview

The `concordat` command line interface (CLI) helps maintainers enrol Git
repositories with Concordat. Enrolling creates a `.concordat` file at the
repository root. The file is a YAML 1.2 document with the key/value pair
`enrolled: true`. Downstream tooling relies on this marker to detect
participating repositories, and Concordat's continuous integration (CI)
workflows read the same flag before applying changes.

## Installing the CLI

1. Create or update the virtual environment:

   ```shell
   uv sync --group dev
   ```

2. Invoke the CLI with `uv run` to ensure the correct environment is used.

## Optional prose inspection

From a Concordat checkout, use Vale to review prose against the project's
writing conventions. On Linux x86_64, install the local binary and style
package, then run the inspection:

```shell
make install-vale
make vale
```

`make install-vale` installs both the Linux x86_64 binary and style package.
`make vale` first runs `make check-vale`, which reports installation guidance
if the selected executable or local style package is unavailable. The binary
installer supports Linux x86_64 only. On another platform, provide a compatible
Vale executable and run `make install-vale-styles` before the inspection. Use
`make VALE=/absolute/path/to/vale vale` to select an executable, or
`make VALE=vale vale` to use a Vale installation already on `PATH`.

This inspection is optional and runs outside the standard gates and continuous
integration. Its findings support prose review; they do not establish
estate-policy compliance. See [developer guidance][vale-guidance] for tool
requirements, configuration, and comparison limits.

[vale-guidance]: developers-guide.md#optional-prose-inspection

## Runtime implementation

The public `concordat.hello` entry point uses the optional Rust implementation
when `_concordat_rs` is available and falls back to the pure-Python
implementation when that extension is absent. If importing the extension raises
`ModuleNotFoundError` for another module or dependency, that exception is
raised to the caller rather than being mistaken for a missing extension.

## Enrolling repositories

- Enrol one or more repositories by passing their paths:

  ```shell
  uv run concordat enrol path/to/repo-one path/to/repo-two
  ```

- Ensure an estate with the correct `github_owner` is active before enrolling:
  run `concordat estate init --github-owner <owner>` once and
  `concordat estate use <alias>` to activate it. The CLI refuses repositories
  whose GitHub slug does not start with the recorded owner and fails fast when
  it cannot determine the slug from the repository or `origin` remote.

- Record the repository's languages with `--primary-language` and a
  repeatable `--other-language`:

  ```shell
  uv run concordat enrol path/to/repo --primary-language python \
    --other-language rust
  ```

  Names must be lowercase. The options also add or change the `language` fields
  of an enrolled repository, keeping every other key, comment and the YAML
  directive. `--other-language` replaces the `language.others` list; a
  `language` mapping shared through a YAML alias is refused. A missing primary
  language, or a disagreement with `language.rust.surfaces`, stops the command
  without writing anything.

- Without those options, a new enrolment proposes languages from the files Git
  tracks, writes them and prints them. Check the proposal: from then on the
  committed file is the declaration. Sources are counted by file suffix (`.rs`,
  `.py`, `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs`, `.cjs`, `.go`, `.sh`, `.rego`,
  `.res`, `.resi`, `.tf`, `.tofu` and `.lean`). A language with a `Cargo.toml`,
  `pyproject.toml`, `setup.py`, `package.json` or `go.mod` outside a `test` or
  `tests` directory ranks first (a `rescript.json` ranks ReScript, and then
  `package.json` ranks neither JavaScript nor TypeScript; compiled `.res.js`,
  `.res.mjs`, `.res.cjs` and `.bs.js` files are ignored); one without is listed
  when it holds at least a tenth of the source files. Anything below a fixture
  directory (`fixtures`, `testdata`, `test-data` and their variants), a
  vendored or build directory (`vendor`, `third_party`, `node_modules`,
  `target`) or a template payload (`template`, `templates`, `_templates`, or a
  directory named with `{{` or `{%`) is ignored. Enrolment never proposes
  languages for a repository that is already enrolled, and it keeps a
  `language` declaration that a repository already has. When no source file
  qualifies, it writes no language and prints a note to pass
  `--primary-language`.

- Enrolment adds or updates the top-level `enrolled` flag and preserves other
  settings and comments. If the file contains a list or scalar, the CLI stops
  without changing it. Convert the document to a YAML mapping before retrying.

- When the repository already contains a `.concordat` file with
  `enrolled: true`, the CLI prints `already enrolled` and makes no changes
  unless a language option changes the declaration or `--force` is supplied.
  With `--force`, concordat still opens (or updates) the platform-standards
  pull request for the active estate so the repository is present in the
  OpenTofu inventory.

- The CLI commits the new file to the current branch. If the Git configuration
  does not define `user.name` and `user.email`, supply details explicitly:

  ```shell
  uv run concordat enrol path/to/repo --author-name "Jess Example" \
    --author-email "jess@example.com"
  ```

- Pass `--push` to push the commit to the repository's `origin` remote after
  creation.

- Remote repositories reachable over Secure Shell (SSH) can be enrolled
  directly. Provide the SSH URL and ensure an SSH agent exposes the required
  key:

  ```shell
  uv run concordat enrol git@github.com:example/project.git
  ```

  The CLI clones the repository, creates the enrolment commit, and pushes it
  back to the remote.

- When rehearsing or running tests without access to the platform-standards
  repository, set `CONCORDAT_SKIP_PLATFORM_PR=1` to disable the IaC pull
  request step while keeping the `github_owner` guard active for the GitHub
  owner.

## Disenrolling repositories

- Mark repositories as no longer enrolled by setting the `.concordat` flag to
  `false`:

  ```shell
  uv run concordat disenrol path/to/repo-one path/to/repo-two
  ```

- The CLI commits the change to the current branch and accepts the same
  `--push`, `--author-name`, and `--author-email` options as the enrol command.

- When an active estate is configured, `concordat disenrol` also opens a pull
  request against the platform-standards repository to remove the repository
  slug from the OpenTofu inventory (the default is
  `tofu/inventory/repositories.yaml`). Merge the pull request before the next
  OpenTofu apply.

  When `CONCORDAT_SKIP_PLATFORM_PR=1` is set, the inventory pull request step
  is skipped, but the `.concordat` flag is still updated.

- After removing a repository from the inventory, subsequent `concordat apply`
  runs may fail with `prevent_destroy` because the repository module forbids
  deletions. Concordat offers to remove the affected resources from OpenTofu
  state (via `tofu state rm`) and retry the apply, which completes the
  disenrolment without deleting the repository.

## Listing repositories

- List every repository within one or more GitHub namespaces:

  ```shell
  uv run concordat ls leynos df12
  ```

  Each line is an SSH URL that can be passed directly to `concordat enrol`.

- Invoking `concordat ls` without namespaces defaults to the active estate's
  recorded `github_owner`, which keeps ad-hoc inventory dumps aligned with the
  estate configuration.

- Provide a personal access token with `--token` or the `GITHUB_TOKEN`
  environment variable when listing private repositories:

  ```shell
  uv run concordat ls --token "$GITHUB_TOKEN" my-org
  ```

### Querying declared languages

Filters read the `.concordat` on each repository's default branch, and nothing
else: repository contents are never inspected.

```shell
uv run concordat ls --enrolled --language rust
uv run concordat ls --enrolled --language rust --language python --format json
uv run concordat ls --undeclared --format name
```

- `--enrolled` keeps unarchived repositories with `enrolled: true`.
- `--language NAME` keeps repositories naming the language in
  `language.primary` or `language.others`. Repeat it to match any of several.
- `--undeclared` keeps enrolled, unarchived repositories with no
  `language.primary`. It cannot be combined with `--language`.
- `--format url|name|json` chooses SSH URLs (the default), bare repository
  names or a JSON array.

Each JSON object has these fields:

| Field           | Content                                                        |
| --------------- | -------------------------------------------------------------- |
| `name`          | Repository name.                                               |
| `url`           | SSH URL.                                                       |
| `primary`       | `language.primary`, or `null`.                                 |
| `others`        | `language.others`, or an empty array.                          |
| `rust_surfaces` | `null` when not declared, otherwise `path` and `role` objects. |

A filtered or JSON listing needs a GitHub token. It costs one paginated GraphQL
request for each 50 repositories in a namespace, and no request per repository.

The command exits `0` when the answer is complete. It exits `1` when the answer
may be incomplete, after printing the matches on standard output and naming
each affected repository on standard error:

- a `.concordat` that cannot be read or is malformed;
- `language.rust.surfaces` with entries while neither language field names
  `rust`, or `rust` named with an empty surface list; and
- for `--language`, an enrolled, unarchived repository with no
  `language.primary`.

It also exits `1`, listing nothing, when GitHub cannot return a whole namespace.

## Configuration, credentials, cache, and state locations

Concordat's local configuration, credentials, caches, and state live under the
XDG base directories. A single global headline file names the active configured
owner; per-owner configuration, credentials, estate caches, and state are
namespaced beneath that owner, while the OpenTofu provider plugin cache is
shared across owners, since provider binaries are identical regardless of owner:

- `$XDG_CONFIG_HOME/concordat/config.yaml` — the **headline** config, global
  rather than owner-namespaced; its `github_owner` key names the active owner.
  Manage it with `concordat owner use <owner>` and inspect it with
  `concordat owner show`.
- `$XDG_CONFIG_HOME/concordat/owners/<owner>/config.yaml` — that owner's
  estates and active estate.
- `$XDG_CONFIG_HOME/concordat/owners/<owner>/credentials.yaml` — optional
  credential fallbacks, mapping credential environment-variable names
  (`GITHUB_TOKEN`, `SCW_ACCESS_KEY`, `SCW_SECRET_KEY`, `AWS_*`, `SPACES_*`) to
  values. Environment variables always win. The file must be `chmod 600`:
  concordat refuses to read one carrying any group or world permission bit.
  Concordat never writes this file.
- `$XDG_CACHE_HOME/concordat/owners/<owner>/estates/<alias>` — estate
  repository caches.
- `$XDG_CACHE_HOME/concordat/tofu/plugin-cache` — the shared OpenTofu
  provider plugin cache (exported as `TF_PLUGIN_CACHE_DIR` unless already set).
- `$XDG_STATE_HOME/concordat/owners/<owner>/runs/` — throwaway OpenTofu
  working trees; removed after each run unless `--keep-workdir` is given.

Remote OpenTofu state stored in the configured S3 backend (for example Scaleway
Object Storage) is unaffected by this layout.

**Migration from the legacy flat format.** Older releases wrote estates
directly into `$XDG_CONFIG_HOME/concordat/config.yaml` — the same path the
headline config now occupies. A file found there carrying an `estate` section
is therefore a legacy configuration: its estates are moved into
`owners/<owner>/config.yaml` automatically the first time the owner can be
derived from those records, and the headline file is rewritten with only its
`github_owner` key and any other non-estate settings.

## Managing estates

Concordat tracks platform-standards repositories, referred to as *estates*, in
the active owner's configuration file (see the locations section above). Each
estate entry records an alias, the managed `github_owner`, the Git URL for the
platform-standards repository, the OpenTofu inventory path, and the default
branch. The CLI uses the **active estate** to determine where enrolment PRs
should be opened.

- Bootstrap a new estate from the bundled template:

  ```shell
  uv run concordat estate init core git@github.com:example/platform-standards.git \
    --github-owner example \
    --github-token "$GITHUB_TOKEN"
  ```

  - The CLI copies the `platform-standards` directory into a temporary Git repo,
    commits the initial contents, and pushes to the provided remote.
  - `--github-owner` is required when the remote URL is not hosted on GitHub.
    When omitted, the CLI infers the owner from the repository slug, prompts
    for confirmation, and stores it so `concordat enrol` can enforce the
    namespace guard.
  - When the target repository does not exist, Concordat prompts before using
    the GitHub API (via `github3.py`) to create it. Pass `--yes` to skip all
    prompts in scripted environments.
  - Initialization aborts if the repository already contains commits.

- List the configured estates and their remotes:

  ```shell
  uv run concordat estate ls
  ```

- Show the repositories that an estate currently manages. Without an argument,
  the CLI uses the active estate:

  ```shell
  uv run concordat estate show
  uv run concordat estate show sandbox
  ```

- Switch the active estate:

  ```shell
  uv run concordat estate use sandbox
  ```

## Syncing canonical platform-standards artefacts

Concordat ships a `platform-standards/` template tree. The canonical files under
`platform-standards/canon/` are tracked in
`platform-standards/canon/manifest.yaml` by a stable `id`, a `path`, and a
sha256 digest (a content-derived version).

The Rust policy seeds include `lint/rust/clippy.toml`,
`dependabot/rust-dependabot.yml`, and `labels/repository-labels.yaml`. Select a
merged Concordat commit when adopting them; a source repository or an open pull
request is not a version. The Clippy method list and initial Dependabot shape
were derived from Netsuke commit `924cb215d3841048dbf6649767a510d2a5dfb1b7`, as
approved in Concordat issue #157. The Dependabot seed uses the current DB-005
daily and minor-and-patch grouping contract, so it deliberately differs from
that older Netsuke file's weekly entries. The label file records its live API
observation time and response hash; it is a dated snapshot, not a claim about
future API state.

Copy the Clippy configuration into each applicable Cargo root, then add only
documented repository-specific settings. Keep the seven environment and
current-directory disallowed methods: production code should receive an
environment reader and a base-directory seam, while tests should inject a stub.
A lossless native `OsString` adapter is a distinct policy boundary; issue #157
tracks the unresolved exception decision for adapters that cannot preserve
native values through the available injection API. Do not replace such a reader
with a Unicode-only lookup merely to satisfy the lint.

Use the Dependabot file as a seed, then enumerate the repository's actual
ecosystems and directories. Add every Cargo root, every local action directory
holding an action manifest, and other ecosystems such as `uv`, `gomod`, or
`opentofu` where present. Remove inapplicable entries. Preserve the DB-005
cadence and final minor-and-patch catch-all on every entry; a public repository
keeps the daily cadence, while a registered private repository may use the
weekly cadence described below. Add a narrow earlier group only for a
dependency family that must update together. Create the dependency and
ecosystem labels before using them in Dependabot. Reconcile label names,
descriptions, and colours idempotently against the selected label snapshot,
preserving unrelated repository labels. The separate priority model and its
future Projects synchronization remain under roadmap section 3.

Use `scripts/canon_artifacts.py` to compare a published platform-standards
checkout against the template and optionally copy missing/outdated artefacts.

- Show status for a checkout:

  ```shell
  uv run python -m scripts.canon_artifacts status path/to/platform-standards
  ```

- Filter to just lint configuration artefacts:

  ```shell
  uv run python -m scripts.canon_artifacts status path/to/platform-standards \
    --types lint-config
  ```

- Copy all missing/outdated artefacts into the checkout:

  ```shell
  uv run python -m scripts.canon_artifacts sync path/to/platform-standards \
    --all-outdated
  ```

- Launch an interactive menu for reviewing and syncing (requires `textual`,
  installed with dev dependencies via `uv sync --group dev`):

  ```shell
  uv run python -m scripts.canon_artifacts tui path/to/platform-standards
  ```

## Auditing a checkout against a lint rule package

`concordat artefact rule run` evaluates one canon lint rule package against a
local checkout and reports structured findings. `rust-makefile-baseline` audits
every governed Rust Cargo surface and the root `Makefile` for canonical `build`,
`test`, and `lint` targets (FP-003), plus a binding Whitaker lint gate
(QG-001):

```shell
concordat artefact rule run rust-makefile-baseline --repo /path/to/checkout
```

From rule version 0.3.2, QG-001 reads three common recipe shapes as the shell
runs them, so correct Makefiles no longer draw false findings:

- A `command -v` probe followed by `|| exit N`, or by `|| { ...; exit N; }`
  whose only exit is a final non-zero one, fails hard when the tool is missing.
  It is no longer reported as a soft skip. A zero exit, an earlier exit in the
  block, or a probe guarding `&&` still is.
- `which` counts as an existence guard only where it is a command word.
  Quoted prose such as `printf '... which writes ...'` does not count.
- Before the gate, a Make variable whose every definition is a run of
  `NAME=value` assignments, such as `$(GATE_RUSTFLAGS)`, is read as the
  environment prefix it expands to, including for nested surfaces. An unquoted
  value holding a shell operator, such as `X=1||true`, is not.

A Makefile that 0.3.1 reported as noncompliant or indeterminate only because of
one of these shapes can now be compliant. Nothing needs migrating.

From rule version 0.3.3, QG-001 also reads two more shapes the estate uses:

- `env -u NAME ...` before the gate, written inline or held in a Make variable
  (`WHITAKER_CLEAN_ENV = env -u A \ -u B`), is an environment prefix, like a
  run of `NAME=value` assignments. Any other `env` option is not read.
- Output options before the target of a recursive call
  (`$(MAKE) --no-print-directory target`, `-s`, `--silent`) change what Make
  prints, not what it runs, so the call is still a literal recursive edge.
  Options such as `-C` and `-f` are not read.

A Makefile with a gate that 0.3.2 could not prove can now be compliant, or
noncompliant where the proof shows no recipe runs the gate.

`rust-toolchain-policy` audits the Rust toolchain a repository builds with
(RT-022 to RT-028; see [Migrating to 0.2](migrating-to-0.2.md) for adopting it):

```shell
concordat artefact rule run rust-toolchain-policy --repo /path/to/checkout
```

It requires that:

- `rust-toolchain.toml` (at the root, or beside a governed Rust surface such as
  `rust/` when the root file is absent) pins the channel exactly, as a release
  such as `1.93.1` or a dated nightly such as `nightly-2026-09-20`, never
  `stable` or `nightly` (RT-022);
- a pinned nightly is at most `window_days` old, 56 by default (RT-023);
- `.github/dependabot.yml` has a `rust-toolchain` entry on the pin's directory
  with a daily or weekly interval (RT-024);
- every publishable library crate declares `rust-version` (RT-025, a warning);
- every declared MSRV is exercised by CI: a workflow installs that toolchain,
  a job or step runs cargo-msrv or is named for the MSRV, a step selects its
  toolchain from `rust-version`, or the pin is that version (RT-026);
- no workflow names a dated nightly other than the pinned one (RT-027), except
  one the root Makefile reserves for `cargo fmt` (a variable ending in
  `TOOLCHAIN` assigned the exact nightly and used only as the `+toolchain`
  override of `fmt`);
- where the repository pins its channel (the root `rust-toolchain.toml`, or
  one beside a governed Rust surface when the root file is absent), no workflow
  or root `Makefile` restates a dated nightly literal instead of reading the
  pin (RT-028, a warning by default); with no pin the clause is silent and
  RT-022 reports it.

RT-028 exists because a restated date drifts as soon as Dependabot moves the
pin: `ci.yml` adding a component to `nightly-2026-10-30` while the pin is
`nightly-2026-11-05` installs the component on a toolchain the build never
uses. Read the channel from `rust-toolchain.toml` instead, as a step output or
a parsed variable. A pin that is deliberately separate is declared by binding
the date to a name: a Makefile variable assigned the date itself and used as
`$(NAME)`, or a workflow `env` entry a step reaches as
`${{ env.DEV_FAST_TOOLCHAIN }}`. RT-027 treats that reference the same way, so
a declared fast toolchain does not compete with the pin. A date reached through
one variable from another, or written inline, is still reported. Severity is the
`literal_severity` parameter; promote it to `error` once the estate is clear.

A repository whose nightly cannot move records that in
`docs/developers-guide.md` under a heading containing "Toolchain policy",
naming the pinned channel in the section. That exempts RT-023, RT-024, RT-025
and RT-028 while the section names the current pin. A repository with no Cargo
manifest is outside the rule. Workspace members are judged where `.concordat`
declares them as Rust surfaces.

`rust-consumer-compatibility` audits how each publicly distributed Rust library
declares itself to a fresh-consumer check (FC-001). Every finding is a warning:

```shell
concordat artefact rule run rust-consumer-compatibility --repo /path/to/checkout
```

A library is public when its manifest carries
`[package.metadata.df12.consumer]` or `publish` names a registry, and then it
declares that table and a `rust-version`. A library that leaves `publish` unset
and has no table is asked to say which it is. The rule also reports a table
beside `publish = false`, and a table that would narrow the check: an internal
feature without a reason, an unknown feature or key, a feature both internal
and in a feature set, and a feature reaching an optional dependency that is
neither built nor internal. Exceptions are recorded per package under
`language.rust.consumer.exceptions` in `.concordat`, with a reason, an issue
link and a review date. The rule package's README gives the table and the
exception format.

`dependabot-update-shape` audits `.github/dependabot.yml` against the estate's
update shape (DB-005):

```shell
concordat artefact rule run dependabot-update-shape --repo /path/to/checkout
```

It requires that every `updates` entry:

- runs daily (`schedule.interval: daily`), unless the repository is registered
  as private, where `weekly` is also accepted and a named `schedule.day` must
  be the configured weekday (Monday by default);
- ends with one catch-all group, `patterns: ["*"]` and
  `update-types: [minor, patch]`, with no other key but the default
  `applies-to: version-updates`, so a major update arrives in its own pull
  request unless an earlier narrow group, such as a lockstep family, takes it;
- places only narrow groups before the catch-all: each needs a `patterns` list
  in which no pattern is a bare wildcard, such as a lockstep family like
  `rstest-bdd*`;
- sets `versioning-strategy`, on a `cargo` entry, only to `auto` or
  `lockfile-only`.

When the repository has an action manifest under `.github/actions`, its
`github-actions` entries must also cover `/` and every directory holding one,
for example with `directories: ["/", "/.github/actions/*"]`. `*` matches one
path segment and `**` any number, as in Dependabot. A repository without a
Dependabot configuration passes, and a configuration that cannot be decoded is
reported as indeterminate.

The private cadence is opt-in per repository. The rule manifest's
`private_repositories` parameter lists each accepted repository by `owner/name`
slug, with a rationale and a review trigger. The checkout's Git `origin` remote
supplies the slug, and the match is case-insensitive. The `origin` remote is
unauthenticated, so a match is the registry's assertion about the repository,
not proof of identity or current visibility. A checkout with no `origin`, a
name the registry does not list, a record with a blank rationale or review
trigger, or absent or malformed parameters all keep the daily rule; the
accepted set falls back to `["daily"]`. The audit does not observe repository
visibility, so the registry is the only evidence it has.

To onboard a private repository, add a `private_repositories` record with its
rationale and review trigger, bump the package version so a sweep re-audits
previously covered commits, and update the canon digest. The private cadence
itself is configured by `private_cadence.accepted_intervals` (shipped as
`[daily, weekly]`) and `private_cadence.weekly_day` (shipped as `monday`). The
catch-all, narrow-group, local-action and Cargo clauses do not relax for a
private repository.

`dependency-family-contracts` reports whether the dependency relationships the
estate has recorded are protected by the Dependabot configuration (report-only):

```shell
concordat artefact rule run dependency-family-contracts --repo /path/to/checkout
```

A relationship applies only where the repository declares every member:

- a family or type-identity pair (for example `pyo3` with `pyo3-build-config`,
  or `pyo3` with the `serde-pyobject` bridge) needs one narrow group taking
  both ahead of the catch-all (DF-001), and not shadowed by an earlier group
  (DF-003). Dependabot matches the published package name, so a bridge renamed
  in `Cargo.toml` (`pyo3-serde = { package = "serde-pyobject" }`) is named in
  the group by `serde-pyobject`, not by the alias. A breaking-class `ignore`
  rule holds a member back from every update in that class: when it covers only
  some members of a family, the rest still update and the family is reported
  (DF-001), while an `ignore` rule covering every member on every job that
  reaches it is not a finding because nothing can move. Dependabot builds one
  job per covering entry and each job applies its own `ignore` rules, so a
  class is held back only when every job that reaches the member ignores it for
  that class. A workspace member is reached by jobs for both its own directory
  and its workspace root, so an ignoring member job does not hide a root job
  that still updates the member. Holdback uses the same relevant jobs as
  grouping, including a multi-ecosystem entry retained through an entry-level
  group. Grouping is also judged for every job that can update a member in the
  class: each such job must take all members together in one narrow group ahead
  of the catch-all, so a grouped member job does not hide an ungrouped root
  job, and a shadowed narrow group is reported (DF-003) even when a catch-all
  listed ahead of it takes the whole family first. Each relevant job is
  classified separately, so a shadowed job does not hide a missing narrow group
  in another job (DF-001);
- independently versioned packages (for example maturin with PyO3) need an upper
  bound, a breaking-class `ignore` rule, or a documented `fixed_from` floor on
  a member (DF-002); an exact pin is not one. A relationship may record
  `fixed_from`, the release after which its incompatibility ended: a
  declaration of that member whose requirement floor or locked version is at or
  above it needs no ceiling, while an unknown version is not enough. A
  multi-ecosystem group is not protection for a tuple: it counts only when its
  whole chain holds (each member's entry names a group the file defines under
  `multi-ecosystem-groups`, the entry's `patterns` take the member, and all
  members name the same group), and even then Dependabot only raises one pull
  request, so one CI run sees the pair; it does not choose compatible versions
  and proves no ABI compatibility, so the tuple is still reported unless a
  bound, ignore rule or `fixed_from` floor protects it. The same shared group
  coordinates a family and clears DF-001 and DF-003, but it is not an
  entry-level narrow group: when the entries' own groups do not take the family
  together for an update class, Dependabot's selection is unverified and the
  family is indeterminate (DF-006) unless every job holds it back for that
  class. Dependabot builds one job per entry, so each declaration records every
  covering job that can reach it, through its `patterns`, its multi-ecosystem
  group or an entry-level group, and the rule evaluates grouping and holdback
  for each of them rather than one handling entry. An ecosystem that needs the
  rest of its dependencies updated keeps a second, plain entry beside the group
  entry, ignoring the group's members. An entry's `target-branch` is compared
  with the branch the checkout is reading: an entry targeting another branch
  covers nothing, one naming the audited branch counts, and when the checkout
  is detached and its branch is unknown an entry with `target-branch` makes the
  affected facts indeterminate rather than reporting missing coverage;
- a type identity must resolve to one version in the lock, and to the version
  the declaration names (DF-007). The lock must also record an edge from one
  member to another: two packages that are only siblings under the same project
  show coexistence, not a boundary, so that is indeterminate (DF-006) rather
  than compliant. The declaration's own edge to the package it names still
  counts as evidence of a stale lock, so a declaration resolving away from the
  version the lock links is reported;
- a Python or Cargo surface must be monitored by its native ecosystem, and the
  same Python requirements must not be covered by both `pip` and `uv` entries
  (DF-008);
- a full-SHA action pin must appear in the reviewed pins recorded in
  `.concordat` (DF-009);
- a missing configuration, an unreadable manifest or lock, or a Cargo manifest
  outside the governed Rust surfaces is reported as indeterminate (DF-006).
  Every `pyproject.toml` is read (hidden and vendored trees excepted), each
  against the `uv.lock` that governs it: its own, or the root lock of a
  `[tool.uv.workspace]` that lists it as a member, whose entry for the member
  owns the edges its declarations carry and whose Dependabot directory covers
  them. A lock left beside a member is stale and is not read: the workspace
  root's lock governs, as Cargo's does. A project with no lock is monitored as
  `pip`. `[build-system].requires` is read beside runtime, optional and group
  requirements, and a package declared more than once with different specifiers
  resolves each specifier separately, so an identity one declaration cannot
  resolve stays indeterminate without making its siblings unknown. A marker on
  a uv declaration is compared with the target package's lock-edge markers by
  meaning, within the lock's `requires-python`, so a marker uv has rewritten or
  simplified still finds its edge; a declaration that spans several fork edges
  stays indeterminate. A repository that has not declared
  `language.rust.surfaces` is read at its root only. The members of a governed
  workspace root (its `members` globs, less `exclude`) are read too, for these
  facts only: they are not Rust surfaces, which other rules judge as project
  roots, so a workspace needs no member declared. Each other nested
  `Cargo.toml` (hidden, `target`, `vendor`, `node_modules` and similar trees
  excepted) is then read loosely, as is the checkout root when a declared
  surface list does not govern it: one that declares a package a recorded
  relationship names, or that cannot be read or decoded, is named and makes the
  result indeterminate until the repository declares its surfaces. A member
  that cannot be read is reported the same way, and a `members` glob that is
  absolute or leaves the checkout is ignored. The workspace that owns a
  manifest is read with Cargo's own membership rules, so an in-tree path
  dependency of a member counts even when no `members` glob names it; that
  owner decides both the lock the manifest resolves against and the Dependabot
  entry that covers it. A lock holding one name at several versions is narrowed
  by the declaring package's own edge, but a stale edge never overrides the
  declared range, and a single locked version the declaration contradicts is
  indeterminate rather than resolved. A uv identity keeps its source, so two
  entries of one name and version from different URLs stay distinct. A nested
  manifest that names no related package draws nothing. A directory that cannot
  be listed during that scan is reported the same way. The nearest ancestor
  `[workspace]` owns inheritance even when it has no `[workspace.dependencies]`
  table, so a key defined only at the checkout root stays unresolved. A Cargo
  declaration also records the feature lanes that activate an optional
  dependency and whether its default features stay enabled: a member's inherited
  `default-features = true` turns defaults on against a workspace `false`,
  while `false` against an enabled workspace is rejected or ignored by edition
  and reads as unknown. An indeterminate result is never rendered as compliant.

To keep an older generation deliberately, record an exception in `.concordat`:

```yaml
dependencies:
  family_exceptions:
    - relationship: pyo3-build-config-family
      rationale: the extension stays on the 0.28 generation
      review_trigger: review when PyO3 0.30 ships
```

An exception lacking any of the three fields is reported (DF-006) and exempts
nothing. A repository that documents a relationship without declaring every
member locally can name it in `family_contracts`; the rule then applies it and
reports the missing member rather than skipping the relationship.

Record a compatibility bound the repository relies on, so that relaxing it is
reported (DF-005) rather than passing silently:

```yaml
dependencies:
  protected_bounds:
    - relationship: pyo3-build-config-family
      package: pyo3
      bound: "<0.29"
      rationale: the extension relies on the 0.28 build interface
      review_trigger: review when the extension migrates to 0.30
```

`manifest` and `evidence` are optional. A bound the audit cannot parse, or a
package outside the named relationship, is indeterminate (DF-006), never held.

Record a canonical value and every place it is copied, so that drift is
reported (DF-004):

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
`makefile-recipe`, `workflow-env`, `action-input` and `action-ref`. A selector
the audit cannot resolve (an unexpanded expression, a missing file, two
disagreeing occurrences) is indeterminate (DF-006). An occurrence may carry an
`override` with `override_rationale` and `override_review_trigger`.

For an action pin, `canonical` names the action instead of a manifest, and
`reviewed` lists the approved commits:

```yaml
      canonical:
        action:
          uses: actions/checkout
          path: .github/workflows/ci.yml
      reviewed:
        - sha: 0123456789abcdef0123456789abcdef01234567
          provenance: reviewed in the pinning change
```

`main-owned-codescene-coverage` audits the coverage topology (CV-005):

```shell
concordat artefact rule run main-owned-codescene-coverage --repo /path/to/checkout
```

It requires that:

- pull-request coverage uses the main-derived local ratchet (one ratcheting
  step per job, because the shared action keeps one baseline per job; a ratchet
  switched by `matrix.<key>` counts when one leg sets the key true), sets
  `publish-artefact: 'false'`, and neither invokes CodeScene nor binds
  `CS_ACCESS_TOKEN` in an `env` block, a `run` body or an action input;
- exactly one workflow triggered by a push to `main` (optionally alongside
  `workflow_dispatch`) writes that baseline and uploads, under a `concurrency`
  block that queues rather than cancels. The uploader's `mode` defaults to
  `upload`, so a step that omits the input satisfies this; `check` and
  `install` do not;
- a workflow that uploads to CodeScene names `CS_ACCESS_TOKEN` only in a
  credential-check step's command and in the `access-token` input of a
  CodeScene action step in any mode, when its value is exactly
  `${{ secrets.CS_ACCESS_TOKEN }}` (an upload step may itself be the workflow's
  explicit upload): never in an `env` block at any level, another `run` body,
  another action's input or a condition;
- no workflow passes `installer-checksum` or refreshes the CodeScene installer
  digest;
- every platform that ratchets coverage on pull requests also ratchets on the
  trunk push, because the baseline is keyed by `runner.os` and only a push to
  `main` writes it.

Malformed YAML is reported as indeterminate rather than assumed to comply. A
job that calls a workflow of the same repository
(`uses: ./.github/workflows/<file>`) is read as that workflow's jobs under the
caller's triggers, to three levels. The audit keeps forwarded secrets and each
called workflow's environment. A call that cannot be resolved (another
repository, a missing file, a loop or a deeper chain) is reported by name,
while the workflow's other jobs are still evaluated. A coverage job's runner
platform is read from its literal labels; a label written as an expression is
classified from the literals in value position (those after `&&`, `||` or the
opening `${{`, never a comparison operand such as `'dependabot[bot]'`) and from
the values of `matrix.<key>` references in value position, read from the
matrix's `include` legs (only the ratcheting legs when the ratchet is switched
by the matrix), and only when every such value agrees; otherwise it is
indeterminate. A repository that generates no coverage anywhere is not a
subject of this rule.

Named exemptions (`exemptions` in the rule's parameters, each with a
`repository`, an exact workflow `path`, a `rationale` and a `review_trigger`)
cover workflows that test the CodeScene actions themselves. An exemption
suppresses only "pull-request workflow invokes CodeScene" and "CodeScene
publication is not restricted to a main-only workflow"; token placement, the
installer digest and every other clause stay audited, and an exempt workflow
must not receive the real `CS_ACCESS_TOKEN` on pull requests. Two workflows of
`leynos/shared-actions` are exempt today.

The publisher and the cancellation rule do not compete for the same document.
`pr-run-cancellation` audits workflows with a pull-request trigger, and this
rule keeps CodeScene publication in a main-only workflow, so a dual-trigger
workflow carries the reference concurrency shape but does not invoke CodeScene,
and the main-only publisher is not audited for cancellation.
`tests/unit/test_pr_run_cancellation_coverage_interaction.py` evaluates both
rules over one checkout to hold that reconciliation.

Adopting the rule in a repository removes a quality gate from its pull-request
lane, so an adoption takes a full review rather than a mechanical merge on
green. Two things follow an adoption and are expected, not defects: the
`CodeScene Code Coverage (main)` check never completes on a pull request,
because it waits for an upload no pull-request lane sends, and it is required
nowhere; and a CodeScene project whose gates configuration is absent fails
`check` mode on every pull request, which is a property of that project's
configuration rather than of the repository's workflows.

CV-005 0.2.0 changes what a compliant publisher looks like. A repository that
adopted an earlier version moves as follows:

- Add a step before the upload, in the same job, with an `id` and no `if:` or
  `env`, whose only command is
  `echo "available=${{ secrets.CS_ACCESS_TOKEN != '' }}" >> "$GITHUB_OUTPUT"`.
- Guard the upload on `steps.<id>.outputs.available == 'true'` beside the
  main-ref comparison. A condition naming `CS_ACCESS_TOKEN` itself no longer
  counts as a guard.
- Pass `${{ secrets.CS_ACCESS_TOKEN }}` directly to the upload action's
  `access-token` input, and remove every `env` binding of the token at
  workflow, job and step level.
- Replace any direct `cs-coverage upload` command with the
  `upload-codescene-coverage` action, which binds the token from its input.

CV-005 0.3.0 adds the environment that holds the token. A repository on 0.2.0
moves as follows:

- Declare `environment: codescene` on the upload job, and on no other job; a
  pull-request workflow declares it on none. GitHub reads environment names
  without regard to case, so `CodeScene` names the same environment.
- In the repository settings, create that environment with a custom
  deployment branch policy admitting the branch `main` alone, and move
  `CS_ACCESS_TOKEN` from the repository secrets into it. The Concordat Auditor
  reports each step of that move (CV-006).

CV-005 0.4.0 stops auditing the shape of the publisher and keeps the clauses
that bear on pull-request CI and on secret handling. The rule no longer reports
an upload step that lacks the `github.ref == 'refs/heads/main'` comparison or
the credential-check guard, a job that does not declare
`environment: codescene` (or a job that declares it without uploading, or a
pull-request job that declares it), a direct `cs-coverage upload` command as
such, or a reference to the `CODESCENE_CLI_SHA256` variable. A direct upload
breaks the token-placement clause when the command names the token, and the
Concordat Auditor still checks the environment's settings (CV-006). The guard,
environment-declaration and digest-variable steps above remain good practice;
they are no longer conditions of compliance. The restrictions on where
`CS_ACCESS_TOKEN` may be named, and the `installer-checksum` and digest-refresh
clauses, still apply. This follows the user rulings of 6 and 28 November:
publisher shape is out of scope, and the rule keeps the off-pull-request-CI and
secret-handling clauses.

A publisher that declares the environment has a `workflow_dispatch` from any
branch but `main` refused for the whole job by GitHub, matrix legs that do not
upload included, rather than skipped at the upload step. A branch proof of a
coverage change runs through the pull-request lane's coverage run instead.

Options:

- `--repo PATH` — the checkout to audit (defaults to the current
  directory).
- `--format {table,json}` — output format (defaults to `table`).

Verdicts are three-valued. `compliant` means the finding set is empty;
`noncompliant` means the policy proved a violation; `indeterminate` means the
policy could not prove compliance and fails closed (for example, the `Makefile`
includes other files, or the parse had to recover from syntax errors).

Each finding also carries a `severity`, shown on every row of the table.
Severity is the enforcement dial; the verdict is evidence, and the exit code
reads only the severity. Exit codes: `0` when every finding is an advisory
`warning` (a `compliant` result has no findings at all); `1` at least one
non-warning finding, including indeterminate verdicts, which fail closed; `2`
operational failure (for example, the pinned `makeutil` or `conftest`
executable is missing), reported on standard error.

A warning-only result therefore exits `0` but still prints its findings and
reports its verdict, and `--format json` carries both the verdict and the
severity of every finding. This is what lets a newly introduced rule survey an
estate before it is promoted to `error` and starts blocking lanes.

An unreadable file is not an absent one. If the root `Cargo.toml` or the root
`Makefile` exists but cannot be inspected, because of permissions or any other
filesystem failure, the command exits `2` and names the path rather than
reporting the checkout as having no Rust surface or no Makefile. Only a genuine
absence produces the no-applicability result.

A rule package the command cannot choose a policy input for is one of those
operational failures, not a finding. Every shipped package either has a
built-in input or declares one as `sensor.input` in its `rule.yaml`; a package
with neither is refused, with the registered packages and the declarable kinds
named in the message. There is no fallback, because a policy handed an envelope
of the wrong shape does not fail — it answers confidently about facts it was
never asked about, and the command emits that answer as a verdict rather than
an error.

For Rust below the repository root, declare each `Cargo.toml` in `.concordat`
under `language.rust.surfaces`. The declaration is authoritative; an empty list
states that no Rust surface is governed, while an absent declaration retains
the root-`Cargo.toml` compatibility fallback. For example:

```yaml
language:
  rust:
    surfaces:
      - path: rust/Cargo.toml
```

The root `Makefile` remains the only Makefile audited. It must define the
canonical targets and qualify Whitaker for every declared surface: use a direct
`cd rust && $(WHITAKER)` command or a direct literal
`$(WHITAKER) --manifest-path rust/Cargo.toml` argument. When a checkout governs
both `Cargo.toml` and `rust/Cargo.toml`, the root surface still needs a gate
that runs in the root context. The rule proves only prerequisites and complete,
literal same-file `$(MAKE) target` chains; conditionals, dynamic recursion,
includes, and ambiguous shell forms are indeterminate.

The command requires two external tools on `PATH`: `conftest` and the pinned
`makeutil` (see
`platform-standards/canon/lint-rules/rust-makefile-baseline/README.md` for the
pin and regeneration workflow).

### Auditing Whitaker provisioning

The `whitaker-provisioning` package audits how a checkout provisions the
Whitaker lint suite (QG-002):

```shell
concordat artefact rule run whitaker-provisioning --repo /path/to/checkout
```

The estate provisions Whitaker one way: the shared-actions `install-whitaker`
action, pinned to a certified revision (below). The action installs an exact
`whitaker-installer` version, never pins the lint suite, and always passes
`--no-source-fallback`; its own contract proves those rules, so this package
does not re-check installer flags. It reports:

- an install of `whitaker-installer`, `cargo-dylint` or `dylint-link` by Cargo
  or another action, a download of one, or a direct `whitaker-installer` run,
  in a workflow, a composite action, a Makefile or a script;
- an `install-whitaker` pin that is not a certified revision (a tag, a branch
  or a short SHA, a fork of the action, a local copy of it, or a SHA that is
  not certified).

A pinned full SHA is certified when it is on shared-actions `main`, equals or
descends from the commit of a `certified/install-whitaker/<installer version>`
tag, and leaves the `install-whitaker` directory's runtime content (every file
except `tests/` and Markdown) identical to that tag's. Concordat needs no
change when shared-actions gains commits: a commit that leaves the content
alone is certified at once. A commit that changes the content, typically a new
`whitaker-installer` release, is noncompliant until the user reviews it and
creates a new annotated tag on it. Every certified tag certifies, so
repositories on an older approved release stay compliant until that tag is
deleted.

The audit asks the GitHub API (`--github-api-url`) for the tags, the ancestry
and the directory's content, using `GITHUB_TOKEN`, the concordat credentials
file or `gh auth token`. A pin whose certification cannot be read (offline,
rate limited, refused, or a truncated listing) is indeterminate, not
noncompliant, and exits 1 like any finding. Answers are not cached on disk.

To certify a new release, check the candidate in a full shared-actions clone
and run the commands it prints. The helper only prints them:

```sh
uv run python scripts/whitaker_revisions.py certify ../shared-actions \
    <commit> --installer-version 0.2.12
uv run python scripts/whitaker_revisions.py list ../shared-actions
```

`certify` exits 2 when the commit is not on the first-parent history of `--tip`
(default `origin/main`), lacks the action, names a version that is already
tagged, holds a symlink or submodule, or has runtime files that mention
`tests/` or a Markdown path. The `git -C <clone> tag` and `push` commands it
prints name the clone, so they work from any directory. An audit also refuses
(noncompliant) a pin whose action directory holds a symlink or submodule, since
the digest cannot see their targets. `list` prints each floor and the
first-parent commits the floors certify, oldest first. Whitaker itself is
exempt as the producer, and a developer-environment script that CI never runs
may be exempted by name, repository and reason in the rule's parameters.
Exemptions match the repository slug read from the `origin` remote. See
`platform-standards/canon/lint-rules/whitaker-provisioning/README.md` for what
the policy recognizes and what it declines to judge.

### Auditing nested cargo fixture lockfiles

The `nested-cargo-fixture-lockfiles` rule keeps nested builds warm:

```shell
concordat artefact rule run nested-cargo-fixture-lockfiles --repo /path/to/checkout
```

A test that runs `cargo` against a fixture crate compiles whatever that crate's
own lock resolves. When the lock names a registry package the workspace
`Cargo.lock` does not, the nested build compiles units the workspace build
never did and starts cold. The rule reports:

- **NC-001**: a `Cargo.lock` in a fixture directory that resolves a registry
  package (name, version and source) absent from the root `Cargo.lock`. Path
  packages are the fixture's own and never count.
- **NC-002**: a fixture manifest with dependencies and no `Cargo.lock` beside
  it, so Cargo resolves it afresh on every build.

A directory is a fixture when its path contains `fixture`, `tests/`,
`test_support` or `ui/`; a separately resolved product elsewhere (a fuzz
target, a WebAssembly component) is outside the rule. A lock inside a workspace
member's directory is ignored, since Cargo never reads it. A repository with no
root `Cargo.lock` has no workspace graph to align to and is compliant; a lock
that cannot be read is indeterminate. Seed a fixture lock from the workspace
lock and re-resolve it, or move the fixture into the workspace.

A fixture that resolves outside the workspace on purpose is named in the rule's
`exemptions` parameter, with its repository (`owner/name`, from the `origin`
remote), its directory relative to the root, a rationale that should name the
lane that owns its lock, and a review trigger, the event that sends the
exemption back for review (the shape of `dependencies.family_exceptions`). An
exemption does not travel to another repository.

### Auditing a test's own cargo runs

The `nested-cargo-offline-tests` rule keeps a test's nested build from holding
the shared package-cache lock:

```shell
concordat artefact rule run nested-cargo-offline-tests --repo /path/to/checkout
```

A test that starts its own `cargo` — a nested build, `cargo package`,
`cargo publish --dry-run`, `cargo dylint`, a trybuild case — resolves
dependencies and may update the crates.io index. It does that while holding the
package-cache lock every repository on the host shares, so on a machine where
several agents build at once one repository can wait many minutes behind
another's test (leynos/whitaker#518 measured nineteen). The rule reports:

- **NC-007**: a `cargo` spawn in test scope that can reach the network — no
  `--frozen`, not both `--offline` and `--locked`, and no command-local
  `CARGO_NET_OFFLINE` set to `"true"` or `"1"`, the two values Cargo reads as
  offline. Offline evidence is read from the command itself; an inherited
  environment is not proof, because the gate's environment is not the test's.
  When a command assigns `CARGO_NET_OFFLINE` more than once, the *last*
  assignment is the one Cargo reads, so `"true"` followed by `"0"` leaves the
  spawn `online`. Removing the variable counts as an operation too:
  `env_remove("CARGO_NET_OFFLINE")` and `env_clear()` both leave the spawn
  `online`, and an environment operation the reader cannot see makes it
  `unresolved` rather than letting an earlier visible assignment stand. An
  `envs` list followed by more expression, such as
  `.envs([(..)].into_iter().chain(extra))`, counts as unseen: the trailing
  words may append a pair that overrides the visible one. A call made on a
  command through a binding may not run at all: in
  `let mut cmd = Command::new("cargo"); if frozen { cmd.arg("--frozen"); }` the
  flag is present only when `frozen` holds, so a call inside a block nested in
  the binding's own counts as unseen — an argument call as an unreadable word,
  an environment call or removal as an unknown ledger entry — while a method
  that changes neither, such as `cmd.status()`, is stepped over. `--frozen` is
  not revocable this way: no argument and no environment variable turns it off.
  A command passed to another function as a mutable reference, as in
  `configure(&mut cmd)`, is `unresolved`: the callee may set `--frozen` or an
  offline environment the reader cannot see. A `--frozen` set before the
  handoff still makes it `offline`; an offline environment set before it does
  not, because the callee may write the variable again.
- **NC-008**: a test entry point (the Makefile `test` target, a selected
  nextest profile's setup script, or a workflow step that runs tests) with no
  success-gated `cargo fetch --locked` before it. The finding is reported only
  when the checkout has a spawn or trybuild use for the prefetch to protect. A
  fetch counts only when its failure stops the run: `&&` or a fail-fast line
  sequence, not `;`, `||`, a pipeline or an ignored error.
- **EN-001** (indeterminate): a spawn whose arguments or environment the reader
  cannot see, an entry point whose ordering it cannot read, a file it cannot
  decode, or an input that is not this rule's envelope. An unreadable entry
  point is reported only when the checkout has a spawn or trybuild use, for the
  same reason NC-008 is: there is otherwise nothing for a prefetch to protect.
  The rule says it does not know rather than guessing either way. A helper that
  starts cargo, is defined in test scope, and has no call site in the file that
  defines it — because another file calls it, or because nothing does — is also
  `unresolved`, since what another file's call adds is not visible to the
  reader. A helper defined in library code is left alone: its call sites are
  visible, and library code is outside the rule's scope.

A version or help probe is not a spawn: `cargo --version`,
`cargo kani --version`, `cargo help`, `cargo build --help` and `cargo build -h`
read no manifest and touch no network, while `cargo install --version 1.2.3`
carries a value and is real work. Fixture package sources are excluded — a
`cargo` inside one is the build under audit, not the code that starts it;
fixture *locks* are `nested-cargo-fixture-lockfiles`' business. This rule
therefore reports NC-007 and NC-008 only, and never NC-001 or NC-002.

Trybuild use counts under whatever name the manifest gives the crate. Cargo
renames a dependency with `key = { package = "name" }`, so
`tb = { package = "trybuild", version = "1" }` declares trybuild as `tb`; both
the manifest fact and a `tb::TestCases` reference in that package's test scope
are recognized. A `TestCases` path through a name the governing manifest does
not declare belongs to some other crate and is not evidence. The trybuild
package's plain name always counts, so a reference in a file whose manifest is
a virtual workspace root is still read.

Test scope follows the compiler, not just the attribute.
`#[cfg(test)] mod checks { mod helpers; }` builds `src/checks/helpers.rs` into
the test target although `mod helpers;` carries no attribute of its own, so a
cargo spawn there is reported too. A declaration gated by any other `cfg` is
outside this rule's judgement, because the reader cannot decide what that gate
compiles.

Two details decide whether a prefetch counts. Cargo accepts its global options
before the subcommand, so `cargo --locked fetch` and `cargo -q test` are read
as the commands they name rather than as unknown invocations. A nextest setup
script's `command` is split into argv and executed directly, with no shell
between: `cargo fetch --locked && cargo test` there runs `cargo` with the
connector among its arguments and fetches nothing, so only a single fetching
command proves the cache warm. A custom nextest profile inherits `default`
implicitly, or the profile it names in `inherits`, and the chain's setup
scripts merge, so a fetch declared on any profile in the chain counts. A
workflow fetch step guarded by an `if:` other than `success()` may not run at
all, and is not proof of the order.

A test step's own `if:` is read from the other side: could the step run
although the fetch before it failed? GitHub adds its implicit `success()` check
only when the condition names no status function, so
`success() && runner.os == 'Linux'` still waits for the fetch and is proof,
while `success() || github.ref == 'refs/heads/main'` runs on `main` after a
failed fetch and is reported `uncertain`. A condition that depends on a fact
the reader does not have, such as the branch, is `uncertain` rather than
guessed in either direction. GitHub matches expression function names without
regard to case, so `Success()` and `ALWAYS()` are read as the functions they
name; a name inside a quoted string is part of the text being compared, not a
call.

The rule ships at `warning` severity, so a finding is reported and the gate
continues. That lets the estate be surveyed and each repository fix its own
findings in its own order; set the `severity` parameter to `error` to block,
which is the intended end state. An envelope defect stays `error` whatever the
parameter says, because it means the rule could not run rather than that the
repository is unsafe.

A file that must reach the network is named in the `exemptions` parameter, with
its repository (`owner/name`, from the `origin` remote), the exact
repository-relative **file** path, a rationale and a review trigger. Both text
fields must be non-blank, and an exemption suppresses NC-007 and NC-008 only:
evidence the reader could not establish stays reported. The shipped defaults
record leynos/whitaker's `installer/src/builder.rs`, which builds its own copy
of the crate from crates.io — the behaviour the installer exists to prove.

### Auditing nested cargo fixture manifests

The `nested-cargo-fixture-manifests` rule keeps fixture dependencies updated:

```shell
concordat artefact rule run nested-cargo-fixture-manifests --repo /path/to/checkout
```

**NC-003** reports a `Cargo.toml` below the root that no workspace owns, and
that declares a registry dependency (itself, or in a workspace it roots), when
no `cargo` entry of `.github/dependabot.yml` covers its directory. Dependabot
reads only the directories it is told about, and `directory: "/"` covers the
root manifest alone, so list the fixture's directory or a glob that reaches it
(`/tests/fixtures/*`). Path, git and `workspace = true` dependencies have
nothing to update and draw nothing. With no Dependabot configuration every such
manifest is uncovered; a configuration that cannot be decoded is indeterminate.

A manifest left alone on purpose is named in the rule's `exemptions` parameter
with its repository (`owner/name`), directory, rationale and review trigger; a
blank rationale or trigger suppresses nothing. Six ship by default, for
rstest-bdd's derived `published-gpui-e2e` fixture, the vendored Telegram crypto
patch (axinite), the `feldera-size-of` (lille) fork, wireframe's independently
resolved `tests/feature_gate` package, combobulate's `verus-wiring-probe` and
rust-prover-tools' `kani_recipe` (recipe data, a copy of the pinned Kani
manifest). The rule ships at `error` severity (promoted from `warning` on
23 November 2026), so a finding fails the run; the default comes from the rule
package for every checkout, with no per-repository or CLI override. The audit
reads the working tree below the root, skipping hidden, `target`, `vendor` and
similar directories.

### Auditing the nextest configuration of compiler-spawning tests

The `nested-cargo-nextest` rule keeps compiler work inside tests bounded:

```shell
concordat artefact rule run nested-cargo-nextest --repo /path/to/checkout
```

When a Rust test spawns `cargo build` (or another compiling subcommand) or
`rustc`, a cold build inside a timed test looks like a hang. **NC-004** reports
a missing piece of `.config/nextest.toml`: a test group with `max-threads = 1`,
an override that places tests in it, a `slow-timeout` (in a profile or an
override) and a `global-timeout` (in a profile). **NC-005** reports a top-level
`tests/<stem>.rs` that spawns a compiler but is not named, by binary or test
function, in a serial group's override filter, so the group never holds it. A
`rustc` command with a version flag (`--version`, `-V`, `-vV`) or a `--print`
of a table that needs no compile (`sysroot`, `cfg`, `target-list` and similar)
compiles nothing and is not a spawn; `--print=link-args` and
`--print=native-static-libs` still are.

The scan is textual and conservative: only test code counts, `cargo metadata`
and similar do not, Python tests are left to pytest, and a helper under `src/`
or `tests/support/` is judged by the repository-level pieces alone. A test
bounded some other way is named in the `exemptions` parameter with its
repository, path, rationale and review trigger (a blank rationale or trigger
suppresses nothing). The rule ships at `warning` severity, so findings are
reported and the exit status stays 0; set the `severity` parameter to `error`
to enforce it. See the
[rule reference](../platform-standards/canon/lint-rules/nested-cargo-nextest/README.md)
for the precise scan.

### Auditing the CI wiring of nested cargo builds

The `nested-cargo-ci-wiring` rule keeps a child `cargo` on the job's warm cache:

```shell
concordat artefact rule run nested-cargo-ci-wiring --repo /path/to/checkout
```

**NC-006** reports a workflow that sets `CARGO_TARGET_DIR` to a per-run or
temporary path (`runner.temp`, the run id or number, the commit SHA, `mktemp`,
`/tmp`, a command substitution), whether in an `env` block or a `run` script,
unless the job it applies to is check-only (it runs cargo, every cargo command
is `check`, `clippy`, `fmt`, `metadata` or `tree`, and no script hands off to
`make`, a test runner, an interpreter or another script; an MSRV `cargo check`
job is the usual case), because a job with no nested build has no warm tree to
inherit. A workflow-level setting counts as harmless only when every job of the
workflow is check-only. The rule also reports a job whose `setup-rust` step sets
`export-rustc-wrapper: false` while `RUSTC_WRAPPER` is named nowhere in the
workflow or job. `setup-rust` exports the wrapper through `GITHUB_ENV` by
default, which reaches every later step, so the rule does not ask for a
job-level `env`. The opt-out is documented for nested builds such as trybuild
fixtures; scope the wrapper to the commands that should use it
(`RUSTC_WRAPPER="$SCCACHE_PATH" cargo test`) and the job passes. The
`temporary_patterns` and `exemptions` parameters tune the check; an exemption
names the repository, workflow and reason.

### Auditing a timed test that builds cold

The `nested-cargo-cold-build` rule finds timed tests that compile every
dependency inside their own deadline:

```shell
concordat artefact rule run nested-cargo-cold-build --repo /path/to/checkout
```

A test that starts a nested build pays for whatever the target directory does
not already hold. When nothing has filled it, the test body compiles the whole
dependency graph, runs out of time, and fails an assertion that was sound. The
timeout names the test and not the cold build, which makes it hard to diagnose.
leynos/rstest-bdd hit this in three tests (issue 910, fixed by pull request
916): none built into a temporary directory, and each was the first to fill a
shared or crate-local target. The rule asks for the fix up front instead of
detecting a cold build afterwards. It reports:

- **NC-009**: a command in test scope that compiles builds into a private
  target directory, one derived from a temporary directory (`tempfile::tempdir`,
  `TempDir`) or unique to the run, so no later run can reuse it. A fixed path
  under `env::temp_dir()` persists, so it is not private. The target is read
  from `--target-dir`, `CARGO_TARGET_DIR` and `CARGO_BUILD_TARGET_DIR`, last
  write winning, and a temporary working directory counts only when the command
  can inherit no target (an `env_clear()`, or a removal of both variables).
  Removing `CARGO_TARGET_DIR` alone proves nothing, because
  `CARGO_BUILD_TARGET_DIR` may still name a shared directory. A command that
  starts another program is read too when its chain sets a target variable,
  since that program builds through its own cargo.
- **NC-010**: a test source compiles in a timed test (a compiling `cargo`
  command, a `trybuild::TestCases` or `macrotest::expand` use, or a call to a
  helper the `compiling_calls` parameter names) and the repository declares no
  preparation outside it. A `cargo` command whose subcommand the reader cannot
  see counts only in a crate that visibly compiles elsewhere; otherwise it is
  indeterminate. Prepare the build in a nextest setup script that a
  `[[profile.*.scripts]]` rule selects for the test, or in a named preparation
  test in the same crate that stamps its artefacts, with the timed test
  refusing to run when the stamp is missing. The `preparation_gates` parameter
  names the preparation functions and test patterns; the defaults are
  rstest-bdd's (`ensure_prepared` and `nested_fixture_preparation`), and a
  repository with other names lists them there rather than taking an exemption.
- **NC-010 per pass**: a pass of the Makefile's `test` target (an unfiltered
  `cargo nextest run` or `cargo test`) that no preparation of its own flags
  precedes. A repository that prepares the first pass and runs a second with
  other features (rstest-bdd's `--no-default-features` leg) leaves the second
  pass to compile cold. A preparation warms a pass only when its package
  selection, features, target, profile and `RUSTFLAGS` are equal, and it must
  be certain to run first. A compile alone (`--no-run`, `build`) does not warm
  `trybuild` or `macrotest`, which build in their own directory, so a
  repository with either needs a real run of the nested-build tests before the
  timed pass, as whitaker's `make warm-test-builds` does. A preparation that
  exists only inside the suite, under the harness's own timeout, is a warning
  whatever `severity` says. The package README lists the exact forms the reader
  models.
- **NC-010, the prepared folder left** (indeterminate): in a crate that
  declares a preparation gate or test, a test takes `CARGO_TARGET_DIR` away
  from a child process and calls no gate, so a child that builds does so in an
  unprepared folder. Keep the child in the prepared folder, or pass it the
  folder the gate prepares and call the gate, or ask `cargo metadata`, which
  builds nothing. Calling the gate alone leaves the child's folder cold.
- **NC-015** (always a warning): a test target that runs a compiling `cargo`
  command also fixes its own wall-clock limit, which counts the wait for a
  compile slot. A target whose preparation leaves the compile warm is not
  reported. Move the compile into preparation, or observe the result without
  compiling.
- **EN-001** (indeterminate): a compiling command sets its target from a value
  the reader cannot follow, such as a function in another file, or a file could
  not be decoded. The rule says it does not know rather than guessing.

Both checks are `warning` in the shipped parameters, so the estate is surveyed
before the rule blocks; `severity: error` promotes them. An exemption names a
repository, an exact file, a rationale and a review trigger, and suppresses
NC-009, NC-010 and NC-015 for that file only.

### Auditing why a test spends a real compile

The `nested-cargo-test-builds` rule asks a question the other nested-cargo
rules leave open: should the test compile at all?

```shell
concordat artefact rule run nested-cargo-test-builds --repo /path/to/checkout
```

A real compile is worth its cost when the build is the thing under test. It is
not when it only feeds test machinery: leynos/rstest-bdd had a test that built
a scratch crate with `cargo` just to show that its compile counter and report
writer handled a real count, and it failed under load (pull request 989 deleted
it). A repository with real compiles in its tests lists each builder in
`.concordat-nested-builds.toml` (a file at the repository root, because
`.concordat` is itself the enrolment file):

```toml
[[builder]]
path = "tests/ui.rs"
subject = "compiler-diagnostics"
covered_by = "nextest-setup"
```

`function` is optional; leave it out to cover every builder in the file. The
`subject` is one of a closed list (`compiler-diagnostics`, `macro-expansion`,
`generated-code`, `cargo-behaviour`, `packaging`, `build-script`, `product-cli`,
`dependency-graph`), and `covered_by` is `make:<goal>`, `nextest-setup` or
`test:<name>`. The rule reports:

- **NC-011**: a builder in test scope (a `cargo` or `rustc` spawn, a trybuild or
  macrotest suite, a `cargo_metadata::MetadataCommand`) with no declaration, or
  a declaration that matches no builder.
- **NC-012**: a declaration whose subject is the test infrastructure
  (`test-harness`, `evidence-writer`, `timeout-machinery`, `preparation-stamp`,
  `compile-counter`), or a function that writes a scratch manifest into a
  temporary directory, builds it and uses a name in `harness_paths`. No
  exemption reaches it; give the harness a synthetic input.
- **NC-013**: a declared warm-up that does not resolve: `make:<goal>` must be a
  goal `test` depends on, directly or through other prerequisites, and Make
  must order it first (it does not order sibling prerequisites, so a sibling
  that may start the tests has to depend on the goal too); `nextest-setup` must
  select every binary built from the file; `test:<name>` must be an existing
  function. A warm-up the reader cannot prove is indeterminate, not a pass: a
  goal that `test` only calls through `make` in a recipe, an unordered sibling,
  or a Makefile with an include, `.ONESHELL`, a double-colon rule, a target
  with two recipes or a variable prerequisite.

A spawn the reader cannot see (`sh -c`, a spawn a macro generates, a helper
that returns a `Command` whose call site is in another file) is indeterminate,
never guessed; a helper that runs cargo itself is an undeclared builder. The
rule ships at `warning` severity; `severity: error` promotes it.

### Auditing pull-request run cancellation

The `pr-run-cancellation` rule keeps a pull request from paying for superseded
runs:

```shell
concordat artefact rule run pr-run-cancellation --repo /path/to/checkout
```

Every push starts a run against the same ref. GitHub's default concurrency
queue already replaces an older pending run with the newest one in the group
even when `cancel-in-progress` is false, but a run that is already executing is
left alone, so the newest push waits behind it and paid work continues on a
commit nobody will merge. **RC-001** requires a cancelling `concurrency` block
in every workflow triggered by `pull_request` or `pull_request_target`, at
workflow level or on every job not disabled with `if: false`, for every
pull-request event the workflow declares. **RC-002** requires every cancelling
block's `group` to name the pull request inside a `${{ ... }}` expression.
`github.event.pull_request.number` keeps different pull requests apart;
`github.head_ref` is accepted as a marker, but it is the source branch name
rather than a unique pull-request identity, so two forks using the same branch
name share a group. A marker written as literal text, including inside a quoted
string literal, used as a comparison operand, spelled as the prefix of a longer
property name such as `github.head_ref_name`, or handed to a function that
returns something else, such as `contains(github.head_ref, 'release')`, is part
of a constant group and does not count, and an operator applied to any
enclosing call replaces the value, whether the call discards it, as in
`contains(format('{0}', github.head_ref), 'release')`, or renders it, as in
`format('{0}', format('{0}-{1}', github.head_ref, 'ci') == 'release')`.
Negation and conjunction replace the value too, so `!github.head_ref` and the
left operand of `&&` do not count. `format` counts only where its literal
template renders that argument's replacement index:
`format('ci-{0}', github.head_ref)` names the pull request, and
`format('ci', github.head_ref)` does not. A marker passed to a call the rule
does not recognize, one in the separator argument of `join`, whose contribution
depends on how many elements the array holds, or one rendered through a
`format` template the rule cannot read, is indeterminate. A static index such as
`github['head_ref']` counts as the property it names. A group built from a
value that changes between pushes, such as `github.run_id`, `github['run_id']`
or `github.sha`, does not cancel because the next push's run never shares it.
Such a value only counts where the expression renders it, so
`format('ci-{0}', github.head_ref, github.run_id)` is stable, while
`format('ci-{0}-{1}', github.head_ref, github.run_id)` is not. A run value
guarded by a `&&` in its own argument counts only when that guard can render
it, so `format('{0}-{1}', github.head_ref, false && github.run_id)` is a
constant group while the same expression with `true` is not, and a run value
behind a constant-first fallback in its own argument, as in
`format('{0}', 'ci' || github.run_id)`, is not part of the value either. Every
branch a pull request can select must name the pull request: the documented
`github.head_ref || github.run_id` shape is accepted because `github.head_ref`
is non-empty on a pull request, so the fallback is never selected, and
`github.head_ref || fromJSON(github.head_ref)` is accepted for the same reason.
A branch that is provably falsy is skipped too, so `false || github.head_ref`,
`'' || github.head_ref` and `format('{0}', false || github.head_ref)` still
name the pull request, while `'ci' || github.head_ref` does not. An
unrecognized call in a fallback the pull request can reach, such as the
`fromJSON` branch of
`github.event_name == 'push' && github.head_ref || fromJSON(github.head_ref)`,
leaves the identity unreadable and is indeterminate. Each declared event is
judged on its own, so one expression body may name the pull request for
`pull_request` and another for `pull_request_target`. A branch guarded by a
`github.event_name` comparison is judged against every pull-request event the
workflow declares, so `github.event_name == 'pull_request' && github.head_ref`
is selected on a `pull_request` run, while
`github.event_name == 'push' && github.head_ref || 'ci'` falls through to the
constant `ci`, and `github.event_name == 'push' && github.head_ref` alone
renders a boolean. A workflow that also declares `pull_request_target`
therefore fails the `pull_request`-guarded shape, because that guard selects
`ci` on the other event's run. A guard that excludes every declared event skips
the branch it protects, so
`github.event_name == 'push' && github.head_ref || github.run_id` selects the
run id on a `pull_request` workflow and the group varies. Any other `&&` chain
is judged by what the rule can prove about every guard in it: a literal `false`
anywhere makes the whole conjunction a constant, so
`github.ref && false && github.head_ref` does not name the pull request, while
a reference GitHub always resolves to a non-empty string (such as `github.ref`,
`github.sha` or `github.event_name`) selects the value after it, as
`github.ref && github.head_ref` does. Such a conjunction never falls through,
so the fallback in `github.ref && github.head_ref || 'ci'` is unreachable and
the group is compliant. A guard the rule cannot prove truthy or falsy, such as
`github.event.pull_request.title && github.head_ref` or
`github.ref == 'refs/heads/main' && github.head_ref`, makes the group
indeterminate. The chain is read in full wherever it sits, including inside a
call argument, so `format('{0}', false && github.head_ref)` names nothing, and
behind an event guard, so
`github.event_name == 'pull_request' && false && github.head_ref` names nothing
either. Every enclosing argument is read, so an outer guard also decides an
inner call: `format('{0}', false && format('{0}', github.head_ref))` names
nothing, while `format('{0}', github.ref && format('{0}', github.head_ref))`
does. A `||` nested inside a call argument is that argument's own fallback, so
a value that changes between runs beside it leaves the group unreadable, and
the workflow is reported indeterminate. That fallback does not reach a later
argument, so `format('{0}-{1}', github.workflow || 'ci', github.head_ref)`
still names the pull request. A block is judged on the events it actually
cancels, so a conditional block with a constant group is reported even though
RC-001 also fires for the events it leaves alone. An unreadable identity is
judged the same way: a call the rule cannot classify on an event the block does
not cancel does not make the cancelling event's constant group indeterminate.
Workflow-level and job-level groups are checked independently, because GitHub
applies both. A job is covered for an event when either level cancels it, so a
workflow block that cancels `pull_request` runs and a job block that cancels
`pull_request_target` runs cover that job for both. A job disabled with
`if: false` is ignored by both checks: it needs no block of its own, and a
block it does declare is not read, so an unreadable group there reports neither
a defect nor an indeterminate verdict and cannot suppress RC-001 for the jobs
that do run. The reference shape is:

```yaml
concurrency:
  group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.run_id }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
```

A workflow that also runs on `push`, a schedule or a dispatch must fall back to
`github.run_id`, as above. A shared fallback such as `github.ref` puts every
push to `main` in one group, and GitHub replaces a pending run in a group with
a newer one even when `cancel-in-progress` is false, so an intermediate commit
gets no run. RC-002 reports a cancelling block in such a workflow whose group
does not carry `github.run_id`. A pull-request-only workflow is not affected.

That event test covers `pull_request`. A workflow triggered by
`pull_request_target` evaluates it false there, so the rule does not count it
as cancelling that event's runs. Test that event too:

```yaml
cancel-in-progress: ${{ github.event_name == 'pull_request' || github.event_name == 'pull_request_target' }}
```

`github.head_ref` is the source branch name, not a unique pull-request
identity: two pull requests from different forks can both use a branch called
`feature`, and they then share a group. A repository that accepts fork pull
requests and must not cancel one fork's run against another's should name the
pull request by number, as the reference shape above does. Naming the pull
request is necessary but not sufficient for isolation: GitHub concurrency
groups are repository-wide, so two workflows, or two jobs with their own
concurrency blocks, that build the same group cancel one another's runs. The
reference shape's `github.workflow` prefix separates workflows, and a job-level
block needs its own discriminator. A pull-request number plus a workflow or job
discriminator avoids both the fork collision and cross-workflow cancellation.
RC-002 requires only the pull-request identity and does not demand a
discriminator.

`cancel-in-progress: true` or a trimmed, case-insensitive `"true"` cancels. An
expression cancels unless the rule can prove it false for the run that matters.
A trimmed literal-false expression (`${{ false }}`) does not cancel, and
neither does an expression that is nothing but `github.event_name` tests when
the declared event fails them: `${{ github.event_name == 'pull_request' }}`
cancels a `pull_request` run and not a `pull_request_target` run, while the
two-event guard above cancels both. The declared event also proves a `&&`
conjunction false when its guard is an event test that excludes that event,
because `&&` short-circuits: `${{ github.event_name == 'push' && true }}` and
`${{ github.event_name == 'push' && false }}` do not cancel a `pull_request`
run, and neither does a `||` chain whose every branch is an event test that
excludes it, such as
`${{ github.event_name == 'push' || github.event_name == 'schedule' }}`.
Everything else keeps the conservative reading: the rule does not evaluate
arbitrary expressions, so a provably false value in a shape it cannot settle,
such as `${{ contains(github.event_name, 'push') || false }}`, is treated as
cancelling rather than reported. An absent value, `false`, `"false"` and the
string shorthand do not cancel. A workflow triggered only by push, schedule or
`workflow_call` is not audited. A workflow whose document, trigger, concurrency
shape, nested-fallback group or unrecognized call cannot be read is
indeterminate (**EN-001**) rather than passing. Both clauses ship at `warning`
so the estate can be surveyed first; `severity: error` promotes them. An
exemption names a repository and an exact workflow, or a whole repository, with
a rationale and a review trigger; a blank field suppresses nothing, and an
exemption never suppresses indeterminate evidence. See the
[rule reference](../platform-standards/canon/lint-rules/pr-run-cancellation/README.md).

### Auditing tool acquisition

The `tool-acquisition` rule keeps CI from compiling a tool it merely consumes.
Run it with `concordat artefact rule run tool-acquisition --repo <checkout>`.

**TA-001** reports a command whose command word is `cargo install` and that
names a tool to consume, in a workflow or composite-action `run:` body, a
Makefile recipe or a script. A source build costs a compile on every run (two
to four paid runner minutes for `merman-cli`), and `--locked`, `--version` and
`--git` neither raise nor suppress the finding: an exactly versioned build
still compiles. The finding names the location, the tool and the shared-actions
action that replaces the command: `install-nixie` for `merman-cli`, `merman` and
`nixie`; `install-mdtablefix`; `install-makeutil`; `install-nfpm`; and
`install-tool` or `cargo binstall --no-confirm --locked <tool>` for any other
tool. A handwritten `cargo binstall` of a tool that has its own action is
reported too, because the action carries the pin, the verification and the
cache; a generic `cargo binstall` is the sanctioned route. Whitaker's tools
(QG-002) and the Kani and Verus installers (PT-002) belong to their own rules
and are not reported again here. The sensor anchors on the command word, so an
indented, chained, `if`-guarded or recipe-prefixed install is reported and an
`echo`, a quoted argument or a comment that merely mentions it is not.
`cargo install --path <dir>` builds the repository's own crate from the
checkout and is exempt, as is the `.github/actions` directory of
`leynos/shared-actions`, which implements the routes. A file that installs the
repository's own published crate by name needs an `exemptions` entry naming the
repository and the exact path, with a rationale and a review trigger; a blank
field suppresses nothing, and an exemption never suppresses a surface the
reader cannot decode, which is indeterminate, not a pass. A `--path` outside
the checkout (absolute, home-relative or climbing out with `..`) is a consumed
tool, not the repository's own crate. TA-001 and TA-004 ship at `warning`
severity; `severity: error` promotes them.

**TA-005** reports, as an error, a workflow or composite-action step that
installs Mermaid CLI (`mmdc`), directly or on demand through `npx`, `bun x` or
`pnpm dlx`. Delete the step; do not repair its browser download. Diagram checks
need only the shared-actions `install-nixie` action and
`nixie --renderer merman`, so the finding stands even when the job already uses
that action. A job that needs behaviour Merman cannot provide takes a
`mermaid_cli_exceptions` entry, which covers one named step and states the
missing behaviour, the reason for the browser and a review trigger. See the
[rule reference](../platform-standards/canon/lint-rules/tool-acquisition/README.md).

### Auditing prover tooling

The `rust-prover-tooling` rule holds a repository that uses Kani or Verus to
the estate's one way of getting them:

```shell
concordat artefact rule run rust-prover-tooling --repo /path/to/checkout
```

**PT-001** requires one `rust-prover-tools` pin, equal to the estate's
(`prover_tools_ref`). **PT-002** refuses a workflow step that installs a prover
itself, directly or through a `make` target whose prerequisites install; a step
that only runs proofs on an installed toolchain passes. **PT-003** requires the
shared `install-prover-tools` action to be pinned by a full SHA. **PT-004**
refuses local installer scripts and **PT-005** tests of prover installation.
**PT-006** requires a repository that holds proof code (`#[kani::proof]`
harnesses, `verus!` blocks, or a proc-macro crate that generates harnesses,
read from the Rust sources with a parser) to have a workflow step that runs the
proofs, directly, through a `make` target or script, or through a prover-named
`make` target after the shared install. Proof code that nothing runs is a
comment, and PT-006 cannot be waived: run the proofs or remove the code. A
repository that stays on another pin on purpose records an exception in
`.concordat` under `language.rust.prover_tools.exceptions`, naming the clauses
(PT-001, PT-002, PT-004), the `pin`, a decision `record`, a rationale and a
review trigger; it holds while that pin is the pin in the checkout. See the
[rule reference](../platform-standards/canon/lint-rules/rust-prover-tooling/README.md).

### Auditing Rust development build storage

The `rust-dev-build-footprint` rule keeps default development builds small:

```shell
concordat artefact rule run rust-dev-build-footprint --repo /path/to/checkout
```

Set `incremental = false` and `debug = 0` under `[profile.dev]` in each
governed workspace manifest or Cargo configuration. The rule checks package and
build-script overrides, compiler flags, nested configurations, and Cargo's
global incremental override, so an apparently small base profile cannot hide
larger effective settings. The `-g` compiler alias also enables debug
information. Exact `workspace.exclude` paths are audited as standalone crates;
ordinary member profiles remain governed by their workspace. Explicit release
and custom profiles remain outside its scope.

For dated nightly pins from 2025-06-26 through 2026-07-18, configure Cargo's
`[unstable] no-embed-metadata = true`. From 2026-07-31 onward, use
`[unstable] embed-metadata = false`. Cargo must coordinate full metadata
emission: raw `-Zembed-metadata=no` rustflags can break build-script
dependencies and are rejected. The native setting covers all targets. The
intervening 2026-07-19 through 2026-07-30 window and other unknown support are
indeterminate; stable/beta pins are exempt because stable Cargo ignores
unstable settings. The nearest repository pin is selected, with
`rust-toolchain` taking precedence over `rust-toolchain.toml` in the same
directory. Shadowed ancestor pins do not contribute errors. The audit uses
repository files alone and needs only `conftest`, with no compiler, network
access, or live build required. See the
[rule reference](../platform-standards/canon/lint-rules/rust-dev-build-footprint/README.md)
for support boundaries, accepted spellings, and examples. Changing settings
does not remove existing build artefacts.

### Auditing the Rust build defaults

The `rust-build-defaults` package audits the estate's build standard:

```shell
concordat artefact rule run rust-build-defaults --repo /path/to/checkout
```

It reads the files Cargo and rustup auto-discover, and the Makefile and
workflows whose builds replace them, so it needs `conftest` and `makeutil` on
`PATH`. Four clauses read the configuration:

- the parallel `rustc` frontend is carried by every `rustflags` source, where
  `rust-toolchain.toml` pins a nightly channel;
- the `mold` linker is named in a source that applies on Linux, and in no
  source that reaches beyond Linux;
- the sources are repeated rather than merged, because Cargo replaces one with
  another instead of combining them. Backend flags in a target-specific source
  remain local to that target, whereas a backend named by `[build].rustflags`
  is a build-wide default and must survive each target source that replaces it;
- the codegen backend follows the `cranelift_policy` parameter. LLVM is the
  standard and Cranelift an allowed, unrecommended opt-in (ADR-0004, review on
  14 May 2027), so by default (`optional`) the rule asks for neither the
  backend nor an exception and does not flag a Cranelift selection. Disable
  Cranelift by commenting out its selection, not by deleting it: a commented
  line is no selection. A repository that still configures Cranelift is held to
  BD-005, BD-007 and BD-008. The value `forbidden` makes any Cranelift
  selection a BD-004 finding (use it to find selectors), and `required`
  restores the earlier clause described next.

Under `required` the backend clause accepts two states. Configure the backend
where the repository's own suite passes under it:

```toml
[unstable]
codegen-backend = true

[profile.dev]
codegen-backend = "cranelift"
```

Where the suite fails under it, record the exception instead: a section in
`docs/developers-guide.md` whose heading names the backend, naming the failing
tests and the toolchain the measurement was taken on. The audit checks that the
section names the channel `rust-toolchain.toml` pins, so bumping the pin past
the measurement reports that the recorded state no longer covers the pinned
toolchain. Clearing that is a line in the section saying what the pin is now
and whether a fresh measurement was taken; the audit does not claim to know
whether one is owed. A repository with neither the backend nor an exception is
noncompliant.

Note that a package override beneath the profile is not the profile's default:
Cargo applies `[profile.dev.package."serde"] codegen-backend` to that package
alone.

Both the document list and the heading keyword are rule parameters, so a
repository that records the exception elsewhere can be accommodated without
changing the policy. So are the two flags, the backend name, and the platform
list that makes the linker clause applicable.

Three more clauses read the builds that replace those defaults:

- **BD-007** — where Cranelift is the development default, every
  `cargo llvm-cov` run, in a Makefile recipe or a workflow step, selects LLVM,
  because coverage instrumentation is LLVM-only. So does a build without
  `--release` in a release- or tag-triggered workflow. Prefix the command with
  `CARGO_PROFILE_DEV_CODEGEN_BACKEND=llvm`, export it, or pass `--profile` for
  a profile that selects `llvm`. Where the test profile also selects Cranelift,
  set `CARGO_PROFILE_TEST_CODEGEN_BACKEND=llvm` too, because the dev-profile
  override leaves tests on Cranelift and coverage instrumentation then fails. A
  shared-actions `generate-coverage` step needs nothing: it selects LLVM
  itself. For a coverage command selecting the release profile, a root-manifest
  release backend of LLVM proves that profile uses LLVM; an explicit Cranelift
  backend is noncompliant. A package-level Cranelift override, or a relevant
  manifest fact that is unavailable or malformed, leaves the LLVM selection
  `indeterminate`. A package-level LLVM override does not prove the profile's
  default backend. BD-007 checks package overrides for the selected profile in
  both root `Cargo.toml` and `.cargo/config.toml`; profile-level LLVM alone
  cannot prove coverage if a relevant package override is unresolved or selects
  Cranelift.
- **BD-008** — a Makefile recipe reachable from `lint`, `test`, `typecheck` or
  `build` that assigns `RUSTFLAGS` restates `-Zthreads=8` (on a nightly
  toolchain only) and the `mold` linker flag (where the build targets Linux).
  An assigned `RUSTFLAGS` replaces every `rustflags` source, so
  `RUSTFLAGS="-D warnings"` alone turns the standard off for that gate.
  netsuke's `GATE_RUSTFLAGS` is the reference shape.

  A directly invoked, installer-managed `whitaker` binary is the exception to
  retaining those development flags: its toolchain is separate from the
  repository's Cargo build. The audit requires one statically known `RUSTFLAGS`
  boundary for that route and rejects development frontend, Cranelift, or
  `mold` flags there, including encoded flags and explicit development/test
  profile overrides. Missing or unresolved values, multiple possible
  assignments, or a separate Cranelift profile backend are `indeterminate`.
  Only a recognized direct `whitaker` invocation receives this treatment; an
  unknown wrapper or executable substitution does not. This checks explicit
  Make and Cargo configuration facts. It does not inspect the caller's ambient
  environment or prove the suite's runtime backend. Ordinary Cargo commands and
  test runners remain subject to the fast flag requirement.
- **BD-009** — a workflow step that runs `cargo build`, `check`, `clippy`,
  `doc`, `nextest` or `test` directly with `RUSTFLAGS` set carries the same
  flags: `-Zthreads=8` unless the step runs a non-nightly toolchain, and the
  `mold` linker flag only when the job runs on a literal Linux runner
  (`ubuntu-*`, `ubicloud-*` or a `linux` label). shared-actions `setup-rust`
  sets it to `-D warnings` by default for every later step; pass
  `rustflags: ''` to leave the configuration in charge, or a value carrying the
  fast flags.

A Makefile `makeutil` cannot fully parse makes BD-007 and BD-008
`indeterminate` rather than passed; the other clauses still report.

A workflow file that does not decode (invalid YAML, not UTF-8 text, or not a
mapping) is reported as `indeterminate` under BD-009, naming the file and that
category; the file is never skipped silently.

Upgrading to rule 0.2.0: a repository that passed 0.1.1 can now fail or report
`indeterminate`, because BD-007 to BD-009 read the Makefile and the workflows,
which 0.1.1 never opened.

- Install the pinned `makeutil` on `PATH` beside `conftest`; the command now
  needs it for any checkout that has a root `Makefile`, even one whose
  configuration alone would have passed.
- Where Cranelift is the development default, add the LLVM selection to every
  `cargo llvm-cov` recipe or step and every non-`--release` build in a release-
  or tag-triggered workflow (BD-007), and the test-profile override where the
  test profile also selects Cranelift.
- Restate `-Zthreads=8` (nightly toolchains only) and the `mold` linker flag
  (Linux builds only; a literal Linux runner for BD-009) in every gate recipe
  that assigns `RUSTFLAGS`, or in the workflow step that sets it, or let the
  Cargo configuration decide by leaving `RUSTFLAGS` unassigned (BD-008 and
  BD-009). For a shared-actions `setup-rust` step, pass `rustflags: ''` or a
  value that carries the flags.
- A Makefile `makeutil` refuses, or a gate that delegates through `-C`, `-f` or
  a computed target, is `indeterminate`, not compliant. Write the delegation
  literally, as `$(MAKE) target`, to have it followed.
- Clauses BD-001 to BD-006 read the same files as before, so their verdicts do
  not change.

Upgrading to rule 0.3.0: a repository can pass where 0.2.1 reported BD-008 or
report where it did not, in the two Whitaker cases below.

- An installer-managed Whitaker that follows `cd`, `unset` or an environment
  assignment in an `&&` chain is now recognized as an isolated route, and
  judged as one (development flags on it are contamination). A recipe that
  first changes into the parent of the checkout (`cd ..`,
  `cd "$(dir $(CURDIR))"`) no longer reads as unproved when the checkout's
  `.cargo/config.toml` selects Cranelift, because Cargo never discovers that
  file from there. The working directory is tracked in order, so
  `cd crates && cd ..` is back in the checkout and does not count. A Cranelift
  selection in the root `Cargo.toml` still does.
- A repository whose fast route is explicit and kept out of Cargo's
  auto-discovered configuration on purpose (cuprum's `make dev-*` fragment,
  ADR-012) records the exception in `.concordat` under
  `language.rust.build_defaults.exceptions`: the `clauses` it waives, the
  `route` (a Cargo configuration carrying `-Zthreads=8` in every `rustflags`
  source and the Linux linker), the `adr` that records the decision, a
  `rationale` and a `review_trigger`. The route must be a configuration Cargo
  can load, and the linker must be named only in sources that apply to Linux
  alone (`cfg(unix)` also reaches macOS). BD-010 reports an exception whose
  route, record, rationale or trigger is missing, or that names a clause outside
  `waivable_clauses`, and the clauses keep reporting until it is substantiated.

### Auditing the spelling gate

The `spelling-config-baseline` package audits a checkout's spelling gate
against typos-config-builder's 0.1.x design, using `leynos/cuprum` as the
reference wiring:

```shell
concordat artefact rule run spelling-config-baseline --repo /path/to/checkout
```

It applies when the checkout has any part of a spelling setup (a `spelling`
target, `typos.toml`, `typos.local.toml`, vendored machinery, or a workflow
that mentions Typos), and reports:

- **PD-007**: a recipe reachable from `spelling` runs
  `typos-config-builder gate`, through `uvx` or `uv tool run` with `--from`
  naming the builder repository at a release tag at or above `v0.1.3`, and its
  exit status reaches Make. A commit or branch pin, `--check`, the render-only
  default command, and a direct Typos run are each reported.
- **PD-008**: no `TYPOS_VERSION`, `PATHSPEC_VERSION` or builder commit
  variable, and no `spelling-helper-test`, `spelling-phrase-check` or
  `spelling-config` target.
- **PD-009**: no vendored generator, `typos_rollout*` script, phrase-check
  script, or their tests.
- **PD-010**: no workflow runs Typos directly or drift-checks `typos.toml`;
  CI runs `make spelling`.
- **PD-011**: `.gitignore` ignores `.typos-oxendict-base.json` and
  `.typos-oxendict-base.toml`, with the last matching pattern deciding as in
  Git, so a later `!` pattern unignores the cache.
- **PD-012**: `typos.local.toml` exists and declares `schema = 1`.
- **PD-013**: `AGENTS.md` carries typos-config-builder's spelling block,
  copied verbatim from the pinned release's `docs/agents-md-spelling.md`
  between its `typos-config-builder:agents-md` markers, and gives no other
  `make spelling` or `typos.toml` guidance outside it.

`typos.toml` is regenerated on every run and is never checked for drift. The
builder release is pinned, but the shared dictionary it reads is live, so an
edit to it reaches every repository on its next run.

### Auditing the YAML lint gate

The `yaml-lint-baseline` package audits how a checkout lints its YAML and
GitHub Actions workflows:

```shell
concordat artefact rule run yaml-lint-baseline --repo /path/to/checkout
```

It applies when the checkout has any YAML file, and reports:

- **YL-001**: a recipe reachable from `lint` runs `yamllint --strict` over a
  `git ls-files` list that names `*.yml` and `*.yaml`, and its exit status
  reaches Make. Write it as
  `git ls-files -z '*.yml' '*.yaml' | xargs -0 -r $(YAMLLINT) --strict --`, or
  buffer the listing in a temporary file (see below). `-d`, `--config-data` and
  `--no-warnings` are reported.
- **YL-002**: a recipe reachable from `lint` runs actionlint with a binding
  exit status, and does not switch off its shellcheck integration with an empty
  `-shellcheck=`.
- **YL-003**: `.yamllint-estate.yml` is the canonical estate base, copied
  verbatim from `canon/lint/yaml/`. `.yamllint.yml` extends it and sets only
  `extends` and `ignore`; a local `ignore` replaces the base's, so a repository
  restates any base pattern it still needs. `.yamllint` and `.yamllint.yaml`
  are reported, because yamllint reads them before `.yamllint.yml`.
- **YL-004**: `.github/actionlint.yaml` lists `ubicloud-*` under
  `self-hosted-runner.labels`.
- **YL-005**: every CI job that runs `make lint` first uses
  `leynos/shared-actions/.github/actions/install-yaml-lint`, pinned to a full
  commit SHA, and no step installs yamllint, actionlint or shellcheck by hand
  or lints through a third-party action. A job that calls a reusable workflow
  makes the absence of a lint job indeterminate.

A recipe may instead buffer the listing in a temporary file, so the linter runs
only after Git has enumerated the whole tree:

```make
yamllint:
	@tmp=$$(mktemp) || exit 1; \
	trap 'rm -f "$$tmp"' EXIT; \
	git ls-files -z '*.yml' '*.yaml' >"$$tmp" && \
	xargs -0 -r $(YAMLLINT) --strict -- <"$$tmp"
```

The guarded form is accepted only with one `mktemp` invocation under
`|| exit N` where `N` makes the recipe fail (plain arguments such as
`-t yaml.XXXXXX` are allowed, but a separator, redirection or expansion inside
the substitution is not), the same shell variable on both redirections, `-z` and
`-0` keeping the listing NUL-delimited, `&&` so a failed enumeration cannot
reach the linter, and no trap other than the `rm -f` cleanup (which may be
omitted). `N` must be 1 to 255, because a shell keeps the low eight bits of an
exit status and `exit 256` succeeds, and a `;` must follow it: with
`mktemp || exit 1 git ls-files ...`, Git is part of the `exit` argument list,
so a successful `mktemp` skips the whole list and a failed one makes the shell
refuse the extra arguments and continue; either way the target can succeed
without enumerating anything. The `mktemp` arguments are the file-creating
forms only, because `mktemp -d` makes a directory the listing cannot be written
through. A Makefile that sets `.ONESHELL` is indeterminate, because the
target's status is then its last line's and a later line can hide a failed
enumeration or lint. The pathspecs must be whole arguments after one matching
outer quote pair is removed, so `*.yml.bak` does not count as `*.yml`, nested
quoting such as `"'*.yml'"` is refused, and a wildcard must be quoted so the
shell does not expand it first. `git ls-files` may use only `-z`,
`-c`/`--cached` and `--full-name`, and `-z` must come before `--`, since after
it every word is a pathspec and Git writes newline-delimited names. The command
word must end at the tool name, at a blank or a shell metacharacter, so
`yamllint-helper` and `yamllint+helper` are different executables; the same
rule applies to the `mktemp` in the guard, so `mktemp-helper` cannot stand in
for it. `xargs` may use only `-0`/`--null`, `-r`/`--no-run-if-empty`, `-n`,
`-L`, `-P` or `-s` with a numeric operand, `-t`/`--verbose` and `-x`/`--exit`;
anything else is refused, because `-a`/`--arg-file` reads another list,
`-d`/`--delimiter` replaces the NUL delimiter, `-I`/`-i`/`--replace` stops the
names being appended, and `--help`, `--show-limits` and `--version` exit
without running the linter. An option's operand is read where it stands, so
`xargs -P -0` takes `-0` as the parallelism count and is refused. `xargs`
options must be spelled in full, since `getopt` accepts abbreviations and
grouped short options such as `-raother.list`, and the shell removes quotes from
`--"help"`. The piped form also needs `-0` or `--null`. A `--` must appear
among the linter's arguments in both forms, because a tracked file can be named
`-v/notes.yml` and yamllint would read it as its own option and print a version
instead of linting. A `<` is refused for the same reason: `</dev/null` applies
to `xargs`, which then reads no names and lets `-r` exit zero. The producer
must start a command, so `true || git ls-files ... | xargs ...` describes a
pipeline the shell never runs, and neither does one shown inside a quoted
argument. A leading `LC_ALL` or `LANG` assignment, a subshell opened at the
recipe start or after `;` or `&`, and the usual recipe prefixes are command
positions too, and remain valid; a subshell directly after any pipe is not,
because a skipped subshell must not count, and another assignment such as
`GIT_INDEX_FILE` is refused because it changes which index Git reads. The
`--strict` flag is read from the fed invocation, and that invocation must be
the one whose exit status reaches Make, so a second
`yamllint --strict good.yml` does not make an unfed invocation compliant; a
`--strict` written after `--` is a file name, not an option. An actionlint
argument with a `$$` expansion, such as `-shellcheck="$${SHELLCHECK}"`, is
reported as indeterminate, because an empty value switches the integration off
exactly as an empty literal would. Tool arguments in both forms must be plain
words. The shell expands them before the command runs, so `$((tmp=0))` can
point the redirection at another file and `$${YAMLLINT_FLAGS}` can add `--help`
to the fed invocation. A whole `$(VAR)` the policy cannot resolve stays visible
and is reported as indeterminate. Quotes are refused because the shell removes
them, turning `--strict --"help"` into `--help`; `#` is refused because it
starts a comment that can swallow the redirection; glob characters are refused
because an unquoted `--*` expands to a file name such as `--help`; and a tool
name must end at a blank, so `actionlint; echo done` has no actionlint
arguments and `yamllint+helper` is a different program. A backslash-newline
continuation is read as the one shell line Make passes it as: it separates
words only when a blank or separator already precedes the backslash or blanks
follow the newline. A continuation inside a word joins its neighbours, so
`'*.yml'` and `'*.yaml'` separated only by a backslash-newline form the one word
`*.yml*.yaml`, and such a recipe is refused. A recipe that only prints
`--version`, `--help` or `--list-files` lints nothing, and an option spelling
outside the set the policy reads is refused, because `argparse` accepts any
unambiguous prefix: `--he` and `--vers` reach those informational flags. `$$`
is shell syntax rather than a Make variable, so `$$(mktemp)` is not reported as
unresolved.

yamllint must run from the repository root, because it resolves `extends:`
against the current directory.

### Auditing the uv gate

The `uv-gate-baseline` package audits how a checkout reaches uv, against the
vendored `uv_gate.py` helper (see the shared-actions users' guide for the
helper itself):

```shell
concordat artefact rule run uv-gate-baseline --repo /path/to/checkout
```

It applies when the checkout uses uv (a recipe, workflow or action that runs
it, a `uv.lock`, or the helper) and reports:

- **UV-001**: `scripts/uv_gate.py` exists and matches a canonical digest.
- **UV-002**: nothing assigns `UV_CACHE_DIR` or `UV_TOOL_DIR`, in the Makefile,
  workflows, or composite actions.
- **UV-003**: no recipe runs `uv run`, `uv sync`, `uv tool run` or `uvx` except
  through `$(UV_GATE)`, and `UV_GATE` is `python3 scripts/uv_gate.py`.
- **UV-004**: `uv.lock` exists beside `pyproject.toml`.
- **UV-005**: no recipe refreshes, upgrades, locks, purges the cache or retries
  around uv; a `lock` target may lock and upgrade.
- **UV-006**: every tool spec is `name==VERSION`, `name@VERSION`,
  `git+URL@<full commit SHA>` or `name[extra] @ git+URL@<full commit SHA>`,
  optionally followed by a fragment such as `#subdirectory=x` (written `\#` in
  a Make variable's value, which Make turns into `#`). A short SHA, a branch, a
  suffix after the SHA, or a `\#` in a recipe line is not a pin. A variable in
  a workflow step is resolved from the `env:` of the workflow, job and step
  (innermost wins); one it cannot resolve to a literal is indeterminate.
  typos-config-builder is also accepted at a release tag when it is run
  directly with `uvx`, because the spelling baseline requires that form and the
  helper refuses a Git spec that is not a commit.
- **UV-007**: Git dependencies in `pyproject.toml` are pinned to a full commit.

An `include`, a recovered Makefile parse, an unresolvable variable, or a file
that cannot be decoded makes the affected check indeterminate rather than
passing it, even when the checkout shows no other sign of using uv.

### Auditing the duplication gate scope

The `python-duplication-gate` package audits the scope a repository gives the
shared `df12-duplication` gate in its `[tool.nose]` table:

```shell
concordat artefact rule run python-duplication-gate --repo /path/to/checkout
```

It applies when `pyproject.toml` has a `[tool.nose]` table, and reports:

- **NS-001**: `top` is `0`. An unset or positive `top` caps the report, so
  lower-ranked duplication passes unadjudicated.
- **NS-002**: no Python file in a test tree is scanned. A test tree is a
  directory named in the `test_directory_names` parameter (`tests`, `test`,
  `unittests` by default) below a scan root, or the root itself. Add an
  `exclude` pattern; patterns are gitignore-style and relative to each scan
  root, so `tests/**` or `**/tests/**` excludes `pkg/tests` for the root `pkg`,
  and `pkg/tests/**` does not.
- **NS-003**: every scan root exists and selects at least one Python file
  after `exclude`.
- **NS-004** (indeterminate): `pyproject.toml` or `[tool.nose]` could not be
  read or has the wrong shape.

No clause can be waived. The rule reads `[tool.nose].exclude` only; a test tree
hidden by a `.gitignore` inside a root is still reported. See the
[rule reference](../platform-standards/canon/lint-rules/python-duplication-gate/README.md).

### Auditing the test environment (Rust)

The `rust-test-environment` package audits that a Rust repository's tests
cannot change the process-wide environment:

```shell
concordat artefact rule run rust-test-environment --repo /path/to/checkout
```

It applies when the root has a `Cargo.toml`, and holds each workspace member to
four rules:

- **TE-001**: the Clippy configuration that applies to the member
  (`.clippy.toml` or `clippy.toml`, nearest first; a member's own file replaces
  the root's) lists `std::env::set_var`, `std::env::remove_var` and
  `std::env::set_current_dir` under `disallowed-methods`.
- **TE-002**: where the member depends on `temp_env`, `env-lock` or figment's
  `Jail` (with its `test` feature), the same list names that crate's
  environment-changing functions.
- **TE-003**: the lint is suppressed only with
  `#[expect(clippy::disallowed_methods, reason = "...")]` on the function or
  statement that needs it. `allow`, a missing reason, an `expect` at crate or
  module level, and a group `allow` such as `clippy::style` are reported with
  their file and line. When a site is migrated, rustc reports the leftover
  `expect` as unfulfilled.
- **TE-004**: no `[lints.clippy]` table and no `-A` flag in
  `.cargo/config.toml` lowers the lint.

A file the audit cannot read, or `CLIPPY_CONF_DIR` in `.cargo/config.toml`, is
reported as indeterminate (EN-001). No clause can be waived. Tests that need an
environment variable or a working directory pass it in through an injected
object, or run a subprocess with `Command::env` and `Command::current_dir`. See
the
[rule reference](../platform-standards/canon/lint-rules/rust-test-environment/README.md).

### Auditing gate workspace coverage (Rust)

The `gate-workspace-coverage` package audits that every package-selecting
command a Rust repository's gate runs selects every workspace member:

```shell
concordat artefact rule run gate-workspace-coverage --repo /path/to/checkout
```

It applies when the root has a `Cargo.toml` with more than one workspace
member. Four tools narrow silently, and the rule holds each one the gate runs
to the same standard: `cargo clippy`, `cargo nextest run`, `cargo test` (with
`--doc` judged apart) and Whitaker. In a workspace whose root is also a
package, a bare command selects the root package alone; `default-members` and a
`-p` list narrow further.

- **GC-001**: the commands of a tool leave members out. The finding names the
  members, the commands that narrow them, and the fenced examples in
  `AGENTS.md` and `docs/` that show the same narrowing. Select the workspace
  with `--workspace` or `--all` (for Whitaker, `--workspace` on either side of
  the `--`; its own `--all` selects lint libraries), or exempt a crate by name
  in the rule's parameters with a rationale and a review trigger.
- **EN-001** (indeterminate): a command the audit cannot place is not guessed.
  That covers a wrapper script, an unresolved word that could select packages,
  a command run after `cd` or against another manifest, a matrix computed by an
  expression, and a Makefile walk that skipped a target.

The gate is the Makefile's `lint` and `test` targets with their prerequisites
and every workflow and composite-action `run` step, with each matrix entry read
as a command. GC-001 ships at `error` severity (the `severity` parameter) and
EN-001 at `warning` (the `indeterminate_severity` parameter). See the
[rule reference](../platform-standards/canon/lint-rules/gate-workspace-coverage/README.md).

### Auditing Whitaker exclusions

The `whitaker-exclusions` package audits every exclusion in a repository's
`dylint.toml` files (`excluded_crates`, `excluded_paths` and any other
`excluded_*` key):

```shell
concordat artefact rule run whitaker-exclusions --repo /path/to/checkout
```

- **WX-001**: an exclusion has no reason. Put a comment block directly above the
  key, or above its table header; a blank line ends the block.
- **WX-002**: a whole-crate exclusion names a library, binary or test crate the
  repository governs. Prefer `excluded_paths` for the module that needs it, or
  name the crate in the rule's `crate_exclusions` parameter with a reason and a
  review trigger. A crate whose package sits under a fixture or vendored tree
  needs no entry.
- **WX-003**: an exclusion names no crate the repository has, so it does
  nothing. Remove it or correct the name (Whitaker matches rustc crate names:
  hyphens are underscores; a test target is named after its file, or after its
  directory for `tests/group/main.rs`, or by its `[[test]] name`).
- **EN-001** (indeterminate): a file or key the audit could not read or locate.

The audit does not read `dylint.toml` files under `fixtures`, `vendor`,
`third_party`, `patches`, `templates`, `examples` or `target`, so a clean
report does not cover exclusions kept there. The rule ships at `warning`
severity. See the
[rule reference](../platform-standards/canon/lint-rules/whitaker-exclusions/README.md).

### Auditing test parallelism

The `test-parallelism` package audits that tests and linters run in parallel:

```shell
concordat artefact rule run test-parallelism --repo /path/to/checkout
```

- **TP-001**: a `pytest` run has no xdist workers. Add `-n auto` (or the
  repository's `PYTEST_XDIST_ARGS`), or set `addopts = "-n auto"`.
- **TP-002**: a Rust test run is pinned to one thread (`--test-threads=1`,
  `NEXTEST_TEST_THREADS=1`, a nextest test group with `max-threads = 1`).
  Remove the cap, or name an exemption with the shared resource.
- **TP-003**: `#[serial]` has no key, or a keyed `#[serial(name)]` has no
  `stays serial because ...` comment within three lines above it. An unkeyed
  attribute cannot be exempted.
- **TP-004**: a `pylint` run has no `--jobs`. Pass `--jobs 0` or set `jobs = 0`.
- **TP-005** (indeterminate): a file, include or matrix the audit could not
  read. A command with a word the audit could not resolve is indeterminate
  under its own id.

Name an exemption in the `exemptions` parameter with the `repository`, the
`site` (`Makefile:<target>`, `<workflow path>:<job>`,
`.config/nextest.toml:<group>`, or for TP-003 the source path or
`serial(<key>)`) and a `reason` naming what the run shares. A blank reason
voids the entry. The rule ships at `warning` severity. See the
[rule reference](../platform-standards/canon/lint-rules/test-parallelism/README.md).

### Auditing Rust lint tables

The `rust-lint-tables` package audits that every Cargo package a repository
owns compiles under the estate's Rust lint baseline (Clippy, rustc and rustdoc
tables):

```shell
concordat artefact rule run rust-lint-tables --repo /path/to/checkout
```

It covers a workspace designed as one, a workspace grown from a single crate
and a standalone crate such as a PyO3 extension in `rust_extension/`: it walks
every `Cargo.toml` outside fixture and vendored trees and resolves each
package's levels the way Cargo does, so a member that never sets
`[lints] workspace = true` is reported even when the workspace table is
complete.

- **LT-001**: a package has no lint tables that apply to it. The finding says
  which of three cases it is and the two-line fix.
- **LT-002**: its tables miss or weaken a baseline entry. The finding lists each
  lint with the level it should have.
- **LT-003**: `unsafe_code` is not `forbid` and the package is not a named
  boundary crate.
- **LT-004**: a boundary crate does not set `deny`, has no Miri command the gate
  reaches, or names no ADR.
- **EN-001** (indeterminate): a manifest or gate file the audit could not read.

The baseline is paste-ready data in the rule package (`data/baseline.toml`).
Divergences are allowed only through the rule's `exemptions` parameter, each
with a reason and a review trigger. The rule ships at `warning` severity. See
the
[rule reference](../platform-standards/canon/lint-rules/rust-lint-tables/README.md).

### Auditing gate lint coverage

The `gate-lint-coverage` package audits what a Rust repository's lint gate
checks, per Cargo surface (a workspace root, or a package outside any workspace
such as a PyO3 extension in `rust_extension/`). `gate-workspace-coverage` asks
which packages the commands select; this asks the rest:

```shell
concordat artefact rule run gate-lint-coverage --repo /path/to/checkout
```

- **LC-001**: Clippy or Whitaker does not check all targets. Add
  `--all-targets`.
- **LC-002**: the features the tool's commands check do not cover the default
  set and every declared feature. Add an `--all-features` run, or a lane for
  each.
- **LC-003**: a command does not deny warnings. Set `RUSTFLAGS="-D warnings"`
  (or `RUSTDOCFLAGS` for `cargo doc`) on the command or export it.
- **LC-004**: `make lint` does not reach `cargo doc --no-deps` over the whole
  of a surface that holds a library, with `RUSTDOCFLAGS` denying warnings.
- **EN-001** (indeterminate): a lane list built by a script, an unresolved word
  among the arguments, a command the audit could not place, or a file it could
  not read. The tool on that surface is not judged.

A tool the gate does not run on a surface is not required. The rule ships at
`warning` severity. See the
[rule reference](../platform-standards/canon/lint-rules/gate-lint-coverage/README.md).

### Auditing documentation presence (Python and Rust)

The `documentation-presence` package audits the interrogate gate that keeps
every Python definition documented:

```shell
concordat artefact rule run documentation-presence --repo /path/to/checkout
```

It applies when the checkout owns Python files (outside `fixtures`, vendored
and cached trees) and reports:

- **DG-001**: a command that `make lint` reaches (through prerequisites or
  `$(MAKE) target`) runs interrogate at a threshold of at least 100, with no
  relaxing flag (`--ignore-nested-functions` and the like, or the same switches
  in `[tool.interrogate]`), no exclusion beyond test data and vendored trees,
  and every owned Python file, including `.github/**` scripts, under one run's
  paths.
- **DG-002**: the run is exact. It prints every definition (`-vv`, or
  `verbose = 2` in the configuration) and its recipe fails on any `MISSED` row,
  because interrogate rounds its percentage to one decimal and so passes a lone
  gap in a large repository.

For a checkout that owns Rust library crates the same package also reports:

- **DG-003**: every library crate denies `missing_docs`, through its own
  `[lints.rust]`, through a workspace `[workspace.lints.rust]` table that the
  crate inherits with `[lints] workspace = true`, or through a crate-root
  `#![deny(missing_docs)]` (which beats the manifest). `warn` and `allow` fail;
  a crate-root `#![expect(missing_docs, reason = "...")]` is accepted for
  generated items, and an `expect` without a reason fails. Any module-level or
  item-level `allow` or `expect` of `missing_docs` in the library's sources
  also needs a reason.
- **DG-004**: a clippy run is reachable from `make lint`, or a recorded
  clippy-gate exception names a wrapper script that is. Record the exception in
  a `docs/developers-guide.md` section whose heading contains "Clippy gate" and
  whose body names the script in backticks; the script must exist, run clippy
  through cargo, and be run by a command in a recipe `make lint` reaches.

The audit reads a command the way the shell runs it. An environment prefix is
not part of the command, so
`UV_CACHE_DIR=.uv-cache uv tool run ... interrogate` and
`env -i X=1 uv run interrogate ...` are runs of interrogate, and
`X=1 $(MAKE) interrogate` reaches the `interrogate` target. A Make prefix (`@`,
`-`, `+`) is ignored. A quoted `"X=1"` is a command name, not an assignment,
and a word that merely names the tool (`true interrogate ...`, or the package in
`uv run --with interrogate`) is no run. The vendored helper counts as a
launcher:
`python3 scripts/uv_gate.py tool --from interrogate==1.7.0 -- interrogate …` is
a run. `make -C dir target` runs another Makefile, so the walk cannot follow it
and reports the reachability as unresolved.

A variable the audit cannot resolve to one value, a configuration file that is
missing or not TOML, or a `lint` target it cannot follow makes the affected
check indeterminate rather than passing it. The package README carries the
reference Makefile wiring.

#### Upgrading to rule 0.3.1

Version 0.3.1 is a patch correction to recognition of the existing canonical
helper contract. Once this revision is available and adopted, re-run the audit;
stored reports do not change automatically. Previously unrecognized valid
helper invocations can then be measured, without automatically making their
repositories compliant.

Use `python` or `python3` with the repository-relative `scripts/uv_gate.py`
path; `./scripts/uv_gate.py` is also supported. For the pinned tool route,
retain the existing interrogate pin and command separator:

```shell
python3 scripts/uv_gate.py tool --from interrogate==1.7.0 -- interrogate -vv -f 100 .
```

The prepared-environment route is also recognized:

```shell
python3 scripts/uv_gate.py run -- interrogate -vv -f 100 .
```

For `run`, keep exactly one `--` before the command. Before that separator,
both modes reject flags that override the helper's network, cache, locking, or
freshness policy, including `--offline`, refresh, upgrade, and reinstall flags
and their forbidden short aliases. The helper controls those settings itself.
Invalid helper paths, unpinned tool specifications and refused argument forms
receive no gate credit.

Keep the existing DG-001 and DG-002 requirements: `make lint` must reach the
gate, cover every owned Python file at a threshold of 100, print definitions at
verbose level 2 and fail on any `MISSED` row. Unsupported Make expansion that
prevents proving execution or its arguments remains indeterminate, as do
unreadable configuration and unprovable target reachability. Recognition of a
helper invocation does not clear these findings or relax the coverage checks.

#### Upgrading to rule 0.3.0

Version 0.3.0 adds the clippy-gate exception: a repository whose `make lint`
reaches clippy only through a wrapper script can record why, and name the
script, to satisfy DG-004. Nothing changes for a repository without the record.

#### Upgrading to rule 0.2.0

Version 0.2.0 of `documentation-presence` adds the Rust rules. Repositories
that own no Rust library crate see no change. A repository that owns one is now
audited for DG-003 and DG-004, including a Rust-only repository that owns no
Python, which 0.1.0 treated as out of scope. To remediate:

1. Set `missing_docs = "deny"` in `[workspace.lints.rust]` (or in each crate's
   `[lints.rust]`) and add `[lints] workspace = true` to every member that
   should inherit it. Document the public items the lint then reports.
2. Give every module-level or item-level `allow(missing_docs)` or
   `expect(missing_docs)` a `reason`, or remove it. Only generated or
   macro-produced items justify one.
3. Make sure `make lint` reaches a `cargo clippy` command written in the
   recipe (a wrapper script that runs clippy out of sight reads as
   noncompliant). Indeterminate findings name the manifest, source file or
   recipe line the audit could not read.

### Auditing Markdown formatting wiring

The `markdown-formatting-baseline` package audits how a checkout formats and
lints its Markdown, using `leynos/netsuke` as the reference wiring:

```shell
concordat artefact rule run markdown-formatting-baseline --repo /path/to/checkout
```

It applies wherever a Markdown file exists outside dependency, build, and tool
cache directories, and reports:

- **FP-003** — the root `Makefile` exists and defines `fmt` and `check-fmt`.
- **PD-002** — a recipe reachable from `check-fmt` runs
  `mdtablefix --check --git --include-untracked --wrap --renumber --breaks
  --ellipsis --fences`,
  and its exit status reaches Make. The rewrite flags are required as well as
  the selection flags: a check without `--wrap` passes files the formatter
  would still change.
- **PD-003** — a recipe reachable from `fmt` runs
  `mdtablefix --in-place` with the same flags directly, not through the
  `mdformat-all` wrapper.
- **PD-004** — a recipe reachable from `fmt` runs `markdownlint-cli2 --fix`
  directly, not through the `mdformat-all` wrapper.
- **PD-005** — `.markdownlint-cli2.jsonc` exists and carries the baseline
  `config` entries verbatim, sets `gitignore` to `true` (so `--fix` leaves
  Git-ignored Markdown alone), and lists every baseline `ignores` glob. Further
  rules and globs may be added; the canonical file to copy is
  `platform-standards/canon/lint/markdown/.markdownlint-cli2.jsonc`.
- **PD-006** — CI lints Markdown through `DavidAnson/markdownlint-cli2-action`
  pinned to a full commit SHA with `globs: '**/*.md'`. A workflow step that runs
  `markdownlint-cli2` from a shell, or drives `make markdownlint`, is
  noncompliant. A step that only installs the linter is noncompliant unless a
  compliant action step lints Markdown in the same workflow, in which case it
  is provisioning for something else (a test suite that runs the linter as a
  subprocess, say). An action step guarded by a literally false condition, or
  sitting in a job guarded by one, never runs and does not satisfy the check.
  The pin must name a commit, not an annotated tag object: the rule asks the
  GitHub API what each pin names, reports a tag object as noncompliant with the
  commit to pin instead, and reports PD-006 as `indeterminate` when it cannot
  reach the API. Each distinct pin costs one or two API calls, and a pin
  repeated within one run is looked up once and the answer reused.
  Unauthenticated, GitHub allows 60 calls an hour, so a sweep over many
  repositories spends it quickly and every later pin reports indeterminate. The
  rule therefore authenticates with `GITHUB_TOKEN` or the concordat credentials
  when either is set, and otherwise with `gh auth token` for the API's own host
  when the GitHub CLI is logged in there. A pin that could not be checked
  because the limit was spent says so, and names the remedy (wait for the
  reset, or use a token with quota left), rather than reading like an unknown
  pin. Pass `--github-api-url` to use another API root, such as a GitHub
  Enterprise Server. An unreadable credentials file stops the run with exit
  code 2.

  Definite answers, a commit or a tag object, are also kept on disk, because
  what a SHA names never changes. A later run, in any repository, asks GitHub
  nothing about a pin it has already seen. A refusal, a spent rate limit or an
  unreachable API is never kept, so the next run asks again. The cache lives in
  `$XDG_CACHE_HOME/concordat/action-pins`, or `~/.cache/concordat/action-pins`
  when that is unset. `CONCORDAT_PIN_CACHE_DIR` or `--pin-cache-dir` names
  another directory (the flag wins), and `--no-pin-cache` neither reads nor
  writes it. An entry that cannot be decoded is deleted and asked again, so
  removing the directory is always safe. Answers are kept per API root, so a
  `--github-api-url` for a GitHub Enterprise Server never receives an answer
  cached from github.com.

The Makefile checks expand Make variables that are assigned exactly once and
unconditionally, so `$(MDTABLEFIX) --check $(MDTABLEFIX_SELECT)` is audited
through its values. The tool must be the command word of its segment; a mention
inside `echo`, an assignment, or a comment does not count. A variable the rule
cannot resolve, a conditional rule or `include` on the path, or a workflow it
cannot decode is reported as `indeterminate`.

The canonical recipes are:

```makefile
MDTABLEFIX ?= mdtablefix
MDLINT ?= markdownlint-cli2
MDTABLEFIX_SELECT = --git --include-untracked
MDTABLEFIX_RULES = --wrap --renumber --breaks --ellipsis --fences

fmt:
	$(MDTABLEFIX) --in-place $(MDTABLEFIX_SELECT) $(MDTABLEFIX_RULES)
	@unset FORCE_COLOR; $(MDLINT) --fix "**/*.md"

check-fmt:
	$(MDTABLEFIX) --check $(MDTABLEFIX_SELECT) $(MDTABLEFIX_RULES)
```

and the canonical CI step is:

```yaml
      - name: Lint Markdown
        uses: DavidAnson/markdownlint-cli2-action@21c1be1b93ad9ed58fa840aacc3f279cde2a72ff  # v24.2.0
        with:
          globs: '**/*.md'
```

#### Adopting the baseline in a repository already using `mdformat-all`

The wrapper is noncompliant under PD-003 and PD-004, so a repository moving to
the baseline changes three things and gains one prerequisite:

1. Replace the `mdformat-all` call in `fmt` with the two direct invocations
   above, and give `check-fmt` its own `mdtablefix --check` line. `check-fmt`
   previously did no Markdown checking at all in some repositories.
2. Install `mdtablefix` 0.6.0 or later. Earlier releases have neither
   `--check` nor `--git`, so both recipes fail immediately against one. Pin the
   same version in continuous integration.
3. Replace any `npm install -g markdownlint-cli2` step, and any workflow step
   running the linter or `make markdownlint`, with the pinned action step
   above. Copy `.markdownlint-cli2.jsonc` from
   `platform-standards/canon/lint/markdown/` if the repository has none.

Expect the first `make fmt` after the change to rewrite more files than usual.
`--git --include-untracked` reaches every Markdown file Git tracks plus the
untracked files it does not ignore, including hidden directories such as
`.rules/` that a wrapper's directory walk skipped. Commit that reformatting on
its own so the wiring change stays readable.

Upgrading to rule 0.2.0: PD-002 and PD-003 now require the rewrite flags
`--wrap --renumber --breaks --ellipsis --fences` as well as the selection flags
on every `mdtablefix` invocation. A repository whose `check-fmt` passed only
`--git --include-untracked` was compliant under 0.1.0 and is noncompliant under
0.2.0, because that check applies no rewrite and passes files `fmt` would still
change. To comply, pass `$(MDTABLEFIX_RULES)` in both targets as in the recipes
above, then run `make fmt` and commit the reformatting on its own. The default
list is the rule parameter `mdtablefix_rule_flags`, and an override replaces it
for that package; `mdtablefix_select_flags` works the same way.

Upgrading to rule 0.3.0: PD-005 now requires `.markdownlint-cli2.jsonc` to set
the boolean `"gitignore": true`. A configuration without the key, or with
`false`, was compliant under 0.2.0 and is noncompliant under 0.3.0, because
`markdownlint-cli2 --fix` then rewrites Git-ignored Markdown that `mdtablefix`
leaves alone. To comply, add `"gitignore": true` beside `config` and `ignores`,
or copy the canonical
`platform-standards/canon/lint/markdown/.markdownlint-cli2.jsonc`, then run
`make fmt` and commit any reformatting on its own.

Run the audit to confirm the result:

```shell
concordat artefact rule run markdown-formatting-baseline --repo .
```

### Sweeping the Rust estate

`scripts/parabellum_sweep.py` audits every repository listed in
`docs/parabellum/estate.yaml` and appends one record per repository to the
append-only campaign ledger `docs/parabellum/ledger.jsonl`:

```shell
uv run python -m scripts.parabellum_sweep \
  [--only a,b] [--limit N] [--force] [--package PACKAGE] \
  [--estate PATH] [--ledger PATH]
uv run python -m scripts.parabellum_sweep report [--package PACKAGE] [--output PATH]
```

`--package` selects the rule package to audit and defaults to
`rust-makefile-baseline`. Any installed package works, which is how a survey
campaign shares the ledger with the baseline without disturbing it:

```shell
uv run python -m scripts.parabellum_sweep \
  --package nested-cargo-offline-tests --limit 5
uv run python -m scripts.parabellum_sweep report \
  --package nested-cargo-offline-tests --output nested-cargo-survey.md
```

A survey report must name its output path. The default is the checked-in
`docs/parabellum/baseline-report.md`, so `report --package <survey>` without
`--output` is refused with exit code 2 rather than silently replacing the
baseline with another package's figures. A survey report is also titled
"`<package>` survey report" rather than "baseline report", since both are
generated from the same shared ledger.

A repository already ledgered at its current head commit **under the same
package and package version** is skipped unless `--force` is given, so an
interrupted sweep resumes by re-running the same command. Records written by
another package never satisfy the check, and bumping a package's manifest
version re-opens every repository it had covered, because a policy change can
change the verdict for the same commit. The check reads the record the report
would show — the latest for that repository and package — so re-pinning an
estate to a commit the ledger recorded before a later one re-audits it rather
than leaving the report describing the later revision. The `report` subcommand
regenerates a report from the ledger, filtering to the selected package before
choosing each repository's latest record. It reports both occurrence counts
and, per rule, the number of distinct repositories with noncompliant evidence,
the number with indeterminate-only evidence, and how many would fail if the
package's findings were promoted to error severity.

`--estate` and `--ledger` point the sweep at another manifest and ledger. Each
ledger record names the evaluated package and the version read from that
package's `rule.yaml`, so records from different rule packages never masquerade
as one campaign.

A manifest entry may pin a full forty-character commit SHA with `revision:`. A
pinned entry is fetched at exactly that commit rather than at the
default-branch head, which is what makes a report-only pilot reproducible after
the branch has moved:

```shell
uv run python -m scripts.parabellum_sweep \
  --estate docs/parabellum/dependency-family-pilot/estate.yaml \
  --ledger docs/parabellum/dependency-family-pilot/ledger.jsonl \
  --package dependency-family-contracts
```

The dependency-family pilot is documented in
`docs/parabellum/dependency-family-pilot/assessment.md`.

## Previewing and applying estate changes

Use the `plan` and `apply` commands to run OpenTofu against the active estate
without leaving the CLI. Both commands require `GITHUB_TOKEN` and the estate's
`github_owner` to be recorded.

- Preview changes with `concordat plan`. Additional OpenTofu arguments can be
  appended directly to the command (for example, `-detailed-exitcode`).

  ```shell
  uv run concordat plan -- -detailed-exitcode
  ```

  The CLI refreshes the cached estate under
  `$XDG_CACHE_HOME/concordat/owners/<owner>/estates/<alias>`, clones it into a
  run directory under `$XDG_STATE_HOME/concordat/owners/<owner>/runs/`, writes
  `terraform.tfvars` with the recorded owner, runs `tofu init -input=false`,
  and then `tofu plan`. Paths are echoed, so the workspace can be inspected;
  pass `--keep-workdir` to skip the cleanup step. Concordat preserves
  OpenTofu's standard CLI plan output (including the per-resource diff), so
  operators do not need to re-run `tofu plan` manually just to see what would
  change.

  When `backend/persistence.yaml` exists with `enabled: true`, the CLI adds
  `-backend-config=<path>` to `tofu init`, maps `SCW_ACCESS_KEY`/
  `SCW_SECRET_KEY` or `SPACES_ACCESS_KEY_ID`/`SPACES_SECRET_ACCESS_KEY` onto
  `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` when needed, and fails fast if
  none of the pairs is present. Standard error (stderr) logs echo the backend
  bucket, key, region, and config path—never credentials—for traceability. If
  the manifest is absent or `enabled: false`, `plan` and `apply` keep using the
  local state layout.

- Reconcile the estate with `concordat apply`. The command requires an explicit
  `--auto-approve` to match OpenTofu's automation guard.

  ```shell
  uv run concordat apply --auto-approve
  ```

`concordat apply` uses the same workspace preparation as `plan`, adds
`-auto-approve` for OpenTofu, and returns the exit code from the underlying
`tofu` invocation, so pipelines can gate on it. Pass `--keep-workdir` to retain
the apply workspace for inspection.

### Importing pre-existing GitHub repositories into state

The GitHub provider rejects attempts to create a repository that already
exists, even if the rest of the plan is valid. This typically shows up as a
`422` response with a message such as "name already exists on this account".

When Concordat detects this specific failure during `concordat apply`, it
offers to import the affected repositories into state and retry the apply. The
prompt defaults to "no" so automated runs cannot accidentally mutate state:

```plaintext
One or more GitHub repositories already exist but are missing from state.
Import into state and retry apply? (example/repo-one, example/repo-two) [y/N]:
```

If the operator answers `y`, Concordat runs `tofu import` for each missing
repository and then re-runs `tofu apply`. Import IDs are attempted in a
resilient order:

1. Repository name only (for example, `repo-one`).
2. Full `owner/name` slug (for example, `example/repo-one`).

When running without a TTY (teletype; an interactive terminal session), for
example in CI, Concordat does not prompt and does not attempt imports. Re-run
with `--keep-workdir`, then import manually in the printed workspace directory.

### Persisting estate state in object storage

Use `concordat estate persist` to move OpenTofu state into a shared,
version-controlled backend for the active estate. The command:

- prompts for bucket, region, endpoint, key prefix, and key suffix, seeding
  defaults from any existing `backend/persistence.yaml`
- verifies the Scaleway bucket has versioning enabled and performs a zero-byte
  put/delete to confirm the supplied credentials can write to the prefix
- writes `backend/<alias>.tfbackend` (no credentials) plus
  `backend/persistence.yaml` (`schema_version: 1`) describing the backend
- pushes a branch named `estate/persist-<timestamp>` and opens a pull request
  when `GITHUB_TOKEN` resolves the estate remote to a GitHub repository

Re-running the command refuses to replace existing backend files unless
`--force` is supplied; use `--force` when rotating buckets or prefixes. Secrets
such as `AWS_SECRET_ACCESS_KEY` are validated in memory only and are never
written to disk.

Non-interactive use for automation:

- Provide backend values via flags (`--bucket`, `--region`, `--endpoint`,
  `--key-prefix`, `--key-suffix`) or the environment variables
  `CONCORDAT_PERSIST_BUCKET`, `CONCORDAT_PERSIST_REGION`,
  `CONCORDAT_PERSIST_ENDPOINT`, `CONCORDAT_PERSIST_KEY_PREFIX`, and
  `CONCORDAT_PERSIST_KEY_SUFFIX`.
- When `--endpoint` (or `CONCORDAT_PERSIST_ENDPOINT`) omits a scheme, Concordat
  assumes `https://` (for example, `s3.fr-par.scw.cloud` becomes
  `https://s3.fr-par.scw.cloud`).
- Pass `--no-input` to fail fast instead of prompting when any required value
  is missing. Defaults from an existing `backend/persistence.yaml` are still
  honoured in non-interactive mode.

### Configuring remote-state credentials

Remote-state backends rely on environment variables; the CLI simply checks that
they exist before shelling out to OpenTofu. Export the pair that matches the
selected provider:

Table 1: Backend environment variables required per storage provider.

| Provider                | Required variables                                 | Optional variables                                                       | Notes                                                                      |
| ----------------------- | -------------------------------------------------- | ------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| AWS S3                  | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`       | `AWS_SESSION_TOKEN` (when using temporary credentials such as STS)       | Values are passed straight to OpenTofu's S3 backend.                       |
| Scaleway Object Storage | `SCW_ACCESS_KEY`, `SCW_SECRET_KEY`                 | `AWS_SESSION_TOKEN` (only when Scaleway issues temporary AWS-style keys) | Concordat maps these onto the AWS variable names before invoking OpenTofu. |
| DigitalOcean Spaces     | `SPACES_ACCESS_KEY_ID`, `SPACES_SECRET_ACCESS_KEY` | `AWS_SESSION_TOKEN` (only when Spaces issues temporary AWS-style keys)   | Concordat maps these onto the AWS variable names before invoking OpenTofu. |

When `AWS_SESSION_TOKEN` is present, Concordat forwards it alongside whichever
credential pair is selected so temporary AWS STS, Scaleway, or Spaces sessions
work without additional flags.

The stack declares an explicit `s3` backend in
`platform-standards/tofu/backend.tf` and ships a Scaleway starter config at
`platform-standards/tofu/backend/scaleway.tfbackend`. Initialize estates with
OpenTofu 1.12 or newer using:

```bash
GITHUB_TOKEN=placeholder \
  tofu -chdir=platform-standards/tofu \
  init -backend-config backend/scaleway.tfbackend
```

Example shell snippet:

```bash
export AWS_ACCESS_KEY_ID=AKIA... # or SCW_ACCESS_KEY for Scaleway
export AWS_SECRET_ACCESS_KEY=xxxx # or SCW_SECRET_KEY
# export AWS_SESSION_TOKEN=...    # optional for temporary sessions
```

When multiple estates exist, run `concordat estate persist` for each remote
stack using the appropriate credentials. The roadmap and design doc (§2.8)
describe lock troubleshooting steps and disaster-recovery procedures that build
on this environment setup.

### Remote state FAQ (Scaleway-focused)

- Versioning disabled error: In the Scaleway console, open Object Storage →
  your bucket → Settings → **Object versioning** and set it to **Enabled**.
  Re-run `concordat estate persist`.
- Access denied when checking versioning: Confirm the access key/secret match
  the correct project, the bucket name is spelled correctly, and the endpoint
  matches the region (for example, `https://s3.fr-par.scw.cloud`). Retry after
  updating credentials; network glitches also show the same message.
- Wrong bucket or region: Ensure `--bucket` and `--region` (or the
  `CONCORDAT_PERSIST_*` env vars) point to the intended bucket; the endpoint
  must be in the same region.
- Need to retry without prompts: Pass `--no-input` plus the required flags to
  fail fast in automation; defaults from `backend/persistence.yaml` are still
  honoured.

### Lock troubleshooting

OpenTofu's S3 backend supports native `.tflock` files when
`use_lockfile = true` (the default for AWS and DigitalOcean backends generated
by Concordat). Scaleway Object Storage does not implement Terraform locking, so
Concordat omits the lockfile option for Scaleway backends and relies on
single-writer discipline.

- **Identifying lock contention:** When another process holds the lock,
  `tofu apply` blocks and echoes the `.tflock` object key and metadata (holder
  ID, timestamp) in its output. If the lock persists beyond 60 seconds and the
  persistence manifest defines a `notification_topic`, Concordat emits a
  structured JSON log line for downstream alerting pipelines.
- **Stuck locks on AWS/DigitalOcean:** If a previous apply crashed without
  releasing the lock, manually delete the `.tflock` object from the bucket
  using the provider's CLI or console. Confirm no other apply is running before
  removal.
- **Scaleway single-writer discipline:** Because Scaleway lacks `.tflock`
  support, coordinate applies externally (for example, via CI job serialization
  or manual team communication). Concurrent applies may corrupt state.
- **Planned `--check-lock` mode:** A future `concordat apply --check-lock` flag
  will attempt to acquire the backend lock and report the blocking key when
  contention persists. This flag is not yet implemented; operators currently
  depend on the `.tflock` metadata echoed in apply logs.

### Disaster recovery

Concordat requires bucket versioning on all remote backends, so every state
update preserves earlier versions. Use versioning to recover from corrupted or
accidentally overwritten state files. If versioning is not enabled,
`concordat estate persist` fails with a blocking error and does not write any
backend configuration files.

**Locating version IDs:** Whenever `concordat apply` updates state, the CLI
logs the bucket, key, and region to standard error (stderr). Combine this
information with the provider's object-versioning API to list available
versions.

**Restoring a previous state version (Scaleway example):**

1. List versions of the state object:

   ```bash
   aws s3api list-object-versions \
     --bucket df12-tfstate \
     --prefix estates/example/main/terraform.tfstate \
     --endpoint-url https://s3.fr-par.scw.cloud
   ```

2. Identify the desired `VersionId` from the output and copy it over the current
   object:

   ```bash
   aws s3api copy-object \
     --bucket df12-tfstate \
     --copy-source "df12-tfstate/estates/example/main/terraform.tfstate?versionId=VERSION_ID" \
     --key estates/example/main/terraform.tfstate \
     --endpoint-url https://s3.fr-par.scw.cloud
   ```

3. Run `concordat plan` to verify the restored state matches the expected
   infrastructure. Investigate any unexpected drift before applying.

**Object Lock compliance mode (Scaleway):** Enable Object Lock with a retention
window that matches regulatory requirements to prevent accidental or malicious
deletion of state versions. Object Lock is orthogonal to `.tflock` mutexes; it
protects historical data, not concurrent access.

**Important:** Concordat does not automate rollbacks. Operators are responsible
for identifying the correct version and restoring it manually.

### At-rest encryption

State files often contain credentials and other sensitive data. Protect them
with the following measures:

- **Avoid storing secrets in state:** Mark sensitive attributes with
  `sensitive = true` in OpenTofu configurations. Split secrets into external
  vaults (for example, HashiCorp Vault, AWS Secrets Manager) or replace
  cleartext values with references.
- **Enforce strict bucket policies:** Limit access via IAM (AWS) or Scaleway
  access policies. Grant the minimum permissions required for Concordat
  operations (read/write/delete on the state prefix).
- **Server-side encryption (AWS):** Enable SSE-S3 or SSE-KMS on the bucket.
  OpenTofu's S3 backend automatically uses SSE when the bucket enforces it.
- **Server-side encryption (Scaleway):** Scaleway Object Storage offers
  SSE-ONE and SSE-KMS alongside SSE-C, so state can be encrypted at rest.
  Configure it in the Scaleway provider or bucket configuration rather than
  through the backend.
- **Do not set `encrypt = true` on Scaleway or DigitalOcean Spaces:** that
  flag makes the OpenTofu S3 backend send an AES256 (SSE-S3) header, which
  neither provider accepts. Concordat omits it for this reason; bucket
  encryption is configured provider-side instead.
- **Server-side encryption with a customer-provided key (SSE-C):** OpenTofu's
  S3 backend supports SSE-C directly through the `sse_customer_key` backend
  argument, which can be sourced from the `AWS_SSE_CUSTOMER_KEY` environment
  variable (a 32-byte, base64-encoded key) instead of being written into
  committed backend configuration. **The key must never be persisted to the
  repository, the backend file, or logs:** losing it makes the state
  unreadable, and leaking it defeats the encryption.
- **Client-side or envelope encryption (optional):** a genuinely separate,
  independent control from SSE-C, useful whichever provider is in use. Wrap
  `tofu state`/`tofu plan` calls with tooling that encrypts state before upload.
- **Audit access logs:** Periodically review bucket access logs to detect
  unauthorized reads or unexpected access patterns.

### Estate configuration file

Concordat stores estate metadata in
`$XDG_CONFIG_HOME/concordat/owners/<owner>/config.yaml`, where `<owner>` is the
active owner configured in the headline configuration. The file is regular YAML
1.2 with an `estate` section:

```yaml
estate:
  active_estate: core
  estates:
    core:
      github_owner: example
      repo_url: git@github.com:example/platform-standards.git
      branch: main
      inventory_path: tofu/inventory/repositories.yaml
    sandbox:
      github_owner: example
      repo_url: git@github.com:example/sandbox-standards.git
      branch: main
      inventory_path: tofu/inventory/repositories.yaml
```

- `active_estate` is optional; the first `estate init` call populates it
  automatically.
- `github_owner` identifies the GitHub organization or user managed by the
  estate. `concordat enrol` and `concordat ls` rely on the stored owner to
  guard against cross-organization drift.
- `branch` and `inventory_path` default to `main` and
  `tofu/inventory/repositories.yaml`. Override them when the remote uses
  another branch name or inventory layout.
- Manual edits are allowed, but prefer the CLI to ensure validation is applied.

### Interaction with enrolment

The `concordat enrol` command automatically targets the active estate and
refuses to run unless that estate records `github_owner`. The
`--platform-standards-url` flag still overrides the repository where the
OpenTofu pull request is opened, but the namespace guard always uses the active
estate owner.

- Run `concordat estate use <alias>` before invoking `concordat enrol` when
  switching estates (for example, when working on a fork).
- Ensure repositories expose an `origin` remote pointing at GitHub (or pass the
  SSH URL directly) so the CLI can resolve the slug and enforce the owner guard.
- If the estate inventory misses a repository, run `concordat estate show` to
  confirm the inventory contents before debugging the enrolment.

## Running the squash-only merge plan

The `platform-standards/tofu` directory contains a runnable OpenTofu stack that
enforces the squash-only merge strategy (RS-002). The stack consumes
`platform-standards/tofu/inventory/repositories.yaml`, which now includes the
non-production `test-case/squash-only-standard` record, so operators can
rehearse changes without touching production.

Besides squash-only merging, the repository module fixes the squash commit
title and message to the pull request title and body as defaults. They are not
a safeguard against CI-skip directives, because a pull request body or an
edited merge message can still carry one. It also enables auto-merge and the
suggestion to update pull request branches, and sets the repository's Actions
workflow permissions to read and write with Actions allowed to approve pull
request reviews. The Auditor reports drift from the first group as RS-002 and
from the Actions permissions as RS-004; RS-004 needs a token with repository
administration read, and a refused read is one warning, not a failed audit.

Read and write workflow permissions plus Actions approvals are the repository
owner's trade-off, and workflows should still declare narrow `permissions:`
blocks. GitHub has no setting that makes rebase the default way to update a
branch, so rebase is the recommended method and only the suggestion to update
is enforced. The module and the root stack require OpenTofu GitHub provider
`>= 6.12, < 6.13`; the lock files hold 6.12.1.

1. Set a placeholder GitHub token so the provider schema loads without reaching
   the API:

   ```shell
   export GITHUB_TOKEN=placeholder
   ```

2. Initialize the stack and preview the actions with the default `test-case`
   owner:

   ```shell
   cd platform-standards/tofu
   tofu init
   tofu plan -var github_owner=test-case -detailed-exitcode
   ```

   Exit code `2` indicates that OpenTofu would make changes (expected for the
   sample repository), while exit code `0` confirms convergence.

3. Override `github_owner` and extend `inventory/repositories.yaml` when ready
   to target additional organizations. The `github_owner` guard blocks
   accidental cross-org drift by asserting that every slug shares the
   configured GitHub owner.

### Validating the test-case standard end to end

Use the commands below when modifying the squash-only merge test case or
demonstrating the guardrails to stakeholders:

- Keep formatting and linting in sync:

  ```shell
  tofu fmt -recursive -check
  tflint --chdir=platform-standards/tofu
  ```

- Preview the drift that would enrol the sample repository:

  ```shell
  GITHUB_TOKEN=placeholder tofu -chdir=platform-standards/tofu \
    plan -var github_owner=test-case -detailed-exitcode
  ```

  Exit code `2` means changes are pending; exit code `0` shows convergence.
  Share the plan output when reviewers want to inspect the settings OpenTofu
  will apply.

- Capture a plan file and run an ephemeral apply in a throwaway workspace:

  ```shell
  GITHUB_TOKEN=placeholder tofu -chdir=platform-standards/tofu plan \
    -var github_owner=test-case -out=plan.tfplan
  tofu -chdir=platform-standards/tofu workspace new demo-squash || true
  GITHUB_TOKEN=placeholder tofu -chdir=platform-standards/tofu apply plan.tfplan
  ```

  Always delete the workspace or discard the generated state file afterwards.

- Exercise the module’s native unit tests (plan and apply):

  ```shell
  GITHUB_TOKEN=placeholder tofu -chdir=platform-standards/tofu/modules/repository \
    test
  ```

- Drive the Terratest suite for happy and unhappy paths:

  ```shell
  GOCACHE=$PWD/platform-standards/tofu/terratest/.gocache \
    go -C platform-standards/tofu/terratest test ./...
  ```

- Validate the Open Policy Agent (OPA) policy expectations:

  ```shell
  conftest test --policy platform-standards/tofu/policies \
    platform-standards/tofu/policies/examples/*.json
  ```

Running the full sequence above mirrors the automation that CI performs,
demonstrating that the test-case standard enforces RS-002 through static
checks, unit-style tests, Terratest coverage, and policy validation before any
real repository settings change.

## Auditor workflow

- CV-006 checks where a CodeScene uploader keeps its token. For a repository
  whose workflows upload to CodeScene, the environment `codescene` must exist
  with a custom deployment branch policy admitting the branch `main` alone, and
  `CS_ACCESS_TOKEN` must be a secret of that environment and not a repository
  secret. Each result carries a `status` property naming the step still
  outstanding: `environment-missing`, `policy-not-custom`,
  `policy-not-main-only`, `secret-not-moved` or `secret-missing`. Reading
  secret names needs a token allowed to list them; a refused read is reported as
  `indeterminate`, never as a pass.

- Scheduled audits run via `.github/workflows/auditor.yml` every day at 05:00
  UTC. Results land in GitHub's Code Scanning dashboard because the workflow
  uploads the generated Static Analysis Results Interchange Format (SARIF) file
  using the GitHub `github/codeql-action/upload-sarif` action.

- Trigger the workflow manually with **Run workflow** to inspect a specific
  revision. Provide `snapshot_path` (for example,
  `tests/fixtures/auditor/snapshot.json`) to replay a recorded API response and
  set `upload_sarif` to `false` when only a local artefact is required.

- Run the same workflow locally with `act`:

  ```shell
  CONCORDAT_RUN_ACT_TESTS=1 pytest tests/workflows/test_auditor_workflow.py -k auditor
  ```

  The test reads `tests/fixtures/workflows/auditor-workflow-dispatch.json`,
  downloads workflow artefacts under a temporary directory, and asserts that
  the SARIF log structure is valid.

## Troubleshooting

- The CLI refuses to operate on bare repositories. Create a working tree or
  clone the repository locally first.
- Ensure the repository has at least one existing commit. Enrolment commits
  require a parent revision.
- When pushing fails for an SSH repository, verify that the SSH agent knows the
  key and that the remote accepts the configured credentials.
