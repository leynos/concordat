# yaml-lint-baseline

Audits a checkout's YAML and GitHub Actions workflow linting. The sensor is a
Conftest/Rego policy evaluated over a `policy-input/yaml-lint-baseline`
envelope built by `concordat artefact rule run`. Makefile facts come from the
pinned `makeutil parse` command, the yamllint and actionlint configurations and
each GitHub Actions workflow from a YAML decode, and the estate yamllint base
file as its SHA-256. The policy never reparses any of those formats itself.

The reference wiring is a root Makefile whose `lint` target reaches both tools,

```make
YAMLLINT ?= yamllint
ACTIONLINT ?= actionlint

lint: yamllint actionlint

yamllint:
	git ls-files -z '*.yml' '*.yaml' | xargs -0 -r $(YAMLLINT) --strict --

actionlint:
	$(ACTIONLINT)
```

A recipe may instead buffer the listing in a temporary file, so the linter
starts only after Git has enumerated the whole tree:

```make
yamllint:
	@tmp=$$(mktemp) || exit 1; \
	trap 'rm -f "$$tmp"' EXIT; \
	git ls-files -z '*.yml' '*.yaml' >"$$tmp" && \
	xargs -0 -r $(YAMLLINT) --strict -- <"$$tmp"
```

with the estate base file copied to `.yamllint-estate.yml`, a thin
`.yamllint.yml` that extends it, `.github/actionlint.yaml` declaring the estate
runner labels, and a CI job that installs the pinned tools before it runs
`make lint`:

```yaml
- uses: leynos/shared-actions/.github/actions/install-yaml-lint@<SHA>
- run: make lint
```

The canonical files are under `platform-standards/canon/lint/yaml/`. yamllint
resolves `extends:` against the current directory, so it must run from the
repository root, as the Makefile's recipes do.

## Checks

