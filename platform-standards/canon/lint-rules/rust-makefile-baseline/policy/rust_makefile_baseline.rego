# rust-makefile-baseline: FP-003 canonical targets and QG-001 binding lint gate.
#
# Input is a policy-input/v1 envelope; Makefile facts inside it come from the
# pinned `makeutil parse` report. The policy never re-parses Make syntax: it
# reasons only over the fact arrays, and anything it cannot prove produces an
# `indeterminate` finding (fail closed) rather than a silent pass.
package canon.lint_rules.rust_makefile_baseline

import rego.v1

default gate_variable := "WHITAKER"

gate_variable := data.parameters.gate_variable

default required_targets := ["build", "test", "lint"]

required_targets := data.parameters.required_targets

default source_path := "Makefile"

source_path := input.makefile.source.path

finding(rule_id, verdict, line, msg) := {
	"rule_id": rule_id,
	"severity": "error",
	"verdict": verdict,
	"path": source_path,
	"line": line,
	"msg": msg,
}

envelope_ok if input.schema_version == 1

# `cargo.surfaces` is additive within envelope schema 1.  Retain a root
# surface for envelopes produced by v0.2.0, so replaying recorded evidence
# cannot turn an audited Rust checkout into an unmeasured clean result.
cargo_input := object.get(input, "cargo", {})

cargo_input_is_valid if is_object(cargo_input)

cargo_surfaces_present if {
	cargo_input_is_valid
	some key in object.keys(cargo_input)
	key == "surfaces"
}

invalid_cargo_surfaces if not cargo_input_is_valid

invalid_cargo_surfaces if {
	cargo_surfaces_present
	not is_array(cargo_input.surfaces)
}

# `declared_surfaces` is optional, but when present it must be a list: a
# malformed value falling back to the judged surfaces could credit a nested gate
# to the root.
invalid_cargo_surfaces if {
	cargo_input_is_valid
	"declared_surfaces" in object.keys(cargo_input)
	not is_array(cargo_input.declared_surfaces)
}

cargo_surfaces := cargo_input.surfaces if {
	cargo_surfaces_present
	is_array(cargo_input.surfaces)
}

cargo_surfaces := [{"path": "Cargo.toml"}] if {
	cargo_input_is_valid
	not cargo_surfaces_present
	input.applicability.root_cargo_toml == true
}

cargo_surfaces := [] if {
	cargo_input_is_valid
	not cargo_surfaces_present
	input.applicability.root_cargo_toml != true
}

cargo_surfaces := [] if invalid_cargo_surfaces

applicable if {
	envelope_ok
	not invalid_cargo_surfaces
	count(cargo_surfaces) > 0
}

rust_surfaces_declared if input.applicability.rust_surfaces_declared == true

has_makefile if {
	applicable
	input.makefile != null
}

# -- envelope and applicability guards -------------------------------------

deny contains f if {
	not envelope_ok
	f := finding(
		"EN-001", "indeterminate", 0,
		"policy input has an unknown schema version; expected 1",
	)
}

deny contains f if {
	envelope_ok
	invalid_cargo_surfaces
	f := finding(
		"EN-001", "indeterminate", 0,
		"policy input cargo must be an object, and cargo.surfaces and cargo.declared_surfaces arrays when present",
	)
}

deny contains f if {
	envelope_ok
	not invalid_cargo_surfaces
	not rust_surfaces_declared
	object.get(input.applicability, "rust_sources", true) != false
	count(cargo_surfaces) == 0
	f := finding(
		"AP-001", "indeterminate", 0,
		"no governed Cargo.toml surface is declared and root Cargo.toml is absent",
	)
}

# -- FP-003: canonical targets ---------------------------------------------

deny contains f if {
	applicable
	input.makefile == null
	f := finding("FP-003", "noncompliant", 0, "root Makefile is missing")
}

deny contains f if {
	has_makefile
	some target in required_targets
	count(rules_defining(target)) == 0
	f := finding(
		"FP-003", "noncompliant", 0,
		sprintf("required Make target %q is absent", [target]),
	)
}

deny contains f if {
	has_makefile
	some target in required_targets
	defining := rules_defining(target)
	count(defining) > 0
	every rule in defining {
		count(rule.conditions) > 0
	}
	f := finding(
		"FP-003", "noncompliant", defining[0].location.start_line,
		sprintf("required Make target %q is defined only under conditionals", [target]),
	)
}

