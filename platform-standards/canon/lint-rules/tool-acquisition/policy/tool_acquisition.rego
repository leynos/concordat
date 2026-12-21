# TA-001: a CI route does not compile, or hand-install, a tool the estate
# ships a shared-actions install action for.
#
# A `cargo install <crate>` command builds the tool from source on every run.
# The estate paid two to four runner minutes a run for `cargo install
# merman-cli` alone, long after shared-actions `install-nixie` began installing
# prebuilt, verified release assets. TA-001 reports each command whose command
# word is `cargo install` and that names a tool to consume, wherever CI could
# run it: a workflow or composite-action `run:` body, a Makefile recipe or a
# script. The finding names the shared-actions action that replaces it:
# `install-nixie` for `merman-cli` and `nixie`, `install-mdtablefix`,
# `install-makeutil` and `install-nfpm` for their tools, and `install-tool` or
# `cargo binstall` for any other. A prebuilt install by hand of a tool that has
# its own action (`cargo binstall merman-cli`) is reported too, because the
# action carries the pin, the verification and the cache that the hand-rolled
# step lacks. A generic `cargo binstall <tool>` is the sanctioned route and is
# never reported.
#
# Whitaker's tools and the provers have their own rules and are not reported
# here, so no route is found twice: QG-002 (`whitaker-provisioning`) owns
# `whitaker-installer`, `cargo-dylint` and `dylint-link`, and PT-002
# (`rust-prover-tooling`) owns the Kani and Verus installers.
#
# RFC 0001 defines two exemptions. This package reads the first from facts and
# the second is a named exemption:
#
# - The repository's own crate under test. `cargo install --path <dir>` builds
#   a crate from the checkout, so it is not a consumed tool and is never
#   reported. A build that is the workflow's product is likewise not reported
#   when it installs from the checkout.
# - Anything else the checkout cannot prove, such as a smoke test that installs
#   the repository's own published crate by name, needs an `exemptions` entry
#   with a rationale and a review trigger. The action repository's own
#   `.github/actions` directory implements the routes and is not audited as a
#   second one.
#
# The sensor anchors on the command word, not on the text: a step that only
# echoes the string `cargo install merman-cli`, or hides it in a quoted
# argument or a comment, is not a finding, while an indented, chained,
# `if`-guarded or `@`-prefixed recipe install is. `--locked`, `--version` and
# `--git` neither raise nor suppress a finding: an exactly versioned source
# build still costs a compile.
#
# This package also ships TA-004 (cargo-binstall bootstraps) and TA-005 (Mermaid
# CLI installs), described where they are defined. TA-002 (digest verification)
# and TA-003 (pin form) from RFC 0001 stay proposed. It shares the Whitaker
# provisioning evidence (workflows and composite actions decoded, Makefiles and
# scripts as text). A shell or Make command it cannot read is not guessed at: a command
# assembled at run time from variables is not recognized, and a surface the
# reader could not decode is indeterminate, never a pass.
package canon.lint_rules.tool_acquisition

import rego.v1

ENVELOPE_KIND := "policy-input/whitaker-provisioning"

default severity := "warning"

severity := data.parameters.severity

default exemptions := []

exemptions := data.parameters.exemptions

default repository_name := null

repository_name := name if {
	is_object(input.repository)
	name := object.get(input.repository, "name", null)
}

finding(rule_id, verdict, path, message) := {
	"rule_id": rule_id,
	"severity": severity,
	"verdict": verdict,
	"path": path,
	"line": 0,
	"msg": message,
}

envelope_ok if {
	input.schema_version == 1
	input.kind == ENVELOPE_KIND
	is_object(input.repository)
	is_array(input.workflows)
	is_array(input.actions)
	is_array(input.scripts)
}

# -- parameters and exemptions ----------------------------------------------------

default action_repository := "leynos/shared-actions"

action_repository := data.parameters.action_repository

default action_directory := ".github/actions"

action_directory := data.parameters.action_directory

# Both text fields must carry a character: an exemption nobody must revisit is
# not a record.
is_exempt(path) if {
	some exemption in exemptions
	is_string(repository_name)
	exemption.repository == repository_name
	exemption.path == path
	trim_space(exemption.rationale) != ""
	trim_space(exemption.review_trigger) != ""
}