- **YL-001** (error): a recipe reachable from `lint` runs `yamllint --strict`
  (or `-s`) over a `git ls-files` list with every pathspec in `yaml_pathspecs`
  (`*.yml` and `*.yaml` by default), and its exit status reaches Make. The list
  may be piped to `xargs`, or buffered by the guarded form above. That form
  needs all of: one `mktemp` invocation assigned under `|| exit N` with a
  non-zero status (plain arguments such as `-t yaml.XXXXXX` are allowed, but a
  separator, redirection or expansion inside the substitution is not); the same
  shell variable written by `git ls-files -z` and read by `xargs -0`; `&&`
  between the redirection and `xargs`, so a failed or partial enumeration never
  reaches the linter; and no trap other than `trap 'rm -f "$VAR"' EXIT`, which
  may be omitted. A `git ls-files` whose output is discarded does not count.
  Pathspecs are compared as whole arguments after one matching outer quote pair
  is removed, so `*.yml.bak` is not `*.yml`, nested quoting such as `"'*.yml'"`
  is refused, and a wildcard must be quoted so the shell never expands it
  before Git runs. `git ls-files` options other than `-z`, `-c`/`--cached` and
  `--full-name` are refused, because they select another set or annotate the
  names; `-z` must appear before `--`, since after it every word is a pathspec
  and Git writes newline-delimited names. The command word must end at the tool
  name, so `yamllint-helper` is a different executable and proves nothing; the
  `mktemp` in the guard takes the same boundary, so `mktemp-helper` cannot
  stand in for it. `--strict` is read from the fed invocation, and that
  invocation must be the one whose exit status reaches Make; a second
  `yamllint --strict good.yml` does not stand in for it, and a `--strict`
  written after `--` is a file name rather than an option. Tool arguments in
  both forms must be plain words: the shell expands them first, so `$((tmp=0))`
  can point the redirection at another file and `$${YAMLLINT_FLAGS}` can add
  `--help` to the fed invocation, while a whole `$(VAR)` the policy cannot
  resolve is reported as indeterminate. Quotes are refused because the shell
  removes them, turning `--"help"` into `--help`; `#` is refused because it
  starts a comment that can swallow the redirection; and glob characters are
  refused because an unquoted `--*` expands to a file name such as `--help`.
  `xargs` may use only `-0`/`--null`, `-r`/`--no-run-if-empty`, `-n`, `-L`,
  `-P` or `-s` with a numeric operand, `-t`/`--verbose` and `-x`/`--exit`;
  anything else is refused, because `-a`/`--arg-file` reads another list,
  `-d`/`--delimiter` replaces the NUL delimiter, `-I`/`-i`/`--replace` stops
  the names being appended, and `--help`, `--show-limits` and `--version` print
  and exit. An option's operand is read where it stands, so `xargs -P -0`
  consumes `-0` as the parallelism count and is refused. `xargs` options must
  be spelled in full: `getopt` accepts long-option abbreviations and grouped
  short options such as `-raother.list`, and the shell removes quotes from
  `--"help"`. The piped form also needs `-0` or `--null`, so the NUL-delimited
  listing is split as Git wrote it. A `--` must appear among the linter's
  arguments in both forms, because a tracked file can be named `-v/notes.yml`
  and yamllint would read it as its own option and print a version instead of
  linting. A `<` in the arguments is refused too, because `</dev/null` is
  applied to `xargs`, which then reads no names and lets `-r` exit zero. The
  producer must start a command, so `true || git ls-files ... | xargs ...`
  describes a pipeline the shell never runs, and neither does one shown inside
  a quoted argument. The only accepted leading assignments are `LC_ALL` and
  `LANG`: another name, `GIT_INDEX_FILE` in particular, would change which
  index Git reads. (`LC_ALL=C git ls-files ...`), a subshell opened at the
  recipe start or after `;` or `&`, and the usual recipe prefixes are command
  positions too, and remain valid; a subshell directly after any pipe is not,
  because a skipped subshell must not count as enumeration. A tool name must
  end at a blank: `actionlint; echo done` has no actionlint arguments, and a
  name glued to a word character, such as `yamllint+helper`, is a different
  program. `$$` is shell syntax, not a Make reference, so `$$(mktemp)` is not
  an unresolved variable, but an expansion like `-shellcheck="$${SHELLCHECK}"`
  is reported as indeterminate because an empty value would switch the
  integration off. The `mktemp` guard's `exit` status must be 1 to 255: a shell
  keeps the low eight bits, so `exit 256` is success. A `;` must follow the
  status: `mktemp || exit 1 git ls-files ...` makes Git part of the `exit`
  argument list, so when `mktemp` succeeds the `||` skips the whole list and
  Git never runs, and when it fails the shell refuses `exit`'s extra arguments
  and continues. Either way the target can succeed without enumerating
  anything. The `mktemp` arguments are the file-creating forms only, because
  `mktemp -d` makes a directory the listing cannot be written through. A
  Makefile that sets `.ONESHELL` is indeterminate, because the target's status
  is then its last line's and a later line can hide a failed enumeration or
  lint. A backslash-newline continuation is read as the one shell line Make
  passes it as, and separates words only where a blank or separator already
  precedes the backslash or blanks follow the newline; a continuation inside a
  word joins its neighbours, so `'*.yml'` and `'*.yaml'` split only by a
  backslash-newline form one pathspec and are refused. `-d`/`--config-data` (in
  every spelling), `-c`/`--config-file` naming any file but `.yamllint.yml`, and
  `--no-warnings` are refused, because they replace the estate configuration
  or hide what `--strict` fails on, and so is a recipe that only prints
  `--version`, `--help` or `--list-files`. An option spelling outside the set
  the policy reads is refused too, because `argparse` accepts any unambiguous
  prefix: `--he` and `--vers` reach the informational flags above. A flag
  behind a Make variable the policy cannot resolve is indeterminate.
- **YL-002** (error): a recipe reachable from `lint` runs actionlint with a
  binding exit status and without an empty `-shellcheck` value (`-shellcheck=`,
  `-shellcheck ""`), which would switch off the script analysis that makes
  actionlint worth running; a recipe that only prints `-version` is refused.