rules_defining(target) := [rule |
	some rule in input.makefile.rules
	target in rule.targets
]

# -- QG-001: the lint gate must be binding ---------------------------------

lint_rules := rules_defining("lint")

# Every target in the static closure from `lint` is a potential gate location.
# Output options (`--no-print-directory`, `-s`, `--silent`) may precede the
# target: they change what Make prints, not what it runs.
#
# Prerequisites and a complete, literal same-file `$(MAKE) target` command are
# the only edges the fact model can prove. A reference inside `echo`, or a
# recursive command followed by `|| true`, does not execute a child Make with
# a status that reaches its parent. The policy deliberately accepts the narrow
# sequence of literal recursive commands joined by `&&`; other shell shapes
# are indeterminate below rather than guessed.
#
# A binding recipe can invoke more than one literal child Make target in an
# `&&` chain. Extract that set once, then intersect it with the parsed target
# declarations when constructing the closure.
static_make_recipe_pattern := sprintf(
	`^[[:space:]]*[-@+]*[[:space:]]*(%s)*\$\(MAKE\)[[:space:]]+(?:(?:--no-print-directory|--silent|-s)[[:space:]]+)*[A-Za-z0-9_.][A-Za-z0-9_.-]*([[:space:]]*&&[[:space:]]*(%s)*\$\(MAKE\)[[:space:]]+(?:(?:--no-print-directory|--silent|-s)[[:space:]]+)*[A-Za-z0-9_.][A-Za-z0-9_.-]*)*[[:space:]]*$`,
	[gate_assignment_prefix, gate_assignment_prefix],
)

# An assignment of a variable GNU Make reads from its environment can change
# what the child Make runs (`MAKEFLAGS=-n` skips every recipe), so a recursive
# call with one in front is not an edge the policy can prove. So can an
# assignment of the gate variable itself (`WHITAKER=/bin/false $(MAKE) lint`).
#
# A double-quoted prefix value may not carry a backslash: `X="a\" $(GATE)"`
# ends its quote at the escaped character for the policy and not for the shell.
make_behaviour_variable_pattern := sprintf(
	`(^|[^A-Za-z0-9_])(MAKEFLAGS|MFLAGS|GNUMAKEFLAGS|MAKEOVERRIDES|MAKEFILES|MAKELEVEL|MAKE_TERMOUT|MAKE_TERMERR|SHELL|%s)=`,
	[gate_variable],
)

static_make_recipe_is_binding(recipe) if {
	regex.match(static_make_recipe_pattern, recipe.text)
	not regex.match(make_behaviour_variable_pattern, recipe.text)
}

# The complete recipe grammar proves that every `&&` segment executes a
# literal recursive Make command. Extract each target from its own anchored
# segment, not from the recipe text as a whole: a quoted environment value can
# contain `$(MAKE) hidden` without invoking that target.
static_make_segment_target(segment) := target if {
	matches := regex.find_all_string_submatch_n(
		sprintf(
			`^[[:space:]]*[-@+]*[[:space:]]*(%s)*\$\(MAKE\)[[:space:]]+(?:(?:--no-print-directory|--silent|-s)[[:space:]]+)*([A-Za-z0-9_.][A-Za-z0-9_.-]*)[[:space:]]*$`,
			[gate_assignment_prefix],
		),
		segment,
		1,
	)
	count(matches) == 1
	target := matches[0][3]
}

static_make_targets(recipe) := {target |
	static_make_recipe_is_binding(recipe)
	some segment in split(recipe.text, "&&")
	target := static_make_segment_target(segment)
}

recipe_mentions_make(recipe) if contains(recipe.text, "$(MAKE)")

recipe_mentions_make(recipe) if contains(recipe.text, "${MAKE}")

target_edges[target] contains next if {
	some rule in input.makefile.rules
	some target in rule.targets
	some next in rule.prerequisites
}

target_edges[target] contains next if {
	some rule in input.makefile.rules
	some target in rule.targets
	some recipe in rule.recipes
	some next in static_make_targets(recipe)
	next in known_targets
}

known_targets := {target |
	some rule in input.makefile.rules
	some target in rule.targets
}