# The action repository's own actions implement the routes this rule names, so
# they are not audited as a second one. Only there: a directory of the same
# name elsewhere is a local copy, and is audited like any other surface.
in_action_directory(path) if {
	repository_name == action_repository
	startswith(path, concat("", [action_directory, "/"]))
}

# Evidence the reader could not establish is audited wherever the surface is,
# exemption or not: an exemption suppresses a finding, not a gap in the
# evidence.
read_audited(path) if not in_action_directory(path)

audited(path) if {
	read_audited(path)
	not is_exempt(path)
}

# -- reading a command ----------------------------------------------------------

# Shell and Make comments are prose, not commands, whether they fill a line or
# trail a command. A trailing comment starts at a `#` that follows whitespace
# outside quotes, so `url#fragment` and `"a # b"` keep their text. A lone quote,
# such as an apostrophe in prose, is passed over rather than allowed to hide the
# rest of the line.
code_of(line) := trim_space(regex.find_all_string_submatch_n(
	`^((?:'[^']*'|"[^"]*"|[^\s'"#]#|[^'"#]|['"])*)`,
	line,
	1,
)[0][1])

# A continued line is one command, so its halves are joined before it is read.
command_lines(text) := [line |
	joined := replace(replace(text, "\\\r\n", " "), "\\\n", " ")
	some raw in split(joined, "\n")
	line := code_of(trim_space(raw))
	line != ""
]

# A quoted string is an argument, never a command, and may hold a separator:
# `echo "ok; cargo install tool"`. Its content is dropped before the command
# word is located.
masked(line) := regex.replace(line, `"[^"]*"|'[^']*'`, `""`)

# The same line with its quotes removed and their content kept, so a quoted
# crate (`cargo binstall "merman-cli"`, `cargo install "$package"`) keeps its
# name for classification. It is read only for the arguments of a command that
# `masked` has already located.
dequoted(line) := regex.replace(line, `"([^"]*)"|'([^']*)'`, "$1$2")

# The command position: the start of a line or after a separator, subshell,
# brace group or case-arm `)`, then any shell keywords that introduce a command
# (`if`, `then`, `do`, `else`, `elif`, `while`, `until`), then `!`, a Make
# recipe's `@`, `-` or `+` prefix, `NAME=value` prefixes, `sudo`, and `env`
# with its own options and assignments. A keyword counts only here: `echo if
# cargo install tool` prints the words, it does not run them.
assignment := `[A-Za-z_][A-Za-z0-9_]*=\S*\s+`

command_position := concat("", [
	`(^|[;&|()]|\{\s)\s*((if|then|do|else|elif|while|until)\s+)*(!\s*)?[@+-]*\s*(`, assignment, `)*(sudo\s+)?(env\s+((`, assignment, `)|(-\S+\s+))*)?(`, assignment, `)*`,
])

# `cargo install`, with an optional `+toolchain`. The last group holds the
# arguments, up to the next separator.
install_pattern := concat("", [command_position, `cargo(\s+\+\S+)?\s+install(\s[^;&|)]*)?`])

# `cargo binstall`, `cargo quickinstall` and the `cargo-binstall` binary.
binstall_pattern := concat("", [command_position, `(cargo(\s+\+\S+)?\s+(binstall|quickinstall)|cargo-binstall)(\s[^;&|)]*)?`])

# Options that take their value as the next word. They are removed, with the
# value, before the words that remain are read as crates.
valued_options := `(^|\s)(--version|--vers|--git|--rev|--branch|--tag|--root|--features|-F|--target|--targets|--profile|--bin|--example|--registry|--index|-j|--jobs|--config|--target-dir|--path|--pkg-url|--pkg-fmt|--manifest-path|--install-path|--strategies|--disable-strategies|--min-tls-version|--rate-limit|--github-token|--signing-pubkey|--maximum-resolution-timeout)\s+\S+`

arguments(pattern, text) := [args |
	some line in command_lines(text)
	found := regex.find_all_string_submatch_n(pattern, masked(line), -1)
	named := regex.find_all_string_submatch_n(pattern, dequoted(line), -1)
	some index, match in found
	args := trim_space(argument_of(match, named, index, count(found)))
]

# The arguments from the dequoted line when it holds the same commands as the
# masked one, so each is read with its quoted words intact. A quoted string
# that held a separator makes the two disagree, and the masked arguments are
# read instead.
argument_of(match, named, index, total) := named[index][count(named[index]) - 1] if count(named) == total