- **YL-003** (error): `.yamllint-estate.yml` has a digest in `base_sha256s`,
  `.yamllint.yml` extends it and sets only the keys in `local_allowed_keys`
  (`extends` and `ignore` by default), and neither `.yamllint` nor
  `.yamllint.yaml` exists, because yamllint reads those before `.yamllint.yml`
  and they would silently replace it. The user-global
  `$XDG_CONFIG_HOME/yamllint/config` is not a repository file and is not
  audited. A local `ignore` replaces the base's rather than adding to it.
- **YL-004** (error): `.github/actionlint.yaml` (or `.yml`) exists and lists
  every label in `runner_labels` (`ubicloud-*` by default) under
  `self-hosted-runner.labels`. Applies when the checkout has workflows.
- **YL-005** (error): every enabled CI step that runs `make lint` (in command
  position, path-qualified or not, not quoted text or a comment, not a dry run,
  and without `continue-on-error` or a trailing `|| true`) has an earlier
  enabled step in the same job using `installer_action`, pinned to a full
  commit SHA; some job runs `make lint` at all; no enabled `run:` step matches a
  `hand_rolled_patterns` entry (a `uv tool install yamllint`, an actionlint
  download, an `apt install shellcheck`); and no step uses a `lint_actions`
  entry. A job that calls a reusable workflow leaves the absence of a lint job
  indeterminate, because the policy cannot see inside it.

A checkout with no YAML file is out of scope. Every check fails closed: a
Makefile with includes, conditional rules on the lint path, dynamic recursive
Make or a recovered parse, and a configuration or workflow that cannot be
decoded, each produce an `indeterminate` finding rather than a pass. A guarded
recipe that departs from the accepted shape is judged as an ordinary recipe, so
a wrong or missing variable, a `;` instead of `&&`, a discarded or mismatched
temporary file, or a trap that could mask the status is reported as a missing
enumeration or a soft skip, never accepted.

Two shapes stay provable. A recursive `$(MAKE) [flags] target` is a proven edge
when its flags are limited to `--no-print-directory`, `--silent`, `--quiet` and
`-s`, which change only how the sub-make reports; any other flag (`-C`, `-f`,
`-j`, `-k`, `-o`) leaves the closure unproven, as does an option-shaped token
read as a target (`$(MAKE) --silent -n`), a leading `-` that ignores the
sub-make's failure, and any assignment before `$(MAKE)`, which reaches the
sub-make as a variable or a flag (`MAKEFLAGS=-n $(MAKE) ...`,
`YAMLLINT=echo $(MAKE) ...`), with or without a recipe prefix. A `.IGNORE`
special target, global or naming a target the closure reaches, hides recipe
failures from `lint` and leaves the path unproven. Both that check and the
check for a recipe overridden by a second rule read target names after the
policy's variable expansion, so `$(SPECIAL): ...` with
`SPECIAL := .IGNORE other` is read as `.IGNORE`. A rule whose target names a
variable the policy cannot resolve (one assigned twice or under a condition,
such as a `$(TOOLS):` rule) leaves the closure unproven, because it could be
either. The expansion substitutes the values the Makefile facts record; it does
not model when Make reads a `:=` assignment, so a `:=` whose value names a
variable assigned on a later line is outside what this audit proves. A target
split across plain rules (`lint: a b` and, further down, `lint: c`) is proven
too, because Make merges their prerequisites; it is unproven when more than one
rule for any target the closure reaches carries a recipe, since Make keeps the
later recipe and warns.

The checks that read the Makefile prove the shape of the lint path, not that
the tools run to completion on the repository's YAML; that is what the lint
lane itself proves.

## Parameters

The defaults in `rule.yaml` are the estate standard. `base_sha256s` lists the
accepted digests of `.yamllint-estate.yml`, so a revision of the base can be
introduced while consumers catch up. `fixtures/generate.py` records one
envelope per scenario and bundles them with these defaults into
`fixtures/data.json`, which `conftest verify` runs `policy/` against.

## Regenerating the fixtures

```shell
uv run python \
  platform-standards/canon/lint-rules/yaml-lint-baseline/fixtures/generate.py
```

The pinned `makeutil` must be on `PATH`.