target_graph := {target: object.get(target_edges, target, []) |
	some target in known_targets
}

lint_reachable_targets contains "lint"

lint_reachable_targets contains target if {
	some target in graph.reachable(target_graph, {"lint"})
}

lint_path_rule(rule) if {
	some target in lint_reachable_targets
	target in rule.targets
}

# Makeutil reports conditional ancestry but not whether a branch will execute.
# A conditional rule within the closure might contain the only gate, so no
# clean result can be inferred from its text.
conditional_lint_path if {
	some rule in input.makefile.rules
	lint_path_rule(rule)
	count(rule.conditions) > 0
}

dynamic_make_delegation if {
	some rule in input.makefile.rules
	lint_path_rule(rule)
	some recipe in rule.recipes
	regex.match(
		`(\$\(MAKE\)|\$\{MAKE\})[[:space:]]+(\$\(|-C)`,
		recipe.text,
	)
}

unproven_static_make_delegation if {
	some rule in input.makefile.rules
	lint_path_rule(rule)
	some recipe in rule.recipes
	recipe_mentions_make(recipe)
	not static_make_recipe_is_binding(recipe)
	not dynamic_make_delegation
}

# Only a Make variable reference counts as mentioning the gate. Matching the
# bare name would count `WHITAKER_HOME`, `echo WHITAKER`, a comment, or a
# filename, and a repository that merely names the gate would read as
# compliant.
gate_reference := sprintf("$(%s)", [gate_variable])

gate_brace_reference := sprintf("${%s}", [gate_variable])

recipe_mentions_gate(recipe) if contains(recipe.text, gate_reference)

recipe_mentions_gate(recipe) if contains(recipe.text, gate_brace_reference)

# A mention is not an invocation. `echo "$(WHITAKER)"` prints the path,
# `: $(WHITAKER)` expands it and discards it, `TOOL=$(WHITAKER)` only assigns
# it, and `# $(WHITAKER)` is a comment — none runs the gate, yet all four
# contain the reference. The policy does not parse shell, so rather than
# guess it proves the one shape it can read directly: the expansion standing
# alone as the command word at the start of a command segment.
#
# The gate variable is interpolated into a pattern, so it must be a plain
# identifier; anything else leaves the pattern undefined and nothing is
# proven, which is the fail-closed direction.
gate_variable_is_simple if regex.match(`^[A-Za-z_][A-Za-z0-9_]*$`, gate_variable)

# `(^|[;&|(])` is start-of-text or a segment separator, so `cd sub && $(GATE)`
# still counts while `echo "$(GATE)"`, `: $(GATE)` and `# $(GATE)` do not —
# each puts a character before the reference that cannot end a command
# segment. `[-@+]*` allows Make's recipe prefixes, which change echoing and
# error handling but not what executes.
#
# The assignment group allows POSIX environment prefixes: in
# `RUSTFLAGS="-D warnings" $(GATE) --all` the gate is still the command word.
# `TOOL=$(GATE)` is not accepted by it — there the reference is the
# assignment's *value*, with no command word after it, so the trailing
# whitespace the group requires is absent.
#
# `env` with `-u NAME` options is the same kind of prefix: it unsets variables
# and then runs the command, so in `env -u CARGO_ENCODED_RUSTFLAGS $(GATE) --all`
# the gate is still the command word. Only `-u NAME` is read; any other `env`
# option may change what runs, so it is not seen through. An unquoted value may
# not carry a shell operator, a redirection, a substitution, a parameter
# expansion or a backslash: `X=1;true` runs `true`, and `X=$T` splits on spaces
# when `env` receives it. The prefix keeps one
# capture group (the assignment value), as the target extraction counts groups.
gate_assignment_prefix := `(?:env[[:space:]]+(?:-u[[:space:]]+[A-Za-z_][A-Za-z0-9_]*[[:space:]]+)*|[A-Za-z_][A-Za-z0-9_]*=("[^"\\]*"|'[^']*'|[^[:space:];&|<>()\x60$\\]*)[[:space:]]+)`