argument_of(match, named, _, total) := match[count(match) - 1] if count(named) != total

# `--path <dir>` or `--path=<dir>` builds a crate from the directory it names.
path_value(args) := regex.find_all_string_submatch_n(`(^|\s)--path[\s=](\S+)`, args, 1)[0][2]

# A directory outside the checkout is not the repository's own crate: an
# absolute or home-relative path, or one that climbs out with `..`.
outside_checkout(path) if regex.match(`^(/|~|\.\./|.*/\.\./|\.\.$|.*/\.\.$)`, path)

installs_from_checkout(args) if {
	path := path_value(args)
	not outside_checkout(path)
}

# `cargo install --list` and `--help` read the installed set; they install
# nothing.
installs_nothing(args) if regex.match(`(^|\s)(--list|--help|-h)(\s|$)`, args)

# The crates a command names, without their `@version`. A variable or an
# expression is named as it is written, quotes removed.
crates(args) := [crate |
	words := regex.split(`\s+`, trim_space(regex.replace(args, valued_options, " ")))
	some word in words
	word != ""
	not startswith(word, "-")
	crate := split(word, "@")[0]
]

# `cargo install --git <url>` with no crate names the repository's last path
# segment.
git_tool(args) := tool if {
	match := regex.find_all_string_submatch_n(`(^|\s)--git[\s=](\S+)`, args, 1)
	parts := regex.split(`/`, trim_suffix(match[0][2], "/"))
	tool := trim_suffix(parts[count(parts) - 1], ".git")
}

# The directory a build from outside the checkout names, by its last segment.
path_tool(args) := tool if {
	path := path_value(args)
	outside_checkout(path)
	parts := regex.split(`/`, trim_suffix(path, "/"))
	tool := parts[count(parts) - 1]
}

# A command that names no crate, no Git source and no outside path installs
# nothing to consume: a bare `cargo install` builds the crate in the current
# directory, which is the repository's own.
tools(args) := crates(args) if count(crates(args)) > 0

tools(args) := [git_tool(args)] if {
	count(crates(args)) == 0
	git_tool(args)
}

tools(args) := [path_tool(args)] if {
	count(crates(args)) == 0
	not git_tool(args)
	path_tool(args)
}

# -- remediation ----------------------------------------------------------------

# The tools the estate ships a shared-actions install action for, and the
# action. A prebuilt install by hand of one of these is a finding too.
routes := {
	"merman-cli": "install-nixie",
	"merman": "install-nixie",
	"nixie": "install-nixie",
	"mdtablefix": "install-mdtablefix",
	"makeutil": "install-makeutil",
	"nfpm": "install-nfpm",
}

# Tools another rule owns, so this rule never reports a route twice: QG-002
# owns the Whitaker tools and PT-002 owns the provers.
owned_elsewhere := {
	"whitaker-installer",
	"cargo-dylint",
	"dylint-link",
	"kani-verifier",
	"cargo-kani",
	"prover-tools",
	"rust-prover-tools",
}

routed_actions(tool_list) := {routes[tool] | some tool in tool_list; tool in object.keys(routes)}

unrouted_tools(tool_list) := [tool | some tool in tool_list; not tool in object.keys(routes)]

action_reference(action) := sprintf("`uses: %s/%s/%s@<pin>`", [action_repository, action_directory, action])

# One clause per action, naming the tools it installs, then one for every tool
# that has no action of its own, so a command that mixes the two is told how to
# install each tool.
remedy_clauses(tool_list) := array.concat(
	[sprintf("%s for %s", [action_reference(action), concat(", ", [tool | some tool in tool_list; routes[tool] == action])]) | some action in sort(routed_actions(tool_list))],
	[sprintf("`uses: %s/%s/install-tool@<pin>` for a verified release archive, or `cargo binstall --no-confirm --locked <tool>` for a published prebuilt binary, for %s", [action_repository, action_directory, concat(", ", unrouted_tools(tool_list))]) | count(unrouted_tools(tool_list)) > 0],
)

remedy(tool_list) := sprintf("replace it with %s, which install prebuilt, verified release assets", [concat("; and with ", remedy_clauses(tool_list))])

# -- surfaces -------------------------------------------------------------------

