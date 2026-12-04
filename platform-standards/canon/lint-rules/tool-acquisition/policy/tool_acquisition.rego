# TA-001: a CI step does not compile a tool it merely consumes.
#
# A `cargo install <crate>` step builds the tool from source on every run. The
# estate paid two to four runner minutes a run for `cargo install merman-cli`
# alone, long after shared-actions `install-nixie` began installing prebuilt,
# verified release assets. TA-001 reports each `run:` step whose command word
# is `cargo install` and names a tool to consume, and the finding names the
# shared-actions route that replaces it.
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
#   with a rationale and a review trigger.
#
# The sensor anchors on the command word, not on the text: a step that only
# echoes the string `cargo install merman-cli`, or hides it in a quoted
# argument or a comment, is not a finding, while an indented, chained or
# `if`-guarded install is. `--locked`, `--version` and `--git` neither raise
# nor suppress a finding: an exactly versioned source build still costs a
# compile on every run.
#
# This package ships TA-001 only; TA-002 (digest verification) and TA-003
# (pin form) from RFC 0001 stay proposed. It reads the root workflows
# (`.github/workflows/*.yml`), through the same workflow evidence as the
# pull-request cancellation rule, and not composite actions or Makefiles. A
# workflow the reader could not decode is indeterminate, never a pass.
package canon.lint_rules.tool_acquisition

import rego.v1

ENVELOPE_KIND := "policy-input/pr-run-cancellation"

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
}

# -- exemptions ---------------------------------------------------------------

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

# -- reading a command ----------------------------------------------------------

# Shell comments are prose, not commands, whether they fill a line or trail a
# command. A trailing comment starts at a `#` that follows whitespace outside
# quotes, so `url#fragment` and `"a # b"` keep their text. A lone quote, such
# as an apostrophe in prose, is passed over rather than allowed to hide the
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

# `cargo install`, with an optional `+toolchain`, in command position: at the
# start of a line or after a separator, subshell, brace group, `!` or shell
# keyword, behind optional `NAME=value` prefixes, `sudo` or `env`. The last
# group holds the arguments, up to the next separator.
install_pattern := `(^|[;&|(!]|\{\s|\bthen\b|\bdo\b|\belse\b|\bif\b)\s*([A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(sudo\s+)?(env\s+)?cargo(\s+\+\S+)?\s+install(\s[^;&|)]*)?`

# Options of `cargo install` that take their value as the next word. They are
# removed, with the value, before the words that remain are read as crates.
valued_options := `(^|\s)(--version|--vers|--git|--rev|--branch|--tag|--root|--features|-F|--target|--profile|--bin|--example|--registry|--index|-j|--jobs|--config|--target-dir|--path)\s+\S+`

install_arguments(text) := [args |
	some line in command_lines(text)
	some match in regex.find_all_string_submatch_n(install_pattern, masked(line), -1)
	args := trim_space(match[count(match) - 1])
]

# `--path <dir>` or `--path=<dir>` builds a crate from the checkout.
installs_from_checkout(args) if regex.match(`(^|\s)--path(\s|=)`, args)

# A quoted word reaches here with its content masked, so a crate the step
# quotes or computes (`"$package"`) has no name the reader can state.
named(word) := "(a name given at run time)" if word == `""`

named(word) := word if word != `""`

# The crates a `cargo install` names, without their `@version`. A variable or
# an expression is named as it is written.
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

nixie_tools := {"merman-cli", "merman", "nixie"}

remedy(tool_list) := "replace it with `uses: leynos/shared-actions/.github/actions/install-nixie@<pin>`, which installs Merman and nixie from prebuilt, verified release assets with a version-scoped cache" if {
	some tool in tool_list
	tool in nixie_tools
}

remedy(tool_list) := "replace it with `uses: leynos/shared-actions/.github/actions/install-tool@<pin>` for a verified release archive, or with `cargo binstall --no-confirm --locked <tool>` for a published prebuilt binary" if {
	every tool in tool_list {
		not tool in nixie_tools
	}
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

install_steps contains [path, job_id, name, arguments] if {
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
	name := step_name(step, index)
	run := object.get(step, "run", null)
	is_string(run)
	some arguments in install_arguments(run)
}

# -- TA-001: a consumed tool built from source ---------------------------------

deny contains f if {
	envelope_ok
	some [path, job_id, name, args] in install_steps
	not is_exempt(path)
	not installs_from_checkout(args)
	tool_list := tools(args)
	msg := sprintf(
		"%s job %s step %s compiles %s from source with `cargo install`, costing a build on every run; %s",
		[path, job_id, name, concat(", ", tool_list), remedy(tool_list)],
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

deny contains f if {
	envelope_ok
	some workflow in input.workflows
	is_object(workflow)
	reason := object.get(workflow, "error", null)
	reason != null
	path := workflow_path(workflow)
	not is_exempt(path)
	f := finding("TA-001", "indeterminate", path, sprintf("%s could not be read (%v), so whether it compiles a consumed tool is unknown", [path, reason]))
}

deny contains f if {
	envelope_ok
	some workflow in input.workflows
	is_object(workflow)
	object.get(workflow, "error", null) == null
	parsed := workflow_parsed(workflow)
	path := workflow_path(workflow)
	not is_exempt(path)
	not is_object(object.get(parsed, "jobs", null))
	f := finding("TA-001", "indeterminate", path, sprintf("%s has no readable `jobs` mapping, so whether it compiles a consumed tool is unknown", [path]))
}

# -- EN-001: an envelope this policy was not written for -------------------------

deny contains f if {
	not envelope_ok
	f := finding("EN-001", "indeterminate", ".", "the policy input is not a schema-1 policy-input/pr-run-cancellation envelope")
}