# Make expands references before the shell reads the quoting, so a variable
# whose value holds a quote, or ends in a backslash, can end a quoted prefix
# value early (`E = " true ; : "` in `X="$(E)"`). The same is true of a
# variable that refers to one. Other references, including environment
# variables the Makefile never assigns, are left as they are. So is a value
# that runs a shell: its quotes belong to that command, not to what it prints.
quote_breaking_variable(name) if {
	some definition in variable_value_definitions(name)
	regex.match(`["']|\\$`, definition.raw_value)
	not regex.match(`\$[({]shell[[:space:]]`, definition.raw_value)
}

variable_references[name] := {match[1] |
	some definition in variable_value_definitions(name)
	some match in regex.find_all_string_submatch_n(`\$[({]([A-Za-z_][A-Za-z0-9_]*)[)}]`, definition.raw_value, -1)
} if {
	some variable in input.makefile.variables
	name := variable.name
}

quote_breaking_names contains variable.name if {
	some variable in input.makefile.variables
	regex.match(`^[A-Za-z_][A-Za-z0-9_]*$`, variable.name)
	some reached in graph.reachable(variable_references, {variable.name})
	quote_breaking_variable(reached)
}

# Only a reference inside a quoted assignment value can end that quote early.
# The same variable standing on its own (`$(GATE_RUSTFLAGS) $(GATE)`) is a
# whole prefix, and is read by `env_prefix_variables`.
breaks_a_quote(text) if {
	count(quote_breaking_names) > 0
	regex.match(
		sprintf(`=("[^"]*|'[^']*)\$[({](%s)[)}]`, [concat("|", quote_breaking_names)]),
		text,
	)
}

# Running the gate is not enough: its exit status has to reach make, or a
# failing gate does not fail the build. Make checks the status of the whole
# recipe line, so what follows the gate decides whether it binds.
#
#   $(GATE) --all            status is the gate's                   binding
#   $(GATE) && cargo test    `&&` short-circuits on failure         binding
#   $(GATE); cargo test      status is `cargo test`'s               MASKED
#   $(GATE) | tee log        status is `tee`'s                      MASKED
#   $(GATE) &                backgrounded; the line succeeds        MASKED
#
# So the tail after the reference may contain arguments and further
# `&&`-chained commands, but no `;`, `|` or bare `&`, and it must run to the
# end of the line. A separator *before* the gate is fine — in
# `echo x; $(GATE)` the gate is still the last command, so its status binds.
#
# The tail must also start at a word boundary — whitespace, or nothing at
# all. Without that, `echo "a; $(GATE)"` would match: the `;` inside the
# string anchors the prefix and the closing quote passes as an argument.
gate_binding_tail := `(([[:space:]][^;|&]*)?(&&[^;|&]*)*)$`

# The prefix is start-of-text or a separator that genuinely precedes a
# command. A bare `|` in the class matched the *second* bar of `||`, so
# `true || $(GATE)` read as an invocation — but there the gate runs only when
# the left side fails, and when it succeeds the gate never runs and the line
# still succeeds. `[^|]\|` consumes the character before the bar instead, so
# a doubled bar cannot anchor a match. A single `|` still can:
# `cat f | $(GATE)` puts the gate last in the pipeline, so its status is the
# line's.
# `gate_command_prefix`, under "Shell readings" at the end of this file,
# extends the assignment prefix with Make variables that expand to one.
gate_command_pattern := sprintf(
	`(^|[;&(]|[^|]\|)[[:space:]]*[-@+]*[[:space:]]*(%s)*(\$\(%s\)|\$\{%s\})%s`,
	[gate_command_prefix, gate_variable, gate_variable, gate_binding_tail],
) if {
	gate_variable_is_simple
}

# A recipe line whose first word is `#` is a shell comment: the whole line is
# discarded, including any separator inside it. Without this, `# note; $(GATE)`
# matched — the `;` in the comment satisfied the segment-separator class — and
# a commented-out gate read as compliant.
recipe_is_comment(recipe) if regex.match(`^[[:space:]]*[-@+]*[[:space:]]*#`, recipe.text)

recipe_invokes_gate(recipe) if {
	gate_variable_is_simple
	not recipe_is_comment(recipe)
	not breaks_a_quote(recipe.text)
	regex.match(gate_command_pattern, recipe.text)
}

gate_invoked_somewhere if {
	some rule in input.makefile.rules
	some recipe in rule.recipes
	recipe_invokes_gate(recipe)
}

gate_mentioned_somewhere if {
	some rule in input.makefile.rules
	some recipe in rule.recipes
	recipe_mentions_gate(recipe)
}