workflow_parsed(workflow) := parsed if {
	is_object(workflow)
	parsed := object.get(workflow, "parsed", null)
	is_object(parsed)
}

workflow_path(workflow) := path if {
	is_object(workflow)
	path := object.get(workflow, "path", null)
	is_string(path)
}

workflow_path(workflow) := ".github/workflows" if {
	not is_string(object.get(workflow, "path", null))
}

# A name comes from the audited repository, and the finding is written to an
# operator's terminal, so control characters are replaced rather than carried.
printable(text) := regex.replace(text, `[[:cntrl:]]`, " ")

step_name(step, index) := printable(name) if {
	name := object.get(step, "name", null)
	is_string(name)
} else := sprintf("#%d", [index + 1])

# Every `run:` body, with where it is: a workflow job and step, a composite
# action step, or a whole Makefile or script.
run_bodies contains [path, where, run] if {
	some workflow in input.workflows
	parsed := workflow_parsed(workflow)
	path := workflow_path(workflow)
	jobs := object.get(parsed, "jobs", {})
	is_object(jobs)
	some job_id, job in jobs
	is_object(job)
	steps := object.get(job, "steps", [])
	is_array(steps)
	some index, step in steps
	is_object(step)
	run := object.get(step, "run", null)
	is_string(run)
	where := sprintf("job %s step %s", [printable(job_id), step_name(step, index)])
}

run_bodies contains [path, where, run] if {
	some action in input.actions
	parsed := workflow_parsed(action)
	path := workflow_path(action)
	runs := object.get(parsed, "runs", {})
	is_object(runs)
	steps := object.get(runs, "steps", [])
	is_array(steps)
	some index, step in steps
	is_object(step)
	run := object.get(step, "run", null)
	is_string(run)
	where := sprintf("step %s", [step_name(step, index)])
}

run_bodies contains [script.path, "", script.text] if {
	some script in input.scripts
	is_object(script)
	is_string(script.text)
}

location(path, where) := path if where == ""

location(path, where) := sprintf("%s %s", [path, where]) if where != ""

# -- TA-001: a consumed tool built from source ---------------------------------

deny contains f if {
	envelope_ok
	some [path, where, run] in run_bodies
	audited(path)
	some args in arguments(install_pattern, run)
	not installs_from_checkout(args)
	not installs_nothing(args)
	tool_list := [tool | some tool in tools(args); not tool in owned_elsewhere]
	count(tool_list) > 0
	msg := sprintf(
		"%s compiles %s from source with `cargo install`, costing a build on every run; %s",
		[location(path, where), concat(", ", tool_list), remedy(tool_list)],
	)
	f := finding("TA-001", "noncompliant", path, msg)
}

# -- TA-001: a prebuilt install by hand of a tool with its own action -----------

deny contains f if {
	envelope_ok
	some [path, where, run] in run_bodies
	audited(path)
	some args in arguments(binstall_pattern, run)
	tool_list := [tool | some tool in crates(args); tool in object.keys(routes)]
	count(tool_list) > 0
	msg := sprintf(
		"%s installs %s by hand with `cargo binstall`, which carries none of the pin, verification and cache of the shared action; %s",
		[location(path, where), concat(", ", tool_list), remedy(tool_list)],
	)
	f := finding("TA-001", "noncompliant", path, msg)
}

# -- TA-004: cargo-binstall installed by a route other than the shared actions ----

# cargo-binstall is installed once, checksum-verified, by `setup-rust` or
# `install-binstall`; `install-nixie`, `install-mdtablefix`, `install-whitaker`
# and the prover installer (`rust-prover-tools`) bring it with them. A
# hand-rolled step is a second pin, with no digest check and no shared cache.
binstall_route := sprintf(
	"use `uses: %s/%s/setup-rust@<pin>` or `uses: %s/%s/install-binstall@<pin>`, which install one checksum-verified cargo-binstall; a job that uses `install-nixie`, `install-mdtablefix`, `install-whitaker` or the prover installer (`rust-prover-tools`) already has it",
	[action_repository, action_directory, action_repository, action_directory],
)

