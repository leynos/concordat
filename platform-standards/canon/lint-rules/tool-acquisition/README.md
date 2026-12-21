# tool-acquisition

Audits how a checkout acquires the tools it consumes in continuous integration.
The audit is read-only. It evaluates a `policy-input/whitaker-provisioning`
envelope (the decoded workflows and composite actions, and the Makefiles and
scripts as text, which this rule shares with `whitaker-provisioning`) built by
`concordat artefact rule run`. The rule implements TA-001 of
[RFC 0001](../../../../docs/rfcs/rfc-0001-binary-only-tool-installation-in-ci.md)
and TA-004 and TA-005; TA-002 and TA-003 are not part of this package.

## Why

A `cargo install <crate>` command compiles the tool from source on every run.
`cargo install merman-cli` cost the estate two to four paid runner minutes a
run (ortho-config 1.9 minutes, actix-v2a 3.7, podbot 1.7) in about thirty
repositories, although shared-actions `install-nixie` has installed Merman from
prebuilt, verified release assets since 20 October (shared-actions #412).
Nothing enforced the change, so the source build crept back. An exactly
versioned, `--locked` build still costs the compile, so those flags neither
raise nor suppress a finding.

## TA-001

A command whose command word is `cargo install` (with an optional `+toolchain`)
and that names a tool to consume, in a workflow or composite-action `run:`
body, a Makefile recipe or a script. The finding names the location, the tool,
and the shared-actions action that replaces the command:

| Tool                            | Action                                                                                                                          |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `merman-cli`, `merman`, `nixie` | `install-nixie`                                                                                                                 |
| `mdtablefix`                    | `install-mdtablefix`                                                                                                            |
| `makeutil`                      | `install-makeutil`                                                                                                              |
| `nfpm`                          | `install-nfpm`                                                                                                                  |
| any other tool                  | `install-tool` for a verified release archive, or `cargo binstall --no-confirm --locked <tool>` for a published prebuilt binary |

A handwritten `cargo binstall`, `cargo quickinstall` or `cargo-binstall` of a
tool in the table's first four rows is reported too: the action carries the
pin, the verification and the cache the handwritten step lacks. A generic
`cargo binstall <tool>` is the sanctioned route and is not reported.

The sensor anchors on the command word, not on the text. It reads an indented
install, one chained with `&&`, `;` or `|`, one after `then`, `do` or `else`, a
continued line, a recipe prefixed with `@`, `-` or `+`, and one behind
`NAME=value`, `sudo` or `env` prefixes. It does not read an `echo` of the text,
a quoted argument, or a comment.

## TA-004

A step that installs `cargo-binstall` by a route other than the shared actions:
`uses: cargo-bins/cargo-binstall`, `uses: taiki-e/install-action` with
`cargo-binstall` in its `tool` list (a comma, space or newline separated list,
with or without `@version`), `cargo binstall cargo-binstall`, or the upstream
installer script or a release archive fetched with `curl` or `wget`. Each is a
second pin of the same tool, with no digest check and no shared cache. The
finding names the two sanctioned routes, `setup-rust` and `install-binstall` in
shared-actions, which install one checksum-verified `cargo-binstall`.

Four tool routes bring `cargo-binstall` with them, so a job that uses one needs
no separate step:

| Tools                                | Route                                    |
| ------------------------------------ | ---------------------------------------- |
| `merman-cli`, `nixie`                | `install-nixie`                          |
| `mdtablefix`                         | `install-mdtablefix`                     |
| `whitaker-installer`, `cargo-dylint` | `install-whitaker` (reported by QG-002)  |
| Kani and Verus                       | `rust-prover-tools` (reported by PT-002) |

A `cargo install cargo-binstall` is reported by TA-001 as a compile of a
consumed tool. Using `cargo binstall <tool>` once `cargo-binstall` is present
is the sanctioned route and is not reported. The action repository's own
`.github/actions` directory is not audited, as for TA-001.

## TA-005

A workflow or composite-action step that installs Mermaid CLI
(`@mermaid-js/mermaid-cli`, the `mmdc` command), whether or not the job also
uses `install-nixie`. **Do not pin, repair or cache its browser install.**
Delete the step, install Merman with shared-actions `install-nixie`, and run
`nixie --renderer merman`. Without the flag, Nixie falls back to `mmdc` when
Merman is missing; with it, a missing Merman fails the gate.

Mermaid CLI renders through a Chrome that Puppeteer downloads. In
[rstest-bdd #1085](https://github.com/leynos/rstest-bdd/pull/1085) and
[#1092](https://github.com/leynos/rstest-bdd/pull/1092), a change to
Puppeteer's command line blocked unrelated builds although CI already had
Merman, and the repairs kept the redundant browser. This clause therefore ships
at `error`.

| Route     | Reported                                                                                                        |
| --------- | --------------------------------------------------------------------------------------------------------------- |
| Install   | `npm install`, `pnpm add`, `yarn add`, `yarn global add`, `bun install`, `bun add`, and their short spellings   |
| On demand | `npx`, `npm exec`, `pnpx`, `pnpm dlx`, `yarn dlx`, `bunx` and `bun x`, naming the package or the `mmdc` command |

A version, an alias (`mmdc@npm:@mermaid-js/mermaid-cli`) or a GitHub specifier
changes nothing. Mermaid code fences, comments, an `echo` of the command, and
Puppeteer or Playwright used for other browser tests are not reported.

The clause reads steps only. It does not read a Makefile or script, which may
be a developer's own set-up, and it does not see Mermaid CLI arrive through a
`package.json` dependency, a container image or a system package.

### Exceptions

Add an entry to the `mermaid_cli_exceptions` parameter only when a job needs
something Merman cannot do. Testing compatibility with upstream `mmdc` is one
example; an installation that already exists is not.

```yaml
mermaid_cli_exceptions:
  - repository: leynos/example
    path: .github/workflows/ci.yml
    job: compatibility
    step: Compare with mmdc
    missing_behaviour: >-
      The test asserts that output matches upstream mmdc.
    browser_reason: >-
      Upstream mmdc renders through Chrome, and no other job runs it.
    review_trigger: >-
      Review when the compatibility suite is retired.
```

An entry covers one step, found by its name in one job of one file. Omit `job`
for a composite action. A blank text field, a name that two steps of the job
share, or a step in another job covers nothing. The file-wide `exemptions`
parameter does not apply to TA-005.

## Left to other rules

A route is never reported twice. Whitaker's tools (`whitaker-installer`,
`cargo-dylint`, `dylint-link`) belong to QG-002 in `whitaker-provisioning`, and
the Kani and Verus installers (`kani-verifier`, `cargo-kani`, `prover-tools`,
`rust-prover-tools`) belong to PT-002 in `rust-prover-tooling`. TA-001 skips a
command that names only those tools, and reports the other tools of a command
that names both.

## Exemptions

- **The repository's own crate.** `cargo install --path <dir>` builds a crate
  from the checkout, so it is not a consumed tool and is never reported, and
  neither is a bare `cargo install` that names no crate. A `--path` that is
  absolute, home-relative or climbs out with `..` is outside the checkout and
  is reported, with the tool named by the directory's last segment. A build
  that is the workflow's product installs from the checkout in the same way.
- **The action repository.** The `.github/actions` directory of
  `leynos/shared-actions` implements the routes above and is not audited as a
  second one. A directory of the same name in another repository is a local
  copy and is audited.
- **Named exemptions.** A file that installs the repository's own published
  crate by name (a smoke test of a release, for instance) cannot be told from a
  consumed tool by the checkout alone. Name it in the `exemptions` parameter
  with the repository, the exact path, a rationale and a review trigger. An
  entry with a blank text field is ignored, and an exemption suppresses
  findings only: a surface the reader could not read stays indeterminate. The
  defaults name leynos/whitaker's `release.yml` and `rolling-release.yml`,
  which compile the dependency binaries they publish: that build is the
  workflow's product.

## Scope and limits

- The rule does not interpret shell: a command assembled at run time from a
  variable is not recognized, and `cargo install "$TOOL"` is reported with the
  tool named as written (`$TOOL`). A Makefile is read as text, so
  `$(CARGO) install` is not recognized. Shell keywords (`if`, `then`, `do`,
  `else`, `elif`, `while`, `until`) and `env` assignments introduce a command
  only in command position, so `echo if cargo install tool` is not a finding.
- A workflow, composite action or script the reader could not decode, a
  document that decodes to something other than a mapping, a workflow with no
  readable `jobs` mapping, an action with no readable `runs` mapping, and a
  job, step list, step or `run` that is not the shape GitHub defines, are
  `indeterminate`, not a pass.
- A name taken from the audited repository (a step or job name) has control
  characters replaced before it is written into a finding.
- `cargo build -p <tool>`, `pip install git+...`, `uvx --from git+...`,
  `go install` and `npm install` of a git specifier, which RFC 0001 also lists
  for TA-001, are not read by this package.

## Severity

TA-001 and TA-004 ship at `warning` so the estate can be surveyed before they
block. The `severity` parameter raises them to `error` without a code change.
TA-005 ships at `error`, which `mermaid_cli_severity` controls on its own.

## Running it

Run `concordat artefact rule run tool-acquisition --repo <checkout>`.