gate_reachable if {
	some rule in input.makefile.rules
	lint_path_rule(rule)
	some recipe in rule.recipes
	recipe_invokes_gate(recipe)
}

# A root surface runs from the parsed root Makefile by construction. Every
# nested surface needs a command-shaped working-directory or manifest-path
# boundary, so a text value such as `echo cd rust` cannot credit a root gate to
# every crate. The policy does not parse shell, so forms outside these strict
# direct commands are deliberately indeterminate below.
surface_is_root(surface) if surface.path == "Cargo.toml"

# The root Makefile starts in the root directory, but an explicitly nested
# context changes the gate process directory or manifest. A root surface must
# therefore prove a gate invocation that does not claim another declared
# surface; otherwise one nested invocation would falsely credit both surfaces.
surface_qualified(recipe, surface) if {
	surface_is_root(surface)
	recipe_invokes_gate(recipe)
	not nested_surface_context_candidate(recipe)
}

surface_qualified(recipe, surface) if {
	not surface_is_root(surface)
	surface_directory := trim_suffix(surface.path, "/Cargo.toml")
	gate_variable_is_simple
	matches := regex.find_all_string_submatch_n(
		sprintf(
			`^[[:space:]]*[-@+]*[[:space:]]*cd[[:space:]]+([^[:space:];|&]+)[[:space:]]+&&[[:space:]]*(?:%s)*(\$\(%s\)|\$\{%s\})%s`,
			[gate_command_prefix, gate_variable, gate_variable, gate_binding_tail],
		),
		recipe.text,
		1,
	)
	count(matches) == 1
	matches[0][1] == surface_directory
}

direct_manifest_path(recipe, manifest_path) if {
	gate_variable_is_simple
	matches := regex.find_all_string_submatch_n(
		sprintf(
			`^[[:space:]]*[-@+]*[[:space:]]*(?:%s)*\$\(%s\)([[:space:]]+[^[:space:];|&]+)*[[:space:]]+--manifest-path[[:space:]]+([^[:space:];|&]+)[[:space:]]*$`,
			[gate_command_prefix, gate_variable],
		),
		recipe.text,
		1,
	)
	count(matches) == 1

	# The prefix grammar carries its own groups, so the path is read as the
	# last group rather than by a fixed index.
	captured_path := matches[0][count(matches[0]) - 1]
	manifest_path == captured_path
}

direct_manifest_path(recipe, manifest_path) if {
	gate_variable_is_simple
	matches := regex.find_all_string_submatch_n(
		sprintf(
			`^[[:space:]]*[-@+]*[[:space:]]*(?:%s)*\$\{%s\}([[:space:]]+[^[:space:];|&]+)*[[:space:]]+--manifest-path[[:space:]]+([^[:space:];|&]+)[[:space:]]*$`,
			[gate_command_prefix, gate_variable],
		),
		recipe.text,
		1,
	)
	count(matches) == 1

	# The prefix grammar carries its own groups, so the path is read as the
	# last group rather than by a fixed index.
	captured_path := matches[0][count(matches[0]) - 1]
	manifest_path == captured_path
}

surface_qualified(recipe, surface) if {
	not surface_is_root(surface)
	direct_manifest_path(recipe, surface.path)
}

surface_context_candidate(recipe, surface) if {
	not surface_is_root(surface)
	surface_directory := trim_suffix(surface.path, "/Cargo.toml")
	contains(recipe.text, sprintf("cd %s", [surface_directory]))
}

# Every declared surface, judged or not: a gate aimed at an unjudged nested
# manifest is still not a root gate.
declared_surfaces := cargo_input.declared_surfaces if is_array(object.get(cargo_input, "declared_surfaces", null))

declared_surfaces := cargo_surfaces if not is_array(object.get(cargo_input, "declared_surfaces", null))

nested_surface_context_candidate(recipe) if {
	some surface in declared_surfaces
	not surface_is_root(surface)
	surface_context_candidate(recipe, surface)
}

surface_context_candidate(recipe, surface) if {
	not surface_is_root(surface)
	contains(recipe.text, sprintf("--manifest-path %s", [surface.path]))
}

