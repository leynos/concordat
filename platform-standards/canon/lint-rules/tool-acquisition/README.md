# tool-acquisition

Audits how a checkout acquires the tools it consumes in continuous integration.
The audit is read-only. It evaluates a `policy-input/whitaker-provisioning`
envelope (the decoded workflows and composite actions, and the Makefiles and
scripts as text, which this rule shares with `whitaker-provisioning`) built by
`concordat artefact rule run`. The rule implements TA-001 of
[RFC 0001](../../../../docs/rfcs/rfc-0001-binary-only-tool-installation-in-ci.md);
TA-002 and TA-003 are not part of this package.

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

## Left to other rules

A route is never reported twice. Whitaker's tools (`whitaker-installer`,
`cargo-dylint`, `dylint-link`) belong to QG-002 in `whitaker-provisioning`, and
the Kani and Verus installers (`kani-verifier`, `cargo-kani`, `prover-tools`,
`rust-prover-tools`) belong to PT-002 in `rust-prover-tooling`. TA-001 skips a
command that names only those tools, and reports the other tools of a command
that names both.

## Exemptions

- **The repository's own crate.** `cargo install --path <dir>` builds a crate
  from the checkout, so it is not a consumed tool and is never reported. A
  build that is the workflow's product installs from the checkout in the same
  way.
- **The action repository.** The `.github/actions` directory of
  `leynos/shared-actions` implements the routes above and is not audited as a
  second one. A directory of the same name in another repository is a local
  copy and is audited.
- **Named exemptions.** A file that installs the repository's own published
  crate by name (a smoke test of a release, for instance) cannot be told from a
  consumed tool by the checkout alone. Name it in the `exemptions` parameter
  with the repository, the exact path, a rationale and a review trigger. An
  entry with a blank text field is ignored. The defaults name leynos/whitaker's
  `release.yml` and `rolling-release.yml`, which compile the dependency
  binaries they publish: that build is the workflow's product.

## Scope and limits

- The rule does not interpret shell: a command assembled at run time from a
  variable is not recognized, and `cargo install "$TOOL"` is reported with the
  tool named as a name given at run time. A Makefile is read as text, so
  `$(CARGO) install` is not recognized.
- A workflow, composite action or script the reader could not decode, or a
  workflow with no readable `jobs` mapping, is `indeterminate`, not a pass.
- `cargo build -p <tool>`, `pip install git+...`, `uvx --from git+...`,
  `go install` and `npm install` of a git specifier, which RFC 0001 also lists
  for TA-001, are not read by this package.

## Severity

The rule ships at `warning` so the estate can be surveyed before it blocks. The
`severity` parameter raises every finding to `error` without a code change.

## Running it

```shell
concordat artefact rule run tool-acquisition --repo /path/to/checkout
```