# Every step with its place, so `uses:` and `with:` can be read beside `run:`.
steps_of contains [path, where, step] if {
	some workflow in input.workflows
	parsed := workflow_parsed(workflow)
	path := workflow_path(workflow)
	jobs := object.get(parsed, "jobs", {})
	is_object(jobs)
	some job_id, job in jobs
	is_object(job)
	steps := object.get(job, "steps", [])
	is_array(steps)
	some index, step in steps
	is_object(step)
	where := sprintf("job %s step %s", [printable(job_id), step_name(step, index)])
}

steps_of contains [path, where, step] if {
	some action in input.actions
	parsed := workflow_parsed(action)
	path := workflow_path(action)
	runs := object.get(parsed, "runs", {})
	is_object(runs)
	steps := object.get(runs, "steps", [])
	is_array(steps)
	some index, step in steps
	is_object(step)
	where := sprintf("step %s", [step_name(step, index)])
}

# The tools a `taiki-e/install-action` step names: a comma, space or newline
# separated list, each entry optionally `@version`.
install_action_tools(step) := [tool |
	inputs := object.get(step, "with", {})
	is_object(inputs)
	list := object.get(inputs, "tool", "")
	is_string(list)
	some entry in regex.split(`[\s,]+`, list)
	entry != ""
	tool := split(entry, "@")[0]
]

# The route a step takes to cargo-binstall, when it is not a shared action.
binstall_bootstrap(step) := "the `cargo-bins/cargo-binstall` action" if {
	uses := object.get(step, "uses", null)
	is_string(uses)
	regex.match(`^cargo-bins/cargo-binstall(@|/|$)`, uses)
}

binstall_bootstrap(step) := "`taiki-e/install-action`" if {
	uses := object.get(step, "uses", null)
	is_string(uses)
	regex.match(`^taiki-e/install-action(@|/|$)`, uses)
	"cargo-binstall" in install_action_tools(step)
}

# `curl` or `wget`, with the arguments up to the next separator, so the target
# must be named by the fetch itself and not by a later command on the line.
fetch_pattern := concat("", [command_position, `(curl|wget)(\s[^;&|)]*)?`])

# A command that installs it: `cargo binstall cargo-binstall` upgrades it by
# itself (a `cargo install` of it is TA-001's, as for any other tool), and the
# upstream installer script or a release archive may be fetched by hand.
bootstrap_commands contains [path, where, "`cargo binstall cargo-binstall`"] if {
	some [path, where, run] in run_bodies
	some line in command_lines(run)
	some args in arguments(binstall_pattern, line)
	"cargo-binstall" in crates(args)
}

bootstrap_commands contains [path, where, "a downloaded installer or release archive"] if {
	some [path, where, run] in run_bodies
	some line in command_lines(run)
	some args in arguments(fetch_pattern, line)
	regex.match(`install-from-binstall-release\.sh|cargo-bins/cargo-binstall`, args)
}

deny contains f if {
	envelope_ok
	some [path, where, step] in steps_of
	audited(path)
	route := binstall_bootstrap(step)
	msg := sprintf(
		"%s installs cargo-binstall through %s; %s",
		[location(path, where), route, binstall_route],
	)
	f := finding("TA-004", "noncompliant", path, msg)
}

deny contains f if {
	envelope_ok
	some [path, where, route] in bootstrap_commands
	audited(path)
	msg := sprintf(
		"%s installs cargo-binstall through %s; %s",
		[location(path, where), route, binstall_route],
	)
	f := finding("TA-004", "noncompliant", path, msg)
}

# -- TA-001: evidence the reader could not establish -----------------------------

# Every reason a surface cannot be read as steps and commands. Each is a
# statement about what the reader could not establish, so none is a pass.
unestablished contains [".github", "has an entry that is not an object"] if {
	some document in array.concat(input.workflows, input.actions)
	not is_object(document)
}

unestablished contains [workflow_path(document), sprintf("could not be read (%v)", [reason])] if {
	some document in array.concat(input.workflows, input.actions)
	is_object(document)
	reason := object.get(document, "error", null)
	reason != null
}

unestablished contains [script.path, sprintf("could not be read (%v)", [script.error])] if {
	some script in input.scripts
	is_object(script)
	object.get(script, "error", null) != null
}

# A document that decoded to a scalar, a list or nothing.
unestablished contains [workflow_path(document), "decoded to something other than a mapping"] if {
	some document in array.concat(input.workflows, input.actions)
	is_object(document)
	object.get(document, "error", null) == null
	not is_object(object.get(document, "parsed", null))
}