surface_context_ambiguous(surface) if {
	some rule in input.makefile.rules
	lint_path_rule(rule)
	some recipe in rule.recipes
	recipe_invokes_gate(recipe)
	surface_context_candidate(recipe, surface)
	not surface_qualified(recipe, surface)
}

surface_gate_reachable(surface) if {
	some rule in input.makefile.rules
	lint_path_rule(rule)
	some recipe in rule.recipes
	recipe_invokes_gate(recipe)
	surface_qualified(recipe, surface)
}

includes_present if count(input.makefile.includes) > 0

parse_recovered if input.makefile.parse.status != "complete"

lint_definitions_ambiguous if count(lint_rules) > 1

lint_definitions_ambiguous if {
	some rule in lint_rules
	rule.double_colon == true
}

# Detailed gate analysis only runs when the fact model is trustworthy;
# otherwise one of the indeterminate findings below stands in for it.
gate_provable if {
	has_makefile
	not includes_present
	not parse_recovered
	not lint_definitions_ambiguous
	not conditional_lint_path
	not dynamic_make_delegation
	not unproven_static_make_delegation
}

deny contains f if {
	has_makefile
	includes_present
	f := finding(
		"QG-001", "indeterminate",
		input.makefile.includes[0].location.start_line,
		"Makefile includes other files; the lint gate cannot be proven binding",
	)
}

deny contains f if {
	has_makefile
	not includes_present
	not parse_recovered
	not lint_definitions_ambiguous
	not conditional_lint_path
	dynamic_make_delegation
	f := finding(
		"QG-001", "indeterminate", 0,
		"the lint target reaches dynamic recursive Make; gate reachability cannot be proven",
	)
}

deny contains f if {
	has_makefile
	not includes_present
	not parse_recovered
	not lint_definitions_ambiguous
	not conditional_lint_path
	not dynamic_make_delegation
	unproven_static_make_delegation
	f := finding(
		"QG-001", "indeterminate", 0,
		"the lint target reaches an unproven recursive Make invocation; gate reachability cannot be proven",
	)
}

deny contains f if {
	has_makefile
	parse_recovered
	f := finding(
		"QG-001", "indeterminate", 0,
		"Makefile parse was recovered from syntax errors; facts may be incomplete",
	)
}

deny contains f if {
	has_makefile
	not includes_present
	not parse_recovered
	lint_definitions_ambiguous
	f := finding(
		"QG-001", "indeterminate", 0,
		"the lint target has multiple or double-colon definitions",
	)
}

deny contains f if {
	has_makefile
	not includes_present
	not parse_recovered
	not lint_definitions_ambiguous
	conditional_lint_path
	f := finding(
		"QG-001", "indeterminate", 0,
		"the lint target reaches a conditional Make rule; gate execution cannot be proven",
	)
}

# The gate variable's `?=` assignment (e.g. `WHITAKER ?= whitaker`) is the
# sanctioned estate pattern — local override permitted, CI installs the
# real binary — so it is deliberately NOT a finding (doctrine decision,
# 2026-07-19; see the Parabellum ExecPlan decision log).

deny contains f if {
	gate_provable
	some rule in input.makefile.rules
	lint_path_rule(rule)
	some recipe in rule.recipes
	recipe.ignore_errors == true
	f := finding(
		"QG-001", "noncompliant", recipe.location.start_line,
		"lint-path recipe ignores errors with the \"-\" prefix",
	)
}

deny contains f if {
	gate_provable
	some rule in input.makefile.rules
	lint_path_rule(rule)
	some recipe in rule.recipes
	some pattern in ["command -v", "|| true"]
	recipe_soft_skips(recipe.text, pattern)
	f := finding(
		"QG-001", "noncompliant", recipe.location.start_line,
		sprintf("lint-path recipe soft-skips the gate (%q)", [pattern]),
	)
}

deny contains f if {
	gate_provable
	some rule in input.makefile.rules
	lint_path_rule(rule)
	some recipe in rule.recipes
	shell_text := without_quoted_text(recipe.text)
	regex.match(which_command_pattern, shell_text)
	contains(shell_text, "||")
	f := finding(
		"QG-001", "noncompliant", recipe.location.start_line,
		"lint-path recipe soft-skips the gate (\"which\" existence guard)",
	)
}

