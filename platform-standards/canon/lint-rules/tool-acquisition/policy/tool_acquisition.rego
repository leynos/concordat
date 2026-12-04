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
# This package ships TA-001 only; TA-002 (digest verification) and TA-003
# (pin form) from RFC 0001 stay proposed. It shares the Whitaker provisioning
# evidence (workflows and composite actions decoded, Makefiles and scripts as
# text). A shell or Make command it cannot read is not guessed at: a command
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

audited(path) if {
	not in_action_directory(path)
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

# The command position: the start of a line or after a separator, subshell,
# brace group, `!` or shell keyword, behind a Make recipe's `@`, `-` or `+`
# prefix, `NAME=value` prefixes, `sudo` or `env`.
command_position := `(^|[;&|(!]|\{\s|\bthen\b|\bdo\b|\belse\b|\bif\b)\s*[@+-]*\s*([A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(sudo\s+)?(env\s+)?`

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
	some match in regex.find_all_string_submatch_n(pattern, masked(line), -1)
	args := trim_space(match[count(match) - 1])
]

# `--path <dir>` or `--path=<dir>` builds a crate from the checkout.
installs_from_checkout(args) if regex.match(`(^|\s)--path(\s|=)`, args)

# `cargo install --list` and `--help` read the installed set; they install
# nothing.
installs_nothing(args) if regex.match(`(^|\s)(--list|--help|-h)(\s|$)`, args)

# A quoted word reaches here with its content masked, so a crate the step
# quotes or computes (`"$package"`) has no name the reader can state.
named(word) := "(a name given at run time)" if word == `""`

named(word) := word if word != `""`

# The crates a command names, without their `@version`. A variable or an
# expression is named as it is written.
crates(args) := [crate |
	words := regex.split(`\s+`, trim_space(regex.replace(args, valued_options, " ")))
	some word in words
	word != ""
	not startswith(word, "-")
	crate := named(split(word, "@")[0])
]

# `cargo install --git <url>` with no crate names the repository's last path
# segment.
git_tool(args) := tool if {
	match := regex.find_all_string_submatch_n(`(^|\s)--git[\s=](\S+)`, args, 1)
	parts := regex.split(`/`, trim_suffix(match[0][2], "/"))
	tool := trim_suffix(parts[count(parts) - 1], ".git")
}

tools(args) := crates(args) if count(crates(args)) > 0

tools(args) := [git_tool(args)] if {
	count(crates(args)) == 0
	git_tool(args)
}

tools(args) := ["(unnamed)"] if {
	count(crates(args)) == 0
	not git_tool(args)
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

remedy(tool_list) := sprintf("replace it with `uses: %s/%s/%s@<pin>`, which installs the tool from prebuilt, verified release assets", [action_repository, action_directory, concat("`, `", sort(routed_actions(tool_list)))]) if {
	count(routed_actions(tool_list)) == 1
}

remedy(tool_list) := sprintf("replace it with the shared-actions actions %s, one per tool, which install prebuilt, verified release assets", [concat(" and ", [sprintf("`%s`", [a]) | some a in sort(routed_actions(tool_list))])]) if {
	count(routed_actions(tool_list)) > 1
}

remedy(tool_list) := sprintf("replace it with `uses: %s/%s/install-tool@<pin>` for a verified release archive, or with `cargo binstall --no-confirm --locked <tool>` for a published prebuilt binary", [action_repository, action_directory]) if {
	count(routed_actions(tool_list)) == 0
}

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

step_name(step, index) := name if {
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
	where := sprintf("job %s step %s", [job_id, step_name(step, index)])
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

# -- TA-001: evidence the reader could not establish -----------------------------

deny contains f if {
	envelope_ok
	some workflow in input.workflows
	not is_object(workflow)
	f := finding("TA-001", "indeterminate", ".github/workflows", "a workflow entry is not an object, so whether it compiles a consumed tool is unknown")
}

unreadable contains [workflow_path(document), reason] if {
	some document in array.concat(input.workflows, input.actions)
	is_object(document)
	reason := object.get(document, "error", null)
	reason != null
}

unreadable contains [script.path, script.error] if {
	some script in input.scripts
	is_object(script)
	object.get(script, "error", null) != null
}

deny contains f if {
	envelope_ok
	some [path, reason] in unreadable
	audited(path)
	f := finding("TA-001", "indeterminate", path, sprintf("%s could not be read (%v), so whether it compiles a consumed tool is unknown", [path, reason]))
}

deny contains f if {
	envelope_ok
	some workflow in input.workflows
	is_object(workflow)
	object.get(workflow, "error", null) == null
	parsed := workflow_parsed(workflow)
	path := workflow_path(workflow)
	audited(path)
	not is_object(object.get(parsed, "jobs", null))
	f := finding("TA-001", "indeterminate", path, sprintf("%s has no readable `jobs` mapping, so whether it compiles a consumed tool is unknown", [path]))
}

# -- EN-001: an envelope this policy was not written for -------------------------

deny contains f if {
	not envelope_ok
	f := finding("EN-001", "indeterminate", ".", "the policy input is not a schema-1 policy-input/whitaker-provisioning envelope")
}