unestablished contains [workflow_path(workflow), "has no readable `jobs` mapping"] if {
	some workflow in input.workflows
	parsed := workflow_parsed(workflow)
	not is_object(object.get(parsed, "jobs", null))
}

unestablished contains [workflow_path(action), "has no readable `runs` mapping"] if {
	some action in input.actions
	parsed := workflow_parsed(action)
	not is_object(object.get(parsed, "runs", null))
}

# What holds steps: a job of a workflow, or the `runs` of a composite action.
step_holders contains [workflow_path(workflow), sprintf("job %s", [printable(job_id)]), job] if {
	some workflow in input.workflows
	parsed := workflow_parsed(workflow)
	jobs := object.get(parsed, "jobs", null)
	is_object(jobs)
	some job_id, job in jobs
}

step_holders contains [workflow_path(action), "`runs`", runs] if {
	some action in input.actions
	parsed := workflow_parsed(action)
	runs := object.get(parsed, "runs", null)
	is_object(runs)
}

unestablished contains [path, sprintf("has %s that is not a mapping", [label])] if {
	some [path, label, holder] in step_holders
	not is_object(holder)
}

unestablished contains [path, sprintf("has %s whose `steps` is not a list", [label])] if {
	some [path, label, holder] in step_holders
	is_object(holder)
	steps := object.get(holder, "steps", [])
	not is_array(steps)
}

unestablished contains [path, sprintf("has a step of %s that is not a mapping", [label])] if {
	some [path, label, holder] in step_holders
	is_object(holder)
	steps := object.get(holder, "steps", [])
	is_array(steps)
	some step in steps
	not is_object(step)
}

unestablished contains [path, sprintf("has a step of %s whose `run` is not a string", [label])] if {
	some [path, label, holder] in step_holders
	is_object(holder)
	steps := object.get(holder, "steps", [])
	is_array(steps)
	some step in steps
	is_object(step)
	run := object.get(step, "run", null)
	run != null
	not is_string(run)
}

deny contains f if {
	envelope_ok
	some [path, reason] in unestablished
	read_audited(path)
	f := finding("TA-001", "indeterminate", path, sprintf("%s %s, so whether it compiles a consumed tool is unknown", [path, reason]))
}

# -- TA-005: Mermaid CLI and its browser installed in CI ----------------------------

# Mermaid CLI (`mmdc`) renders through a Chrome that Puppeteer downloads. A
# change to Puppeteer's own command line broke that download and, with it,
# unrelated builds, in jobs that already had Merman. Each break drew pull
# requests that repaired the browser install instead of removing it, so the
# finding says not to, and it blocks although the rest of this package warns.
#
# It reads workflow and composite-action steps only: a Makefile or script may be
# a developer's own set-up. The action repository is audited too, because no
# shared action installs Mermaid CLI.

default mermaid_cli_severity := "error"

mermaid_cli_severity := data.parameters.mermaid_cli_severity

default mermaid_cli_exceptions := []

mermaid_cli_exceptions := data.parameters.mermaid_cli_exceptions

# The package as one word: scoped or a GitHub shorthand, with any version, behind
# an alias (`mmdc@npm:`) or an option (`--package=`).
mermaid_package := `(^|[=:/@])@?mermaid-js/mermaid-cli(\.git)?([@#/].*)?$`

manager_pattern := concat("", [command_position, `(corepack\s+)?(npm|pnpm|yarn|bun)(\s[^;&|)]*)?`])

# The subcommands that install a package, with npm's and Bun's short spellings.
installing_verbs := {"install", "i", "in", "ins", "add", "a", "install-test", "it"}

execute_pattern := concat("", [
	command_position,
	`(corepack\s+)?(npx|pnpx|bunx|npm(\s+-\S+)*\s+(exec|x)|bun(\s+-\S+)*\s+x|(pnpm|yarn)(\s+-\S+)*\s+dlx)(\s[^;&|)]*)?`,
])

# Package-manager options that take the next word as their value. Only spellings
# that take a value in every manager belong here: `-w` is a flag to pnpm.
manager_options := `(^|\s)(--cache|--registry|--prefix|--userconfig|--loglevel|--script-shell|--dir|-C|--cwd|--filter|--call|-c)\s+\S+`