deny contains f if {
	gate_provable
	not gate_mentioned_somewhere
	f := finding(
		"QG-001", "noncompliant", 0,
		sprintf("no recipe invokes the %q lint gate", [gate_variable]),
	)
}

# Mentioned, but not in a position this policy can prove executes it.
deny contains f if {
	gate_provable
	gate_mentioned_somewhere
	not gate_invoked_somewhere
	f := finding(
		"QG-001", "indeterminate", 0,
		sprintf(
			"a recipe mentions %q but not as a command; its execution cannot be proven",
			[gate_variable],
		),
	)
}

deny contains f if {
	gate_provable
	gate_invoked_somewhere
	not gate_reachable
	f := finding(
		"QG-001", "noncompliant", 0,
		"the lint target does not reach the gate through its static closure",
	)
}

deny contains f if {
	gate_provable
	gate_reachable
	some surface in cargo_surfaces
	not surface_context_ambiguous(surface)
	not surface_gate_reachable(surface)
	f := finding(
		"QG-001", "noncompliant", 0,
		sprintf("the lint target does not reach a gate qualified for %q", [surface.path]),
	)
}

deny contains f if {
	gate_provable
	gate_reachable
	some surface in cargo_surfaces
	surface_context_ambiguous(surface)
	f := finding(
		"QG-001", "indeterminate", 0,
		sprintf(
			"the lint target reaches an ambiguous gate context for %q",
			[surface.path],
		),
	)
}

# -- Shell readings ----------------------------------------------------------
#
# The policy reads recipe text rather than parsing shell. These helpers refine
# three readings so that common, correct recipe shapes are not misread: a Make
# variable holding environment assignments before the gate, a `command -v`
# probe that fails hard, and the word `which` inside quoted prose.

# A prefix before the gate may also be a Make variable whose every definition
# is itself a run of environment assignments, as in
# `GATE_RUSTFLAGS = RUSTFLAGS="-D warnings"` used as
# `$(GATE_RUSTFLAGS) $(WHITAKER) --all`. Make expands it before the shell
# runs, so the gate is still the command word. A variable with any other
# definition, such as `ECHO = echo`, is not seen through, and the gate stays
# unproven. An unquoted value may not carry a shell operator, a redirection,
# a subshell or a substitution: `X=1||true` and `X=1;true` expand to a
# command that runs `true`, not the gate.
# Words of a held value are separated by whitespace or by a backslash-newline
# continuation; a backslash followed by anything else escapes the next character
# (`A\ -u true` is one word), which can change the command word.
env_value_separator := `(?:[[:space:]]|\\\n)`

env_value_assignment := `[A-Za-z_][A-Za-z0-9_]*=(?:"[^"\\]*"|'[^']*'|[^[:space:];&|<>()\x60$\\]*)`

env_assignment_value_pattern := sprintf(`^%[1]s*(?:%[2]s%[1]s*)+$`, [env_value_separator, env_value_assignment])

# A variable may also hold an `env` prefix: `-u NAME` options and assignments,
# written over several lines with backslash continuations, as in
# `WHITAKER_CLEAN_ENV = env -u A \<newline> -u B RUSTFLAGS=x`.
env_unset_value_pattern := sprintf(
	`^%[1]s*env(?:%[1]s+(?:-u%[1]s+[A-Za-z_][A-Za-z0-9_]*|%[2]s))+%[1]s*$`,
	[env_value_separator, env_value_assignment],
)

# An `export` or `unexport` directive naming the variable assigns nothing, so
# only value-carrying facts count; a `define` block does carry a value.
variable_value_definitions(name) := [definition |
	some definition in input.makefile.variables
	definition.name == name
	not is_export_directive(definition)
]

is_export_directive(definition) if {
	definition.operator == ""
	definition.define_block == false
}

env_prefix_variables := {name |
	some variable in input.makefile.variables
	name := variable.name
	regex.match(`^[A-Za-z_][A-Za-z0-9_]*$`, name)
	definitions := variable_value_definitions(name)
	count(definitions) > 0
	every definition in definitions {
		definition.operator != ""
		env_prefix_value(definition.raw_value)
	}
}

env_prefix_value(value) if {
	not breaks_a_quote(value)
	regex.match(env_assignment_value_pattern, value)
}

env_prefix_value(value) if {
	not breaks_a_quote(value)
	regex.match(env_unset_value_pattern, value)
}

