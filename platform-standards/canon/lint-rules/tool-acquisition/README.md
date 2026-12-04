# tool-acquisition

Audits how the root workflows acquire the tools they consume. The audit is
read-only. It evaluates a `policy-input/pr-run-cancellation` envelope (the
decoded root workflows, which this rule shares with `pr-run-cancellation`)
built by `concordat artefact rule run`. The rule implements TA-001 of
[RFC 0001](../../../../docs/rfcs/rfc-0001-binary-only-tool-installation-in-ci.md);
TA-002 and TA-003 are not part of this package.

## Why

A `cargo install <crate>` step compiles the tool from source on every run.
`cargo install merman-cli` cost the estate two to four paid runner minutes a
run (ortho-config 1.9 minutes, actix-v2a 3.7, podbot 1.7) in about thirty
repositories, although shared-actions `install-nixie` has installed Merman from
prebuilt, verified release assets since 20 October (shared-actions #412).
Nothing enforced the change, so the source build crept back. An exactly
versioned, `--locked` build still costs the compile, so those flags neither
raise nor suppress a finding.

## TA-001

A `run:` step in a root workflow whose command word is `cargo install` (with an
optional `+toolchain`) and that names a tool to consume. The finding names the
job and step, the tool, and the route that replaces the step:

- `merman-cli`, `merman` and `nixie`: use
  `leynos/shared-actions/.github/actions/install-nixie@<pin>`.
- any other tool: use `leynos/shared-actions/.github/actions/install-tool@<pin>`
  for a verified release archive, or
  `cargo binstall --no-confirm --locked <tool>` for a published prebuilt binary.

The sensor anchors on the command word, not on the text. It reads an indented
install, one chained with `&&`, `;` or `|`, one after `then`, `do` or `else`, a
continued line, and one behind `NAME=value`, `sudo` or `env` prefixes. It does
not read an `echo` of the text, a quoted argument, or a comment.

## Exemptions

- **The repository's own crate.** `cargo install --path <dir>` builds a crate
  from the checkout, so it is not a consumed tool and is never reported. A
  build that is the workflow's product installs from the checkout in the same
  way.
- **Named exemptions.** A workflow that installs the repository's own published
  crate by name (a smoke test of a release, for instance) cannot be told from a
  consumed tool by the checkout alone. Name it in the `exemptions` parameter
  with the repository, the exact workflow path, a rationale and a review
  trigger. An entry with a blank text field is ignored. The defaults name
  leynos/whitaker's `release.yml` and `rolling-release.yml`, which compile the
  dependency binaries they publish: that build is the workflow's product.

## Scope and limits

- The rule reads `.github/workflows/*.yml` and `*.yaml`. It does not read
  composite actions, Makefiles or scripts, and it does not interpret a command
  assembled at run time from a variable: `cargo install "$TOOL"` is reported,
  with the tool named as written or, for a quoted word, as a name given at run
  time.
- A workflow the reader could not decode, or one with no readable `jobs`
  mapping, is `indeterminate`, not a pass.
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