# `--package` names what `npx` and its relatives fetch, and may repeat.
package_option := `(^|\s)(--package|-p)[\s=](\S+)`

# The options before the command. Later ones belong to the command, which may
# reuse a spelling: `-p` is also Mermaid CLI's own Puppeteer configuration.
leading_options := `^((--package|-p)[\s=]\S+(\s+|$)|-\S+(\s+|$))*`

without_manager_options(args) := trim_space(regex.replace(args, manager_options, " "))

runner_options(args) := regex.find_n(leading_options, without_manager_options(args), 1)[0]

words_of(args) := [word | some word in regex.split(`\s+`, args); word != ""]

# The words that are neither options nor the values of options.
operands(args) := [word |
	some word in words_of(without_manager_options(args))
	not startswith(word, "-")
]

installs(found) if found[0] in installing_verbs

installs(found) if {
	found[0] == "global"
	found[1] in installing_verbs
}

installs(found) if {
	found[0] == "workspace"
	found[2] in installing_verbs
}

fetches_mermaid_cli(run) if {
	some args in arguments(manager_pattern, run)
	installs(operands(args))
	some word in words_of(args)
	regex.match(mermaid_package, word)
}

fetches_mermaid_cli(run) if {
	some args in arguments(execute_pattern, run)
	some match in regex.find_all_string_submatch_n(package_option, runner_options(args), -1)
	regex.match(mermaid_package, match[3])
}

# Without `--package`, the first operand is fetched and run. Every later word
# belongs to that command: `npx prettier --check mmdc` formats a file.
fetches_mermaid_cli(run) if {
	some args in arguments(execute_pattern, run)
	not regex.match(package_option, runner_options(args))
	command := operands(args)[0]
	regex.match(concat("", [mermaid_package, `|^mmdc(@.*)?$`]), command)
}

# Every list of steps, with the job that holds it (null in an action),
# so that an exception can be tied to one step among its siblings.
step_lists contains [workflow_path(workflow), job_id, steps] if {
	some workflow in input.workflows
	jobs := object.get(workflow_parsed(workflow), "jobs", {})
	is_object(jobs)
	some job_id, job in jobs
	is_object(job)
	steps := object.get(job, "steps", [])
	is_array(steps)
}

step_lists contains [workflow_path(action), null, steps] if {
	some action in input.actions
	runs := object.get(workflow_parsed(action), "runs", {})
	is_object(runs)
	steps := object.get(runs, "steps", [])
	is_array(steps)
}

step_place(null, step, index) := sprintf("step %s", [step_name(step, index)])

step_place(job_id, step, index) := sprintf("job %s step %s", [printable(job_id), step_name(step, index)]) if is_string(job_id)

# An exception covers one step, found by its name in one job of one file. It must
# say what Merman cannot do, why this job needs the browser, and when to look
# again. A name that two steps share identifies neither.
has_mermaid_cli_exception(path, job_id, steps, name) if {
	some exception in mermaid_cli_exceptions
	is_string(repository_name)
	exception.repository == repository_name
	exception.path == path
	object.get(exception, "job", null) == job_id
	exception.step == name
	count([step | some step in steps; is_object(step); object.get(step, "name", null) == name]) == 1
	every field in ["missing_behaviour", "browser_reason", "review_trigger"] {
		trim_space(exception[field]) != ""
	}
}

deny contains f if {
	envelope_ok
	some [path, job_id, steps] in step_lists
	some index, step in steps
	is_object(step)
	run := object.get(step, "run", null)
	is_string(run)
	fetches_mermaid_cli(run)
	not has_mermaid_cli_exception(path, job_id, steps, object.get(step, "name", null))
	msg := sprintf(
		"%s installs Mermaid CLI (`mmdc`), which needs a browser that diagram validation does not. Do not pin, repair or cache the browser install: delete the step, use %s, which installs a prebuilt merman-cli, and validate with `nixie --renderer merman`",
		[location(path, step_place(job_id, step, index)), action_reference("install-nixie")],
	)
	f := object.union(finding("TA-005", "noncompliant", path, msg), {"severity": mermaid_cli_severity})
}

# -- EN-001: an envelope this policy was not written for -------------------------

deny contains f if {
	not envelope_ok
	f := finding("EN-001", "indeterminate", ".", "the policy input is not a schema-1 policy-input/whitaker-provisioning envelope")
}