gate_command_prefix := concat("|", array.concat(
	[gate_assignment_prefix],
	[sprintf(`(\$\(%s\)|\$\{%s\})[[:space:]]+`, [name, name]) | some name in env_prefix_variables],
))

recipe_soft_skips(text, "|| true") if contains(text, "|| true")

# A `command -v` probe skips the gate only if a missing tool lets the line
# succeed. `command -v X || { ...; exit 1; }` and `command -v X || exit 1`
# fail hard instead, which is what a lint gate should do, so a recipe whose
# every probe is followed by such a failure is not a soft skip. `exit 0`, a
# probe guarding `&&`, or any other shape still is.
recipe_soft_skips(text, "command -v") if {
	probes := count(regex.find_n(`command -v`, text, -1))
	probes > 0
	probes != count(hard_failing_probes(text))
}

# A failure block counts only if its one `exit` is the non-zero one it ends
# with: in `{ exit 0; exit 1; }` the first exit ends the recipe successfully.
# Quoted text is removed first, so prose mentioning "exit" does not count.
hard_failing_probes(text) := [probe |
	some probe in regex.find_n(command_probe_hard_fail_pattern, text, -1)
	count(regex.find_n(`\bexit\b`, without_quoted_text(probe), -1)) == 1
]

# Replace every single- or double-quoted string with an empty pair of quotes,
# so separators and words inside quoted prose are not read as shell.
without_quoted_text(text) := regex.replace(text, `'[^']*'|"([^"\\]|\\.)*"`, "''")

command_probe_hard_fail_pattern := `command -v[^|;]*\|\|[[:space:]\\]*(\{([^{}]*;)?[[:space:]\\]*exit[[:space:]]+[1-9][0-9]*[[:space:];\\]*\}|exit[[:space:]]+[1-9][0-9]*)`

# `which` counts only as a command word: at the start of the recipe, after a
# separator, a subshell, a brace group or a command substitution, or after
# `if`, `then`, `else`, `do` or `!`. It is matched against the recipe with its
# quoted text removed, so the word inside quoted prose, as in
# `printf '... which writes ...'` or `printf 'note; which tool'`, is not a
# guard.
which_command_pattern := "(^|[;&|({`]|\\$\\(|(^|[[:space:];&|({])(if|then|else|do|!))[[:space:]]*[-@+]*[[:space:]]*((if|!)[[:space:]]+)?which[[:space:]]"

# MK-010: one shell can hide a failed command behind a later success.
shell_flags := variable_value_definitions(".SHELLFLAGS")

static_shell_flags if {
	count(shell_flags) == 1
	definition := shell_flags[0]
	definition.operator in {"=", ":=", "::="}
	count(definition.conditions) == 0
	not contains(definition.raw_value, "$")
}

# `errexit` and `pipefail`, then `-c` last; other short options may join them.
guarded_shell if {
	static_shell_flags
	words := regex.split(`\s+`, trim_space(shell_flags[0].raw_value))
	regex.match(`^-[a-zA-Z]*c$`, words[count(words) - 1])
	some position, value in words
	value == "pipefail"
	regex.match(`^-[a-zA-Z]*o$`, words[position - 1])
	some flag in words
	regex.match(`^-[a-zA-Z]*e[a-zA-Z]*$`, flag)
	every word in words {
		regex.match(`^(-[a-zA-Z]+|pipefail)$`, word)
	}
}

shell_unknown(rule) if count(rule.conditions) > 0

shell_unknown(_) if {
	count(shell_flags) > 0
	not static_shell_flags
}

deny contains f if {
	has_makefile
	some rule in rules_defining(".ONESHELL")
	not guarded_shell
	not shell_unknown(rule)
	f := finding(
		"MK-010", "noncompliant", rule.location.start_line,
		"move multi-line recipes into tested scripts and remove .ONESHELL; meanwhile use .SHELLFLAGS := -eo pipefail -c with a supporting shell",
	)
}

deny contains f if {
	has_makefile
	some rule in rules_defining(".ONESHELL")
	not guarded_shell
	shell_unknown(rule)
	f := finding(
		"MK-010", "indeterminate", rule.location.start_line,
		"cannot establish .ONESHELL and .SHELLFLAGS from unconditional literal assignments",
	)
}
