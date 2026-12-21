# yaml-lint-baseline: YL-001 to YL-005.
#
# Input is a policy-input/yaml-lint-baseline envelope. Makefile facts inside it
# come from the pinned `makeutil parse` report, the yamllint and actionlint
# configurations from a YAML decode, the estate base file from a digest, and
# each workflow from a YAML decode. The policy never re-parses any of those
# formats: it reasons only over the fact documents, and anything it cannot
# prove produces an `indeterminate` finding (fail closed) rather than a silent
# pass.
package canon.lint_rules.yaml_lint_baseline

import rego.v1

# -- parameters --------------------------------------------------------------

default lint_target := "lint"

lint_target := data.parameters.lint_target

# Both spellings must reach `git ls-files` as pathspecs, so a repository that
# keeps its YAML under `.yaml` is linted as fully as one that uses `.yml`.
default yaml_pathspecs := ["*.yml", "*.yaml"]

yaml_pathspecs := data.parameters.yaml_pathspecs

default base_sha256s := []

base_sha256s := data.parameters.base_sha256s

default base_filename := ".yamllint-estate.yml"

base_filename := data.parameters.base_filename

default local_filename := ".yamllint.yml"

local_filename := data.parameters.local_filename

default local_allowed_keys := ["extends", "ignore"]

local_allowed_keys := data.parameters.local_allowed_keys

default runner_labels := ["ubicloud-*"]

runner_labels := data.parameters.runner_labels

default installer_action := "leynos/shared-actions/.github/actions/install-yaml-lint"

installer_action := data.parameters.installer_action

default hand_rolled_patterns := []

hand_rolled_patterns := data.parameters.hand_rolled_patterns

default lint_actions := []

lint_actions := data.parameters.lint_actions

default makefile_path := "Makefile"

makefile_path := input.makefile.source.path

finding(rule_id, verdict, path, line, msg) := {
	"rule_id": rule_id,
	"severity": "error",
	"verdict": verdict,
	"path": path,
	"line": line,
	"msg": msg,
}

# -- envelope and applicability guards ---------------------------------------

envelope_ok if input.schema_version == 1

yaml_applicable if {
	envelope_ok
	input.applicability.yaml_files == true
}

workflows_applicable if {
	envelope_ok
	input.applicability.workflows == true
}

applicable if yaml_applicable

applicable if workflows_applicable

deny contains f if {
	not envelope_ok
	f := finding(
		"EN-001", "indeterminate", makefile_path, 0,
		"policy input has an unknown schema version; expected 1",
	)
}

has_makefile if {
	applicable
	input.makefile != null
}

# A rule's target names after the policy's variable expansion, one token per
# name: `$(SPECIAL): ...` with `SPECIAL := .IGNORE other` defines two targets.
# A token that still carries a `$` could not be resolved. Only the two guards
# that decide whether a recipe can be overridden or its failure hidden read
# these names (ambiguous definitions and `.IGNORE`); the graph and the
# conditional check keep the raw names, which is what Make's own fact model
# reports for them.
rule_names(rule) := {name |
	some raw in rule.targets
	some name in split(expand(raw), " ")
	name != ""
}

rules_defining(target) := [rule |
	some rule in input.makefile.rules
	target in rule_names(rule)
]

# -- Make variable expansion -------------------------------------------------

# A doubled dollar is the shell's own dollar, not a Make reference. Make writes
# it as `$$` in a recipe and the shell reads it back as `$`. Replacing it with
# a sentinel before any Make-reference check keeps `$$(mktemp)` from looking
# like a reference to `mktemp`. The sentinel deliberately stays in the expanded
# text: collapsing it back to `$` here would recreate that false reference in
# `unresolved_tokens` and the shape patterns below.
shell_dollar := "\u0000"

# The sentinel as a regex fragment, so patterns can require the shell spelling
# without embedding a raw NUL in the source.
shell_dollar_pattern := "\\x00"

protect_shell_dollars(text) := replace(text, "$$", shell_dollar)

# makeutil reports a continued recipe as one entry holding literal
# backslash-newline pairs, and strips the single leading tab of the continued
# line. GNU Make adds no separator of its own: the shell removes the pair, and
# only a blank already on one side keeps the neighbouring words apart. Fold a
# continuation only where that boundary is proven, by a blank or shell
# separator before the backslash (`; \`) or by blanks after the newline. A
# continuation inside a word is left as recorded, because the shell joins the
# words on either side: `'*.yml'\<newline>'*.yaml'` is the one pathspec
# `*.yml*.yaml`, not two, and no accepted pattern matches across the backslash.
recipe_continuation_bounded_pattern := `([[:blank:];&|(])\\\n[[:blank:]]*`

recipe_continuation_indented_pattern := `\\\n[[:blank:]]+`

normalise_recipe_text(text) := regex.replace(
	regex.replace(
		protect_shell_dollars(text),
		recipe_continuation_bounded_pattern,
		"$1",
	),
	recipe_continuation_indented_pattern,
	" ",
)

recipe_text(recipe) := normalise_recipe_text(recipe.text)

# Recipes name their tools through variables (`$(YAMLLINT) --strict`), so the
# flags a recipe passes are only visible after expansion. Makeutil records
# every assignment; a variable with exactly one unconditional, non-`define`
# assignment has one value the policy can substitute. Three substitution passes resolve a value that itself names a
# variable; deeper nesting is left unexpanded and is not proven.
variable_name_pattern := `^[A-Za-z_][A-Za-z0-9_]*$`

assignments_of(name) := [variable |
	some variable in input.makefile.variables
	variable.name == name
]

simple_assignment(variable) if {
	regex.match(variable_name_pattern, variable.name)
	count(variable.conditions) == 0
	variable.define_block == false
}

single_valued(name) if {
	assignments := assignments_of(name)
	count(assignments) == 1
	simple_assignment(assignments[0])
}

variable_value[name] := value if {
	some variable in input.makefile.variables
	name := variable.name
	single_valued(name)
	# A value can itself carry `$$`; protect it here so all three replacement
	# passes keep it as shell text rather than a Make reference.
	value := protect_shell_dollars(variable.raw_value)
}

paren_replacements := {sprintf("$(%s)", [name]): value |
	some name, value in variable_value
}

brace_replacements := {sprintf("${%s}", [name]): value |
	some name, value in variable_value
}

# Make exports the process environment as variables, so `$(HOME)` in a
# recipe is defined even though no Makefile assigns it. The shell receives
# the same value through `$HOME`, so the reference is rewritten to that
# spelling: it then reads as an ordinary path component rather than as an
# unresolved variable, and a tool under `$(HOME)/.cargo/bin/` is still the
# command word.
environment_variables := {"HOME", "PATH", "PWD", "SHELL", "TMPDIR", "USER"}

environment_replacements := {reference: sprintf("$%s", [name]) |
	some name in environment_variables
	not single_valued(name)
	some reference in [sprintf("$(%s)", [name]), sprintf("${%s}", [name])]
}

replacements := object.union(
	environment_replacements,
	object.union(paren_replacements, brace_replacements),
)

expand(text) := strings.replace_n(
	replacements,
	strings.replace_n(replacements, strings.replace_n(replacements, text)),
)

# A plain `$(NAME)` reference left after expansion names a variable the policy
# could not resolve: one assigned more than once, under a conditional, in a
# `define` block, or not at all in this Makefile. A function call such as
# `$(shell ...)` has a space after its name and is not a variable reference.
unresolved_references(text) := {name |
	some match in regex.find_all_string_submatch_n(
		`\$[({]([A-Za-z_][A-Za-z0-9_]*)[)}]`,
		expand(text), -1,
	)
	name := match[1]
	name != "MAKE"
}


# -- static closure from a root target ---------------------------------------
#
# Prerequisites and a complete, literal same-file `$(MAKE) target` chain are
# the only edges the fact model can prove, exactly as rust-makefile-baseline
# proves them for `lint`. A reference inside `echo`, or a recursive command
# whose status can be masked, is not an edge.

env_assignment_prefix := `[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|[^[:space:]]*)[[:space:]]+`

# Make options that only change how the sub-make reports, never which
# Makefile or targets it reads. Anything else (`-C`, `-f`, `-j`, `-k`, `-o`,
# `-W`, variable overrides) can redirect the closure, so it stays unproven.
make_report_flags := `(?:(?:--no-print-directory|--silent|--quiet|-s)[[:space:]]+)*`

# A target name never starts with `-`: `$(MAKE) --silent -n` passes an option,
# not a target, so an option-shaped token is not an edge.
make_target := `[A-Za-z0-9_.][A-Za-z0-9_.-]*`

# No assignment may precede `$(MAKE)`: an environment assignment reaches the
# sub-make as a Make variable (`YAMLLINT=echo $(MAKE) yamllint` turns the real
# recipe into a print) or as a flag (`MAKEFLAGS=-n`), and the policy does not
# model either, so such a recipe stays unproven. Recipe prefixes (`-`, `@`, `+`)
# are read before the command; a `-` also hides the sub-make's failure from
# Make, so the edge is then not binding.
static_make_recipe_pattern := sprintf(
	`^[[:space:]]*[-@+]*[[:space:]]*\$\(MAKE\)[[:space:]]+%s%s([[:space:]]*&&[[:space:]]*\$\(MAKE\)[[:space:]]+%s%s)*[[:space:]]*$`,
	[make_report_flags, make_target, make_report_flags, make_target],
)

static_make_recipe_is_binding(recipe) if {
	recipe.ignore_errors == false
	regex.match(static_make_recipe_pattern, recipe.text)
}

static_make_segment_target(segment) := target if {
	matches := regex.find_all_string_submatch_n(
		sprintf(
			`^[[:space:]]*[-@+]*[[:space:]]*\$\(MAKE\)[[:space:]]+%s(%s)[[:space:]]*$`,
			[make_report_flags, make_target],
		),
		segment,
		1,
	)
	count(matches) == 1
	target := matches[0][1]
}

static_make_targets(recipe) := {target |
	static_make_recipe_is_binding(recipe)
	some segment in split(recipe.text, "&&")
	target := static_make_segment_target(segment)
}

recipe_mentions_make(recipe) if contains(recipe.text, "$(MAKE)")

recipe_mentions_make(recipe) if contains(recipe.text, "${MAKE}")

known_targets := {target |
	some rule in input.makefile.rules
	some target in rule.targets
}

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

target_graph := {target: object.get(target_edges, target, []) |
	some target in known_targets
}

reachable_from(root) := {root} | graph.reachable(target_graph, {root})

path_rule(root, rule) if {
	some target in reachable_from(root)
	target in rule.targets
}

path_recipes(root) := {recipe |
	some rule in input.makefile.rules
	path_rule(root, rule)
	some recipe in rule.recipes
}

conditional_path(root) if {
	some rule in input.makefile.rules
	path_rule(root, rule)
	count(rule.conditions) > 0
}

# `.IGNORE` without prerequisites makes Make ignore every recipe failure, and
# with prerequisites it does so for those targets. `recipe.ignore_errors` only
# reflects a recipe's own `-` prefix, so the special target is read here: a
# reachable target the special target covers, or a global one, leaves the path
# unproven.
ignored_errors_path(root) if {
	some rule in ignore_rules
	count(rule.prerequisites) == 0
}

ignored_errors_path(root) if {
	some rule in ignore_rules
	some target in rule.prerequisites
	target in reachable_from(root)
}

# A prerequisite that still names a variable (`.IGNORE: $(IGNORED)`) cannot be
# compared with the reachable targets, so it fails closed.
ignored_errors_path(root) if {
	some rule in ignore_rules
	some target in rule.prerequisites
	contains(target, "$")
}

# The rules that are, or may expand to, the special `.IGNORE` target. A target
# name can be a variable (`$(SPECIAL): ...` with `SPECIAL := .IGNORE`): one the
# policy resolves to `.IGNORE` counts, and one it cannot resolve counts when the
# rule has no recipe, because a special target never has one.
ignore_rules := {rule |
	some rule in input.makefile.rules
	".IGNORE" in rule_names(rule)
}

# A rule that names a target through a variable the policy cannot resolve may
# be anything, `.IGNORE` or an override of a reachable recipe included, so the
# closure is unproven while one exists.
unresolved_target_rule if {
	some rule in input.makefile.rules
	some name in rule_names(rule)
	contains(name, "$")
}

dynamic_make_delegation(root) if {
	some recipe in path_recipes(root)
	regex.match(`(\$\(MAKE\)|\$\{MAKE\})[[:space:]]+(\$\(|-C)`, recipe.text)
}

unproven_make_delegation(root) if {
	some recipe in path_recipes(root)
	recipe_mentions_make(recipe)
	not static_make_recipe_is_binding(recipe)
}

# Make merges the prerequisites of every plain rule for a target, so a target
# split across rules is provable while at most one of them carries recipes.
# Two rules with recipes make Make keep the later one and warn. The test runs
# on every target the closure reaches, not only the root, because an
# overridden recipe on a prerequisite would otherwise be credited.
target_definitions_ambiguous(target) if {
	recipe_rules := [rule |
		some rule in rules_defining(target)
		count(rule.recipes) > 0
	]
	count(recipe_rules) > 1
}

target_definitions_ambiguous(target) if {
	some rule in rules_defining(target)
	rule.double_colon == true
}

root_definitions_ambiguous(root) if {
	some target in reachable_from(root)
	target_definitions_ambiguous(target)
}

includes_present if count(input.makefile.includes) > 0

parse_recovered if input.makefile.parse.status != "complete"

# The closure from `root` is trustworthy only when the fact model is complete
# and every edge in it is proven. Otherwise the check reports indeterminate
# below and no recipe-level finding is attempted.
closure_provable(root) if {
	has_makefile
	count(rules_defining(root)) > 0
	not includes_present
	not parse_recovered
	not root_definitions_ambiguous(root)
	not conditional_path(root)
	not ignored_errors_path(root)
	not unresolved_target_rule
	not dynamic_make_delegation(root)
	not unproven_make_delegation(root)
	not oneshell_present
}

# Under `.ONESHELL` a target's recipe lines run in one shell, so the target's
# status is the last line's. The policy judges each recipe entry alone, so a
# guarded enumeration on one line could pass while a later line succeeds and
# hides a failed Git or linter run. makeutil records the special target as a
# rule with no prerequisites and no recipe, which is all that is needed to
# recognise it and fail closed.
oneshell_present if {
	some rule in input.makefile.rules
	".ONESHELL" in rule_names(rule)
}


# -- tool invocations ----------------------------------------------------------
#
# A mention is not an invocation: `echo "$(YAMLLINT) --strict"` prints the
# command. The policy does not parse shell, so it proves the one shape it can
# read directly: the tool as the command word at the start of a command
# segment, after Make's recipe prefixes and any POSIX environment assignments.
#
# The command word may be the literal tool name, optionally under a directory,
# or a `$(shell command -v <tool> ...)` / `$(shell which <tool> ...)` probe:
# the estate pattern `YAMLLINT ?= $(shell command -v yamllint ...)`
# expands to that probe in command position. The probe's fallback may name
# one nested Make reference such as `$(HOME)`, so one level of parentheses
# is allowed inside it before the closing parenthesis.
# The command word must end where the shell word ends. A blank ends it, and so
# does the end of the text; any other character glued to the name, such as the
# `+` in `yamllint+helper`, makes a different executable. A shell separator
# (`;`, `|`, `&`) also ends it, but the caller captures the arguments from that
# separator, so the argument-capturing patterns require the blank themselves and
# the separator stays outside the capture: in `actionlint; echo done` the
# arguments are empty and `echo done` is a different command.
tool_word_boundary := `(?:[[:space:]]|$)`

bare_tool_word(tool) := sprintf(
	`(?:(?:[^[:space:];|&()]*/)?%s|\$\(shell[[:space:]]+(?:command -v|which)[[:space:]]+%s(?:[^()]|\([^()]*\))*\))`,
	[tool, tool],
)

tool_word(tool) := sprintf("%s%s", [xargs_wrapper, bare_tool_word(tool)])

# The guarded pattern writes its own separator after the tool, so its name must
# end at a blank here: `yamllint-helper --strict --` is a different executable
# and must not match.
guarded_tool_word(tool) := sprintf("%s[[:space:]]", [bare_tool_word(tool)])

# The tool word, the character that ends it, and the arguments the recipe
# writes for it. The ending character is captured rather than consumed by the
# name pattern, so the caller can require that it is a blank (or the end of the
# segment): `actionlint; echo done` has no arguments, and a name glued to a
# word character (`yamllint+helper`) is not this tool at all.
tool_invocation_pattern(tool) := sprintf(
	`%s([[:space:];|&]?)([^;|&]*)`,
	[tool_word(tool)],
)

# Whether the invocation really is the tool's. The character just after the
# name is captured, and it must be a blank or absent: a separator there means
# the name ended the command word of a different command, so
# `actionlint; echo done` has no actionlint arguments and `echo done` cannot
# supply its status. A null-buffered match has the segment terminator there.
tool_invocation_is_tool(match) if {
	count(match) >= 3
	boundary := match[count(match) - 2]
	boundary in {" ", "\t"}
}

# An empty boundary is the end of the segment only when nothing follows the
# name. Otherwise the name is glued to a word character, as `-helper` is in
# `yamllint-helper`, and that is a different executable.
tool_invocation_is_tool(match) if {
	count(match) >= 3
	match[count(match) - 2] == ""
	match[count(match) - 1] == ""
}

# The binding shape, with the `&&` tail left outside the captured arguments.
tool_binding_invocation_pattern(tool) := sprintf(
	`%s([[:space:];|&]?)([^;|&]*)(?:&&[^;|&]*)*$`,
	[tool_word(tool)],
)

# `git ls-files -z ... | xargs -0 -r yamllint --strict --` is the one shape
# that feeds a Git-selected file list to a tool that has no Git mode, so xargs
# is read through as a transparent wrapper: its own exit status (123 when any
# invocation fails) is the pipeline's, and so reaches Make. Only xargs's
# short options, with an optional numeric argument, are accepted.
xargs_wrapper := `(?:xargs(?:[[:space:]]+-[^[:space:]]+(?:[[:space:]]+[0-9]+)?)*[[:space:]]+)?`

segment_start := `(?:^|[;&(]|[^|]\|)[[:space:]]*[-@+]*[[:space:]]*`

# Arguments run to the next separator; `&&` is the only separator after which
# a failure still fails the recipe line, so a tail containing `;`, `|`, or a
# bare `&` leaves the tool's status masked.
tool_segment_pattern(tool) := sprintf(
	`%s(?:%s)*%s`,
	[segment_start, env_assignment_prefix, tool_invocation_pattern(tool)],
)

# The same shape, with the `&&` tail outside the arguments, so the arguments of
# the invocation whose status reaches Make can be read rather than inferred.
tool_binding_segment_pattern(tool) := sprintf(
	`%s(?:%s)*%s`,
	[segment_start, env_assignment_prefix, tool_binding_invocation_pattern(tool)],
)

recipe_is_comment(recipe) if regex.match(`^[[:space:]]*[-@+]*[[:space:]]*#`, recipe.text)

# Every argument list the tool receives in the recipe, as whitespace-separated
# tokens. A recipe can invoke the tool more than once; each is judged alone.
tool_arguments(recipe, tool) := {tokens |
	not recipe_is_comment(recipe)
	some match in regex.find_all_string_submatch_n(
		tool_segment_pattern(tool), expand(recipe_text(recipe)), -1,
	)
	tool_invocation_is_tool(match)
	arguments := match[count(match) - 1]
	tokens := [token |
		some token in split(trim_space(arguments), " ")
		token != ""
	]
}

tool_invoked(recipe, tool) if count(tool_arguments(recipe, tool)) > 0

# The arguments of the invocations whose exit status reaches Make. Flags and
# status must be read from the *same* invocation: a recipe such as
# `yamllint --strict . || true; yamllint --version`
# has one invocation carrying the required flags and a different one carrying
# the binding status, and judging the two independently reports it compliant
# while the check it was asked to run cannot fail the target.
binding_arguments(recipe, tool) := {tokens |
	not recipe_is_comment(recipe)
	recipe.ignore_errors == false
	some match in regex.find_all_string_submatch_n(
		tool_binding_segment_pattern(tool), expand(recipe_text(recipe)), -1,
	)
	tool_invocation_is_tool(match)
	arguments := match[count(match) - 1]
	tokens := [token |
		some token in split(trim_space(arguments), " ")
		token != ""
	]
}

invocation_binds(recipe, tool, tokens) if tokens in binding_arguments(recipe, tool)

# Collapse padding and empty fields so two spellings of the same argument list
# compare as the same token list.
argument_tokens(text) := [token |
	some token in split(trim_space(text), " ")
	token != ""
]

# A list's first position holding *value*, so a separator's meaning can be read
# from where it sits rather than merely that it occurs.
index_of(items, value) := index if {
	some index, item in items
	item == value
}

lists_contain(items, value) if {
	some item in items
	item == value
}

# A token such as `$(YAMLLINT_PATHS)` left in the argument list names a
# variable the policy could not resolve; the flags behind it are unproven.
# A `$$` reference reaches the shell as `$` and is protected as a sentinel, so
# `-shellcheck="$${SHELLCHECK}"` carries no unresolved name; it is a runtime
# expansion instead, and `shell_expansion_tokens` reports it separately.
unresolved_tokens(tokens) := {name |
	some token in tokens
	some match in regex.find_all_string_submatch_n(
		`\$[({]([A-Za-z_][A-Za-z0-9_]*)[)}]`, token, -1,
	)
	name := match[1]
}

# A token carrying the `$$` sentinel is a shell expansion the recipe evaluates
# while it runs, so the flags behind it are no more proven than an unresolved
# Make variable's. `$$` itself is shell syntax and is not reported.
shell_expansion_tokens(tokens) := {token |
	some token in tokens
	contains(token, shell_dollar)
}



# -- YL-001 / YL-002: the lint gate runs yamllint and actionlint ---------------

# Both checks name the root target whose closure they inspect, and the tool
# each must find on it.
makefile_check_root := {"YL-001": lint_target, "YL-002": lint_target}

check_tool := {"YL-001": "yamllint", "YL-002": "actionlint"}

# A tool that is told not to do its job still exits zero, so the flags are part
# of the invocation's meaning. The tokens are an ordered list, because several
# of the flags take the next word as their value.
#
# yamllint: `-d`/`--config-data` (in every spelling) replaces the estate
# configuration inline, `-c`/`--config-file` replaces it with a file other than
# the repository's own `.yamllint.yml`, and `--no-warnings` hides what
# `--strict` exists to fail on.
yamllint_flag_overrides(tokens) := {token |
	some token in tokens
	token in {"-d", "--config-data", "--no-warnings"}
}

yamllint_config_data_overrides(tokens) := {token |
	some token in tokens
	regex.match(`^(-d.+|--config-data=.*)$`, token)
}

yamllint_short_config_overrides(tokens) := {token |
	some token in tokens
	regex.match(`^-c.+$`, token)
	token != concat("", ["-c", local_filename])
}

yamllint_long_config_overrides(tokens) := {token |
	some token in tokens
	startswith(token, "--config-file=")
	token != concat("", ["--config-file=", local_filename])
}

yamllint_separate_config_overrides(tokens) := {pair |
	some index, token in tokens
	token in {"-c", "--config-file"}
	value := next_token(tokens, index)
	value != local_filename
	pair := trim_space(concat(" ", [token, value]))
}

next_token(tokens, index) := tokens[index + 1] if count(tokens) > index + 1

next_token(tokens, index) := "" if count(tokens) <= index + 1

# actionlint: an empty `-shellcheck` value, attached or separate, switches off
# the script analysis that makes actionlint read `run:` scripts.
actionlint_attached_overrides(tokens) := {token |
	some token in tokens
	regex.match(`^--?shellcheck=(""|'')?$`, token)
}

actionlint_separate_overrides(tokens) := {pair |
	some index, token in tokens
	token in {"-shellcheck", "--shellcheck"}
	value := next_token(tokens, index)
	value in {`""`, "''"}
	pair := concat(" ", [token, value])
}

yamllint_overrides(tokens) := union({
	yamllint_flag_overrides(tokens),
	yamllint_config_data_overrides(tokens),
	yamllint_short_config_overrides(tokens),
	yamllint_long_config_overrides(tokens),
	yamllint_separate_config_overrides(tokens),
})

actionlint_overrides(tokens) := union({
	actionlint_attached_overrides(tokens),
	actionlint_separate_overrides(tokens),
})

# Informational flags make a tool print and exit zero without linting anything.
# `--list-files` lists the names it would lint and exits, so it proves no more
# than `--version` does.
informational_flags := {
	"yamllint": {"-h", "--help", "--version", "-v", "--list-files"},
	"actionlint": {"-h", "-help", "--help", "-version", "--version"},
}

informational(tool, tokens) if {
	some token in tokens
	token in informational_flags[tool]
}

# The yamllint option spellings the policy understands. `argparse` accepts any
# unambiguous prefix of a long option, so `--he` reaches `--help` and
# `--vers` reaches `--version`; an unrecognized spelling is refused rather than
# guessed at, which is what stops an abbreviation slipping past the
# informational check above.
yamllint_known_options := {
	"-h", "--help", "-v", "--version", "--list-files",
	"-s", "--strict", "--no-warnings", "-",
	"-c", "--config-file", "-d", "--config-data", "-f", "--format",
}

# A long option may carry its value after `=`, and a short one may attach it,
# as `--config-file=relaxed.yml` and `-drelaxed` do. Those spellings are judged
# by the override checks, so this one skips them rather than re-reading them.
long_option_head(token) := head if {
	startswith(token, "--")
	head := split(token, "=")[0]
}

long_option_head(token) := token if not startswith(token, "--")

attached_short_option(token) if {
	not startswith(token, "--")
	count(token) > 2
	substring(token, 0, 2) in {"-d", "-c", "-f"}
}

unknown_yamllint_options(tokens) := {token |
	some token in tool_option_tokens(tokens)
	startswith(token, "-")
	token != "--"
	not attached_short_option(token)
	not long_option_head(token) in yamllint_known_options
}

# `git ls-files` options that leave the listing as the tracked files, with
# plain NUL-terminated names. Selection modes such as `--others`, `--deleted`,
# `-m` or `-i`, and annotation modes such as `-s`, `-t` or `--stage`, either
# enumerate another set or prefix each name, so they cannot prove that the
# tracked YAML was listed. `--` is not an option: it ends option parsing, so it
# is handled by the split below rather than by this set.
ls_files_safe_options := {"-z", "-c", "--cached", "--full-name"}

# Arguments as shell words with exactly one matching outer quote pair removed,
# so `'*.yml'`, `"*.yml"` and `*.yml` name the same pathspec. `trim` would
# remove every quote character, letting `"'*.yml'"` compare equal to `*.yml`
# even though the shell passes the inner apostrophes to Git. The pathspecs are
# matched as whole words: a file named `*.yml.bak` is not a YAML pathspec.
ls_files_arguments(text) := [argument |
	some token in split(trim_space(text), " ")
	argument := shell_unquote(token)
	argument != ""
]

# Matching quotes keep the shell from expanding a glob before Git sees it.
is_shell_quoted(token) if {
	count(token) >= 2
	quote := substring(token, 0, 1)
	quote in {"'", `"`}
	substring(token, count(token) - 1, 1) == quote
}

shell_unquote(token) := substring(token, 1, count(token) - 2) if is_shell_quoted(token)

shell_unquote(token) := token if not is_shell_quoted(token)

# An unquoted glob is expanded by the shell first, so the pathspec Git receives
# is whatever the working directory happened to contain, not the glob.
unquoted_glob(token) if {
	not is_shell_quoted(token)
	some glob in {"*", "?", "["}
	contains(token, glob)
}

# A dash-prefixed word before `--` is an option; at and after `--` every word
# is a pathspec, so a dash-prefixed glob there is still a glob the shell would
# expand. The position decides, not the leading character alone.
ls_files_has_unquoted_glob(text) if {
	tokens := split(trim_space(text), " ")
	some index, token in tokens
	not ls_files_option_at(tokens, index, token)
	unquoted_glob(token)
}

# Before `--`, a dash-prefixed word is an option and anything else is a
# pathspec. At and after `--`, every word is a pathspec, so a `-z` written
# there is a file name and must not count as the option. This keeps the check
# in the order Git itself reads the words.
word_follows_separator(arguments, index) if {
	some position, word in arguments
	word == "--"
	position < index
}

ls_files_option_at(arguments, index, word) if {
	startswith(word, "-")
	not word_follows_separator(arguments, index)
}

ls_files_options(arguments) := [word |
	some index, word in arguments
	word != "--"
	ls_files_option_at(arguments, index, word)
]

# Only the first `--` is the option separator; Git treats a later one as a
# pathspec, so it is kept and counted.
ls_files_pathspecs(arguments) := [word |
	some index, word in arguments
	not ls_files_option_at(arguments, index, word)
]

# True when the arguments select exactly the configured YAML pathspecs, with
# no additional pathspec that could narrow the walk, and no option that
# changes the selection.
ls_files_covers_tracked_yaml(text) if {
	not ls_files_has_unquoted_glob(text)
	arguments := ls_files_arguments(text)
	options := ls_files_options(arguments)
	every option in options {
		option in ls_files_safe_options
	}
	"-z" in options
	pathspecs := ls_files_pathspecs(arguments)
	count(pathspecs) == count(yaml_pathspecs)
	every pathspec in yaml_pathspecs {
		pathspec in pathspecs
	}
}

# xargs options that leave the linter reading the enumerated names: none of
# them selects another input source (`-a`/`--arg-file`), changes the delimiter
# (`-d`/`--delimiter`), substitutes names into fixed arguments (`-I`/`-i`/
# `--replace`), or prints and exits (`--help`, `--show-limits`, `--version`).
# Only these exact spellings are accepted. GNU getopt_long accepts unambiguous
# long-option prefixes, groups short options into one token (`-raother.list`),
# and drops quotes the shell added (`--"help"`), so prefix or first-letter
# checks can each be bypassed by a spelling that still reaches the refused
# option. An unrecognized token is refused rather than decoded.
xargs_safe_options := {
	"-0", "-r", "-n", "-L", "-P", "-s", "-t", "-x",
	"--null", "--no-run-if-empty", "--max-args", "--max-lines",
	"--max-procs", "--max-chars", "--verbose", "--exit",
}

# Options whose value is a separate word. `xargs -P -0` reads `-0` as the
# parallelism count rather than as the NUL delimiter, so the operand must be
# consumed where it stands, not merely matched somewhere in the list.
xargs_operand_options := {
	"-n", "-L", "-P", "-s",
	"--max-args", "--max-lines", "--max-procs", "--max-chars",
}

xargs_option_takes_operand(token) if token in xargs_operand_options

xargs_operand_is_number(token) if regex.match(`^[0-9]+$`, token)

# A bare number is the operand of the option immediately before it, and an
# option that takes an operand must be followed by one. Checking only one
# direction would let `-P -0` through: `-0` would be read as the operand of
# `-P`, leaving the listing split on blanks.
xargs_token_is_safe(tokens, index, token) if token in xargs_safe_options

xargs_token_is_safe(tokens, index, token) if {
	xargs_operand_is_number(token)
	xargs_option_takes_operand(tokens[index - 1])
}

xargs_token_has_operand(tokens, index, token) if {
	not xargs_option_takes_operand(token)
}

xargs_token_has_operand(tokens, index, token) if {
	xargs_option_takes_operand(token)
	xargs_operand_is_number(tokens[index + 1])
}

xargs_options_are_safe(text) if {
	tokens := argument_tokens(text)
	every index, token in tokens {
		xargs_token_is_safe(tokens, index, token)
		xargs_token_has_operand(tokens, index, token)
	}
}

# The producer emits NUL-terminated names, so xargs must be told to split on
# NUL. With the token checks above, `-0` and `--null` can only appear as
# options, never as an operand.
xargs_has_null_delimiter(text) if {
	xargs_options_are_safe(text)
	some token in argument_tokens(text)
	token in {"-0", "--null"}
}

# `git ls-files` must feed yamllint through `xargs`, with every pathspec in the
# producer's arguments, so the lint covers the tracked YAML and nothing from
# vendored or ignored trees. Co-occurrence in one recipe is not enough: the
# list could be discarded and one file linted by name.
# The final capture holds the arguments of the yamllint invocation that the
# listing is piped to, so those flags are judged against that invocation alone.
# The producer must start a command. `segment_start` already excludes the
# second `|` of `||`, so `true || git ls-files ... | xargs ... yamllint` is not
# read as enumeration: the shell skips that pipeline entirely. Its own groups
# are non-capturing so the match indexes below keep their meaning.
# A command may also begin a subshell, and it may carry leading environment
# assignments (`LC_ALL=C git ls-files ...`); both are ordinary command
# positions, like the recipe prefixes. The alternatives are non-capturing so
# the match indexes below keep their meaning.
# A producer is a command position when it begins the recipe, follows `;` or
# `&`, or opens a subshell. It is deliberately not accepted directly after a
# pipe: `||` skips what follows when the first command succeeds, and a single
# `|` cannot be told from `||` without lookbehind, so only the proven
# positions are listed. The alternatives are non-capturing so the match
# indexes keep their meaning.
# Only `LC_ALL` and `LANG` are accepted ahead of the producer. Any other
# assignment, and `GIT_INDEX_FILE` in particular, could change which index or
# configuration Git reads, so it is refused rather than guessed at.
pipeline_env_assignment := sprintf(
	`(?:LC_ALL|LANG)=%s[[:space:]]+`,
	[`(?:"[^"]*"|'[^']*'|[^[:space:]]*)`],
)

pipeline_start := sprintf(
	`(?:^|[;&])[[:space:]]*(?:\([[:space:]]*)?[-@+]*[[:space:]]*(?:%s)*`,
	[pipeline_env_assignment],
)

git_fed_pipeline_prefix := sprintf(
	`%sgit[[:space:]]+ls-files([^;|&]*)\|[[:space:]]*xargs(([[:space:]]+-[^[:space:]]+([[:space:]]+[0-9]+)?)*)[[:space:]]+([^[:space:];|&()]*/)?yamllint[[:space:]]`,
	[pipeline_start],
)

# A subshell's closing `)` follows the arguments, so it is trimmed from them
# afterwards rather than excluded from the capture: `$(VAR)` also contains
# `)`, and excluding the character would drop an unresolved reference the
# indeterminate finding must still name.
fed_argument_tail := `([^;|&]*)`

# The arguments with a trailing subshell close, and the blank before it,
# removed. A `)` inside an argument is kept.
fed_arguments(match) := joined if {
	tokens := [token |
		some token in split(trim_space(match[count(match) - 1]), " ")
		token != ""
		# A subshell's closing `)` is a word of its own; the `)` inside
		# `$(FLAGS)` is not, and dropping it would hide an unresolved
		# reference the indeterminate finding must name.
		token != ")"
	]
	joined := concat(" ", tokens)
}

git_fed_yamllint_pattern := sprintf("%s%s", [git_fed_pipeline_prefix, fed_argument_tail])

# The same shape, anchored so that only `&&` tails may follow the fed
# invocation: that invocation's status is then the one reaching Make. Matching
# its argument tokens against another invocation's tokens is not enough,
# because a later yamllint can repeat the same arguments and supply the status.
git_fed_binding_pattern := sprintf(
	"%s%s(?:&&[^;|&]*)*$",
	[git_fed_pipeline_prefix, fed_argument_tail],
)

# The checks shared by the existence and binding matches. `-0`/`--null` is
# required because the producer emits NUL-terminated names; without it xargs
# splits on blanks and misreads any name with a space, quote or backslash.
# The text before a match, so a quote opened earlier in the recipe can be
# counted. A pipeline inside a quoted word is data the shell passes to another
# command, not a command the shell runs.
text_before(text, start) := substring(text, 0, start) if start > 0

text_before(text, start) := "" if start <= 0

quote_count(text, quote) := count([character |
	some character in split(text, "")
	character == quote
])

# An odd number of the same quote before the match means it is inside a quoted
# word. Apostrophes and double quotes are counted separately, because either
# kind can span the text.
inside_quotes(text, start) if {
	prefix := text_before(text, start)
	count([1 | some quote in {"'", `"`}; quote_count(prefix, quote) % 2 == 1]) > 0
}

# RE2 exposes no match offsets through OPA, so the position of a match is
# found by its own first occurrence in the text.
index_of_match(text, matched) := index if {
	parts := split(text, matched)
	count(parts) > 1
	index := count(parts[0])
}

pipeline_match_arguments(match) := tokens if {
	ls_files_covers_tracked_yaml(match[1])
	xargs_has_null_delimiter(match[2])
	arguments := fed_arguments(match)
	arguments_are_plain_with_separator(arguments)
	tokens := argument_tokens(arguments)
}

pipeline_enumeration_arguments(recipe) := {tokens |
	text := expand(recipe_text(recipe))
	some match in regex.find_all_string_submatch_n(
		git_fed_yamllint_pattern, text, -1,
	)
	start := index_of_match(text, match[0])
	not inside_quotes(text, start)
	tokens := pipeline_match_arguments(match)
}

recipe_selects_tracked_yaml(recipe) if count(pipeline_enumeration_arguments(recipe)) > 0

# A flag counts only when it belongs to the fed invocation and that
# invocation's status reaches Make.
pipeline_evidence(recipe) := {tokens |
	not recipe_is_comment(recipe)
	recipe.ignore_errors == false
	text := expand(recipe_text(recipe))
	some match in regex.find_all_string_submatch_n(
		git_fed_binding_pattern, text, -1,
	)
	start := index_of_match(text, match[0])
	not inside_quotes(text, start)
	tokens := pipeline_match_arguments(match)
}

# -- guarded enumeration ------------------------------------------------------
#
# A recipe can buffer the Git listing in a temporary file instead of piping it,
# so the linter starts only after Git has enumerated the whole tree:
#
#   @tmp=$$(mktemp) || exit 1; \
#   trap 'rm -f "$$tmp"' EXIT; \
#   git ls-files -z '*.yml' '*.yaml' >"$$tmp" && \
#   xargs -0 -r $(YAMLLINT) --strict -- <"$$tmp"
#
# The whole normalized recipe is matched in a fixed clause order, and the
# captured variable names are compared here because RE2 has no
# backreferences. A recipe outside this exact shape is left to the pipeline
# checks above, which report it as a missing enumeration or a soft skip rather
# than accepting it. The recognizer proves the wiring only; strictness,
# overrides and unresolved variables are judged on its own tokens below.
guarded_name := `([A-Za-z_][A-Za-z0-9_]*)`

# Producer and tool arguments stop at any shell separator or redirection. A
# backtick would start a second command substitution (`\x60` keeps it out of a
# raw string), and a `#` at the start of a word begins a comment.
guarded_argument_text := `([^;|&<>\x60#]*)`

# `"$VAR"` and `"${VAR}"` are the two double-quoted spellings a redirection may
# use; the captured name is compared with the assignment's by the caller.
guarded_redirection := sprintf(
	`"%s(?:%s|\{%s\})"`,
	[shell_dollar_pattern, guarded_name, guarded_name],
)

# The substitution must be one `mktemp` invocation. Arguments such as
# `-t yaml.XXXXXX` are fine, but a command separator or a redirection inside
# the parentheses would leave the variable holding something other than the
# temporary file's name, and the listing would be written elsewhere.
#
# The status must also actually fail. A shell keeps the low eight bits of an
# exit status, so `exit 256` is `exit 0`; only 1 to 255 are non-zero. A leading
# zero would make the literal octal, so the accepted spellings are exactly
# 1-9, 10-99, 100-199, 200-249 and 250-255, followed by a non-digit or the end
# so `256` cannot pass as `25`.
#
# A separator must follow the status. Without one, a status and a command on
# the same line are a single `exit N CMD`, which in a non-interactive shell
# reports an error, runs nothing and continues, so `xargs` would read the
# temporary file whether or not it was ever written. Only `;` (or the end of
# the recipe line, which is a newline) is accepted here; a later command joined
# by `&&` would also require the `exit` to have failed.
#
# The command name must end where the word ends, as for the linter: without
# that, `mktemp-helper` would match, and a helper that prints anything at all
# would send the listing somewhere other than a temporary file. The arguments
# are the file-creating forms only, because `mktemp -d` makes a directory and
# the listing's redirection into it then fails.
mktemp_file_arguments := `(?:-t[[:space:]]+[^[:space:];|&<>\x60]+|--tmpdir(?:=[^[:space:];|&<>\x60]+)?)?`

guarded_assignment := sprintf(
	`%s=%s\(mktemp(?:\)|(?:[[:space:]]+%s[[:space:]]*)\))[[:space:]]*\|\|[[:space:]]*exit[[:space:]]+(?:[1-9][0-9]?|1[0-9]{2}|2[0-4][0-9]|25[0-5])[[:space:]]*;[[:space:]]*`,
	[guarded_name, shell_dollar_pattern, mktemp_file_arguments],
)

# Only the ticket's cleanup trap is accepted. Another trap body could mask the
# exit status the `&&` exists to propagate.
guarded_cleanup := sprintf(
	`(?:trap[[:space:]]+'rm[[:space:]]+-f[[:space:]]+"%s%s"'[[:space:]]+EXIT[[:space:]]*;[[:space:]]*)?`,
	[shell_dollar_pattern, guarded_name],
)

guarded_xargs_options := `((?:[[:space:]]+-[^[:space:]]+(?:[[:space:]]+[0-9]+)?)*)`

# The shell expands the arguments before the command runs, so a substitution,
# arithmetic expansion or escape in them can change which file is read or which
# flags are passed. A whole token naming one Make variable stays visible, so the
# indeterminate finding can report the unresolved flag; every other expansion is
# refused.
unresolved_argument_reference(token) if {
	regex.match(`^\$[({][A-Za-z_][A-Za-z0-9_]*[)}]$`, token)
}

expansion_character(token) if {
	some character in {shell_dollar, "$", "`", "(", ")", "\\"}
	contains(token, character)
}

guarded_unsafe_argument(token) if {
	not unresolved_argument_reference(token)
	expansion_character(token)
}

guarded_arguments_are_literal(text) if {
	every token in argument_tokens(text) {
		not guarded_unsafe_argument(token)
	}
}

# A tool argument must be a plain word. The shell removes quotes, so
# `--strict --"help"` reaches yamllint as `--help`; a `#` at the start of a
# word begins a comment that can swallow the redirection feeding xargs; an
# unquoted glob is expanded first, so with a file named `--help` in the working
# directory `--*` becomes `--help`; and `<` is a redirection the shell applies
# to xargs, so `</dev/null` leaves it with no names to lint and `-r` exits
# zero. All of these pass an exact-spelling check that reads the recorded text,
# so every one of their characters is refused.
tool_argument_is_plain(token) if {
	every character in {"#", "'", `"`, "*", "?", "[", "<", ">"} {
		not contains(token, character)
	}
}

tool_arguments_are_plain(text) if {
	every token in argument_tokens(text) {
		not guarded_unsafe_argument(token)
		tool_argument_is_plain(token)
	}
}

# A tracked file can be named `-v/notes.yml`, and xargs appends the names after
# the recipe's own arguments. Without a `--` the linter reads such a name as
# its own option, so the strict run prints a version and exits zero without
# linting. One separator anywhere in the arguments is enough: everything the
# recipe writes comes before the appended names, so those names follow it.
arguments_are_plain_with_separator(text) if {
	tool_arguments_are_plain(text)
	"--" in argument_tokens(text)
}

guarded_recipe_pattern(tool) := sprintf(
	"^[[:space:]]*[@+]?[[:space:]]*%s%s%s%s>%s[[:space:]]*&&[[:space:]]*xargs%s[[:space:]]+%s%s%s<%s[[:space:]]*$",
	[
		guarded_assignment,
		guarded_cleanup,
		`git[[:space:]]+ls-files[[:space:]]+`,
		guarded_argument_text,
		guarded_redirection,
		guarded_xargs_options,
		bare_tool_word(tool),
		`[[:space:]]`,
		guarded_argument_text,
		guarded_redirection,
	],
)

# The arguments of a guarded yamllint invocation, but only when the same
# temporary file receives the complete NUL-delimited listing and feeds xargs,
# and both Git and the linter can fail the recipe.
guarded_enumeration_arguments(recipe, tool) := {tokens |
	not recipe_is_comment(recipe)
	recipe.ignore_errors == false
	some match in regex.find_all_string_submatch_n(
		guarded_recipe_pattern(tool), expand(recipe_text(recipe)), -1,
	)
	names := [name |
		some index in {1, 2, 4, 5, 8, 9}
		name := match[index]
		name != ""
	]
	count(names) > 0
	count({name | some name in names; name != names[0]}) == 0
	ls_files_covers_tracked_yaml(match[3])
	guarded_arguments_are_literal(match[3])
	options := trim_space(match[6])
	xargs_has_null_delimiter(options)
	arguments_are_plain_with_separator(match[7])
	tokens := argument_tokens(match[7])
}

# The yamllint invocations carrying tracked-YAML evidence: a binding pipeline
# invocation, or the guarded recognizer's own invocation. The tokens stay tied
# to the invocation that supplied the evidence, so flags from one command
# cannot be judged against another's enumeration.
yamllint_evidence(recipe) := union({
	pipeline_evidence(recipe),
	guarded_enumeration_arguments(recipe, "yamllint"),
})

# The tokens after `--` are file names, not options, so `yamllint -- --strict`
# names a file called `--strict` and does not enable strict mode.
tool_option_tokens(tokens) := [token |
	some position, token in tokens
	not word_follows_separator(tokens, position)
	token != "--"
]

strict_flag(tokens) if "--strict" in tool_option_tokens(tokens)

strict_flag(tokens) if "-s" in tool_option_tokens(tokens)

recipe_satisfies("YL-001", recipe) if {
	some tokens in yamllint_evidence(recipe)
	strict_flag(tokens)
	count(yamllint_overrides(tokens)) == 0
	not informational("yamllint", tokens)
	count(unknown_yamllint_options(tokens)) == 0
	count(unresolved_tokens(tokens)) == 0
}

recipe_satisfies("YL-002", recipe) if {
	some tokens in binding_arguments(recipe, "actionlint")
	count(actionlint_overrides(tokens)) == 0
	not informational("actionlint", tokens)
	count(unresolved_tokens(tokens)) == 0
	count(shell_expansion_tokens(tokens)) == 0
}

check_satisfied(check_id) if {
	root := makefile_check_root[check_id]
	some recipe in path_recipes(root)
	recipe_satisfies(check_id, recipe)
}

deny contains f if {
	applicable
	input.makefile == null
	some check_id, _ in check_tool
	f := finding(check_id, "noncompliant", makefile_path, 0, "root Makefile is missing")
}

deny contains f if {
	has_makefile
	some check_id, root in makefile_check_root
	count(rules_defining(root)) == 0
	f := finding(
		check_id, "noncompliant", makefile_path, 0,
		sprintf("required Make target %q is absent", [root]),
	)
}

closure_indeterminate_reason(root) := "Makefile includes other files; the recipes cannot be proven" if {
	includes_present
} else := "Makefile parse was recovered from syntax errors; facts may be incomplete" if {
	parse_recovered
} else := sprintf("the %q target reaches a target with several rules with recipes or a double-colon definition", [root]) if {
	root_definitions_ambiguous(root)
} else := sprintf("the %q target reaches a conditional Make rule; its recipes cannot be proven", [root]) if {
	conditional_path(root)
} else := sprintf("the %q target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven", [root]) if {
	ignored_errors_path(root)
} else := "a rule names its target through a variable the policy cannot resolve; the recipes cannot be proven" if {
	unresolved_target_rule
} else := sprintf("the %q target reaches dynamic recursive Make; its recipes cannot be proven", [root]) if {
	dynamic_make_delegation(root)
} else := sprintf("the %q target reaches an unproven recursive Make invocation; its recipes cannot be proven", [root]) if {
	unproven_make_delegation(root)
} else := "the Makefile uses `.ONESHELL`, so a later recipe line can hide an earlier failure; the recipes cannot be proven" if {
	oneshell_present
}

deny contains f if {
	has_makefile
	some check_id, root in makefile_check_root
	count(rules_defining(root)) > 0
	not closure_provable(root)
	f := finding(
		check_id, "indeterminate", makefile_path, 0,
		closure_indeterminate_reason(root),
	)
}

# An invocation whose status cannot fail the target: `-` prefix, `|| true`,
# a trailing pipe, or a following `;` command.
deny contains f if {
	some check_id, root in makefile_check_root
	closure_provable(root)
	some recipe in path_recipes(root)
	not recipe_satisfies(check_id, recipe)
	tool := check_tool[check_id]
	some tokens in tool_arguments(recipe, tool)
	not invocation_binds(recipe, tool, tokens)
	f := finding(
		check_id, "noncompliant", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe soft-skips %s; its exit status cannot fail the target", [root, tool]),
	)
}

# YL-001: a binding yamllint that lacks --strict, or overrides the config.
deny contains f if {
	closure_provable(lint_target)
	some recipe in path_recipes(lint_target)
	not recipe_satisfies("YL-001", recipe)
	some tokens in yamllint_evidence(recipe)
	count(unresolved_tokens(tokens)) == 0
	not strict_flag(tokens)
	f := finding(
		"YL-001", "noncompliant", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe runs yamllint without --strict; warnings would not fail the target", [lint_target]),
	)
}

# An option spelling the policy cannot read could be an abbreviation of a flag
# that prints and exits, so the invocation proves nothing.
deny contains f if {
	closure_provable(lint_target)
	some recipe in path_recipes(lint_target)
	not recipe_satisfies("YL-001", recipe)
	some tokens in yamllint_evidence(recipe)
	unknown := unknown_yamllint_options(tokens)
	count(unknown) > 0
	f := finding(
		"YL-001", "noncompliant", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe runs yamllint with an unrecognized option: %s; its effect cannot be proven", [lint_target, concat(", ", sort(unknown))]),
	)
}

deny contains f if {
	closure_provable(lint_target)
	some recipe in path_recipes(lint_target)
	not recipe_satisfies("YL-001", recipe)
	some tokens in binding_arguments(recipe, "yamllint")
	overrides := yamllint_overrides(tokens)
	count(overrides) > 0
	f := finding(
		"YL-001", "noncompliant", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe runs yamllint with %s, which overrides the estate configuration or hides warnings", [lint_target, concat(", ", sort(overrides))]),
	)
}

# A binding invocation with no proven enumeration is reported regardless of the
# other defects: the no-strict and unresolved findings above both require
# enumeration evidence, so without this a recipe that runs an unfed linter and
# also lacks `--strict` would be reported nowhere at all. Overrides are still
# excluded because that finding does not require evidence and would otherwise
# duplicate the report for the same invocation.
deny contains f if {
	closure_provable(lint_target)
	some recipe in path_recipes(lint_target)
	not recipe_satisfies("YL-001", recipe)
	some tokens in binding_arguments(recipe, "yamllint")
	count(yamllint_overrides(tokens)) == 0
	not recipe_selects_tracked_yaml(recipe)
	count(guarded_enumeration_arguments(recipe, "yamllint")) == 0
	f := finding(
		"YL-001", "noncompliant", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe runs yamllint without a `git ls-files` list covering %s; select tracked YAML only", [lint_target, concat(" and ", yaml_pathspecs)]),
	)
}

# The listing is piped to yamllint, but that invocation is not the one whose
# status reaches Make: a later command supplies the exit status. The later
# invocation can repeat the fed one's arguments, so token equality alone does
# not identify which invocation received the listing.
deny contains f if {
	closure_provable(lint_target)
	some recipe in path_recipes(lint_target)
	not recipe_satisfies("YL-001", recipe)
	recipe.ignore_errors == false
	count(pipeline_enumeration_arguments(recipe)) > 0
	count(pipeline_evidence(recipe)) == 0
	f := finding(
		"YL-001", "noncompliant", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe soft-skips yamllint; its exit status cannot fail the target", [lint_target]),
	)
}

deny contains f if {
	closure_provable(lint_target)
	some recipe in path_recipes(lint_target)
	not recipe_satisfies("YL-001", recipe)
	some tokens in yamllint_evidence(recipe)
	unresolved := unresolved_tokens(tokens)
	count(unresolved) > 0
	f := finding(
		"YL-001", "indeterminate", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe runs yamllint with unresolved Make variables: %s; its flags cannot be proven", [lint_target, concat(", ", sort(unresolved))]),
	)
}

deny contains f if {
	closure_provable(lint_target)
	some recipe in path_recipes(lint_target)
	not recipe_satisfies("YL-002", recipe)
	some tokens in binding_arguments(recipe, "actionlint")
	unresolved := unresolved_tokens(tokens)
	count(unresolved) > 0
	f := finding(
		"YL-002", "indeterminate", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe runs actionlint with unresolved Make variables: %s; its flags cannot be proven", [lint_target, concat(", ", sort(unresolved))]),
	)
}

# A `$$` reference is evaluated by the shell at run time, so an empty value can
# switch off an integration exactly as an empty literal would. The token is
# shown with the sentinel restored to the `$` the shell reads.
deny contains f if {
	closure_provable(lint_target)
	some recipe in path_recipes(lint_target)
	not recipe_satisfies("YL-002", recipe)
	some tokens in binding_arguments(recipe, "actionlint")
	expansions := shell_expansion_tokens(tokens)
	count(expansions) > 0
	shown := {replace(token, shell_dollar, "$") | some token in expansions}
	f := finding(
		"YL-002", "indeterminate", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe runs actionlint with shell expansions: %s; its flags cannot be proven", [lint_target, concat(", ", sort(shown))]),
	)
}

deny contains f if {
	closure_provable(lint_target)
	some recipe in path_recipes(lint_target)
	not recipe_satisfies("YL-002", recipe)
	some tokens in binding_arguments(recipe, "actionlint")
	overrides := actionlint_overrides(tokens)
	count(overrides) > 0
	f := finding(
		"YL-002", "noncompliant", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe runs actionlint with %s, which switches off the shellcheck integration", [lint_target, concat(", ", sort(overrides))]),
	)
}

deny contains f if {
	some check_id, tool in check_tool
	root := makefile_check_root[check_id]
	closure_provable(root)
	some recipe in path_recipes(root)
	not recipe_satisfies(check_id, recipe)
	some tokens in binding_arguments(recipe, tool)
	informational(tool, tokens)
	f := finding(
		check_id, "noncompliant", makefile_path, recipe.location.start_line,
		sprintf("%q-path recipe runs %s only to print information; it lints nothing", [root, tool]),
	)
}

tool_invoked_on_path(root, tool) if {
	some recipe in path_recipes(root)
	tool_invoked(recipe, tool)
}

# No invocation was found, and a reachable recipe still carries a variable the
# policy could not resolve: the tool may be hidden behind it.
unresolved_on_path(root) := {name |
	some recipe in path_recipes(root)
	some name in unresolved_references(recipe_text(recipe))
}

deny contains f if {
	some check_id, root in makefile_check_root
	closure_provable(root)
	not check_satisfied(check_id)
	tool := check_tool[check_id]
	not tool_invoked_on_path(root, tool)
	unresolved := unresolved_on_path(root)
	count(unresolved) > 0
	f := finding(
		check_id, "indeterminate", makefile_path, 0,
		sprintf("no recipe reachable from %q provably runs %s; unresolved Make variables: %s", [root, tool, concat(", ", sort(unresolved))]),
	)
}

deny contains f if {
	some check_id, root in makefile_check_root
	closure_provable(root)
	not check_satisfied(check_id)
	tool := check_tool[check_id]
	not tool_invoked_on_path(root, tool)
	count(unresolved_on_path(root)) == 0
	f := finding(
		check_id, "noncompliant", makefile_path, 0,
		sprintf("no recipe reachable from %q runs %s", [root, tool]),
	)
}

# -- YL-003: the yamllint configuration ----------------------------------------

alternate_names := input.alternate_yamllint_configs

# yamllint reads `.yamllint` and `.yamllint.yaml` before `.yamllint.yml`, so
# either of them silently replaces the file the baseline governs.
deny contains f if {
	yaml_applicable
	some name in alternate_names
	f := finding(
		"YL-003", "noncompliant", name, 0,
		sprintf("%s takes precedence over or duplicates %s; remove it and keep one local configuration", [name, local_filename]),
	)
}

deny contains f if {
	yaml_applicable
	input.yamllint_base == null
	f := finding(
		"YL-003", "noncompliant", base_filename, 0,
		sprintf("%s is missing; copy the canonical estate yamllint base verbatim", [base_filename]),
	)
}

deny contains f if {
	yaml_applicable
	input.yamllint_base != null
	input.yamllint_base.error != null
	f := finding(
		"YL-003", "indeterminate", base_filename, 0,
		sprintf("%s could not be read: %s", [base_filename, input.yamllint_base.error]),
	)
}

deny contains f if {
	yaml_applicable
	input.yamllint_base != null
	input.yamllint_base.error == null
	not input.yamllint_base.sha256 in base_sha256s
	f := finding(
		"YL-003", "noncompliant", base_filename, 0,
		sprintf("%s differs from the canonical estate yamllint base; copy it verbatim", [base_filename]),
	)
}

deny contains f if {
	yaml_applicable
	input.yamllint_local == null
	f := finding(
		"YL-003", "noncompliant", local_filename, 0,
		sprintf("%s is missing; it must extend %s", [local_filename, base_filename]),
	)
}

deny contains f if {
	yaml_applicable
	input.yamllint_local != null
	input.yamllint_local.error != null
	f := finding(
		"YL-003", "indeterminate", local_filename, 0,
		sprintf("%s could not be decoded: %s", [local_filename, input.yamllint_local.error]),
	)
}

local_decoded if {
	yaml_applicable
	input.yamllint_local != null
	input.yamllint_local.error == null
}

deny contains f if {
	local_decoded
	not is_object(input.yamllint_local.parsed)
	f := finding(
		"YL-003", "noncompliant", local_filename, 0,
		sprintf("%s must be a YAML mapping that extends %s", [local_filename, base_filename]),
	)
}

local_object := input.yamllint_local.parsed if {
	local_decoded
	is_object(input.yamllint_local.parsed)
}

deny contains f if {
	local_object
	object.get(local_object, "extends", null) != base_filename
	f := finding(
		"YL-003", "noncompliant", local_filename, 0,
		sprintf("%s must set `extends: %s`", [local_filename, base_filename]),
	)
}

# The base is the estate policy. A rule, a `yaml-files` list or an
# `ignore-from-file` in the local file would fork it, so only the keys the
# manifest allows (by default `extends` and `ignore`) are accepted.
deny contains f if {
	local_object
	some key, _ in local_object
	not key in local_allowed_keys
	f := finding(
		"YL-003", "noncompliant", local_filename, 0,
		sprintf("%s sets %q; the baseline allows only %s", [local_filename, key, concat(", ", local_allowed_keys)]),
	)
}

deny contains f if {
	local_object
	ignore := object.get(local_object, "ignore", null)
	ignore != null
	not is_string(ignore)
	not is_array(ignore)
	f := finding(
		"YL-003", "noncompliant", local_filename, 0,
		sprintf("%s must give `ignore` as a block of patterns or a list", [local_filename]),
	)
}

# -- YL-004: the actionlint configuration --------------------------------------

actionlint_path := input.actionlint_config.path

deny contains f if {
	workflows_applicable
	input.actionlint_config == null
	f := finding(
		"YL-004", "noncompliant", ".github/actionlint.yaml", 0,
		".github/actionlint.yaml is missing; it must declare the estate's self-hosted runner labels",
	)
}

deny contains f if {
	workflows_applicable
	input.actionlint_config != null
	input.actionlint_config.error != null
	f := finding(
		"YL-004", "indeterminate", actionlint_path, 0,
		sprintf("%s could not be decoded: %s", [actionlint_path, input.actionlint_config.error]),
	)
}

declared_labels := labels if {
	workflows_applicable
	input.actionlint_config != null
	input.actionlint_config.error == null
	is_object(input.actionlint_config.parsed)
	runner := object.get(input.actionlint_config.parsed, "self-hosted-runner", {})
	is_object(runner)
	labels := object.get(runner, "labels", [])
	is_array(labels)
}

deny contains f if {
	workflows_applicable
	input.actionlint_config != null
	input.actionlint_config.error == null
	not declared_labels
	f := finding(
		"YL-004", "noncompliant", actionlint_path, 0,
		sprintf("%s must carry `self-hosted-runner.labels` as a list", [actionlint_path]),
	)
}

deny contains f if {
	some label in runner_labels
	declared := declared_labels
	not label in declared
	f := finding(
		"YL-004", "noncompliant", actionlint_path, 0,
		sprintf("%s must list the runner label %q, so actionlint accepts the estate's self-hosted runners", [actionlint_path, label]),
	)
}

# -- YL-005: CI installs the tools through the pinned action -------------------

workflow_jobs(workflow) := jobs if {
	workflow.error == null
	jobs := object.get(workflow.parsed, "jobs", {})
	is_object(jobs)
}

# A condition GitHub Actions never satisfies, written either as the YAML
# boolean or as an expression whose whole body is the `false` literal. Only
# the literal is judged: any other expression depends on run-time context the
# policy cannot evaluate, and is treated as a step that may run.
disabled_condition(value) if value == false

disabled_condition(value) if {
	is_string(value)
	body := trim_space(trim_suffix(trim_prefix(trim_space(value), "${{"), "}}"))
	lower(trim_space(body)) == "false"
}

condition_disabled(holder) if disabled_condition(object.get(holder, "if", null))

# Steps that CI can actually reach. A step guarded by a literally false
# condition, or sitting in a job guarded by one, never runs, so it can neither
# install the lint tools nor be the evidence that CI runs the lint gate.
workflow_enabled_steps(workflow) := {[job_id, index, step] |
	some job_id, job in workflow_jobs(workflow)
	is_object(job)
	not condition_disabled(job)
	steps := object.get(job, "steps", [])
	is_array(steps)
	some index, step in steps
	is_object(step)
	not condition_disabled(step)
}

step_label(step, index) := step.name if {
	is_string(step.name)
} else := sprintf("step %d", [index + 1])

# A job that calls a reusable workflow may run the lint gate inside it; the
# policy cannot see that far.
reusable_job_present if {
	some workflow in input.workflows
	some _, job in workflow_jobs(workflow)
	is_object(job)
	is_string(job.uses)
}

workflow_decode_failed if {
	some workflow in input.workflows
	workflow.error != null
}


# A step that runs the lint gate: `make lint`, in command position, with any
# options or other targets, as a whole word so `make markdownlint` and
# `make lint-whitaker` are not mistaken for it. The policy does not parse
# shell, so it proves the one shape it can read directly, after erasing what
# the shell would not execute: quoted text (`echo '; make lint'` passes the
# words to echo) and comments. A dry run (`-n`, `--dry-run`, `-q`, `-t`) runs
# no recipe, and anything after the target but `&&` or a redirect (`|| true`,
# `; exit 0`, a pipe) leaves the exit status unable to fail the job.
without_quoted_text(script) := regex.replace(
	regex.replace(script, `'[^'\n]*'`, "''"),
	`"[^"\n]*"`, `""`,
)

without_comments(script) := regex.replace(script, `(?m)(^|[[:space:]])#.*$`, "${1}")

lint_command_pattern := sprintf(
	`(?m)(^|[;&(])[[:space:]]*(%s)*([^[:space:];|&()\n]*/)?make(([[:space:]]+[^[:space:];|&()\n]+)*)[[:space:]]+lint(([[:space:]]+([^[:space:];|&()\n]+|[0-9]*>&[0-9]+))*)[[:space:]]*(&&|$)`,
	[env_assignment_prefix],
)

dry_run_pattern := `(^|[[:space:]])(-[a-zA-Z]*[nqt][a-zA-Z]*|--dry-run|--just-print|--recon|--question|--touch)([[:space:]]|$)`

lint_commands(script) := {match[0] |
	some match in regex.find_all_string_submatch_n(
		lint_command_pattern,
		without_comments(without_quoted_text(script)),
		-1,
	)
	not regex.match(dry_run_pattern, match[0])
}

# `continue-on-error` turns a failing step or job into a pass.
continues_on_error(holder) if object.get(holder, "continue-on-error", false) in {true, "true"}

step_runs_lint(step) if {
	is_string(step.run)
	not continues_on_error(step)
	count(lint_commands(step.run)) > 0
}

lint_steps := {[workflow.path, job_id, index, step] |
	some workflow in input.workflows
	some [job_id, index, step] in workflow_enabled_steps(workflow)
	not continues_on_error(workflow_jobs(workflow)[job_id])
	step_runs_lint(step)
}

installer_prefix := sprintf("%s@", [installer_action])

installer_step(step) if {
	is_string(step.uses)
	startswith(step.uses, installer_prefix)
}

installer_ref(step) := substring(step.uses, count(installer_prefix), -1)

installer_pinned(step) if regex.match(`^[0-9a-f]{40}$`, installer_ref(step))

# An installer step counts when it is enabled, in the same job and earlier than
# the lint step, because the job's PATH only changes for the steps after it.
installers_before(workflow_path, job_id, index) := {[installer_index, step] |
	some workflow in input.workflows
	workflow.path == workflow_path
	some [installer_job, installer_index, step] in workflow_enabled_steps(workflow)
	installer_job == job_id
	installer_index < index
	installer_step(step)
}

deny contains f if {
	workflows_applicable
	some workflow in input.workflows
	workflow.error != null
	f := finding(
		"YL-005", "indeterminate", workflow.path, 0,
		sprintf("%s could not be decoded: %s", [workflow.path, workflow.error]),
	)
}

deny contains f if {
	workflows_applicable
	some [workflow_path, job_id, index, step] in lint_steps
	count(installers_before(workflow_path, job_id, index)) == 0
	f := finding(
		"YL-005", "noncompliant", workflow_path, 0,
		sprintf("job %q runs the lint gate (%s) without an earlier step using %s", [job_id, step_label(step, index), installer_action]),
	)
}

deny contains f if {
	workflows_applicable
	some [workflow_path, job_id, index, _] in lint_steps
	some [_, installer] in installers_before(workflow_path, job_id, index)
	not installer_pinned(installer)
	f := finding(
		"YL-005", "noncompliant", workflow_path, 0,
		sprintf("job %q pins %s to %q; pin it to a full commit SHA", [job_id, installer_action, installer_ref(installer)]),
	)
}

deny contains f if {
	workflows_applicable
	not workflow_decode_failed
	count(lint_steps) == 0
	not reusable_job_present
	f := finding(
		"YL-005", "noncompliant", ".github/workflows", 0,
		sprintf("no CI job runs `make %s`; the YAML lint gate is not enforced in CI", [lint_target]),
	)
}

# A job that calls a reusable workflow may run the lint gate inside it; the
# policy cannot see that far, so absence is not proven while such a job exists.
deny contains f if {
	workflows_applicable
	not workflow_decode_failed
	count(lint_steps) == 0
	reusable_job_present
	f := finding(
		"YL-005", "indeterminate", ".github/workflows", 0,
		sprintf("no workflow provably runs `make %s`; a job calls a reusable workflow that was not inspected", [lint_target]),
	)
}

# Hand-rolled provisioning of the tools, or a third-party lint action, forks
# the versions the installer pins; the installer is the one place they move.
deny contains f if {
	workflows_applicable
	some workflow in input.workflows
	some [job_id, index, step] in workflow_enabled_steps(workflow)
	is_string(step.run)
	some pattern in hand_rolled_patterns
	regex.match(pattern, step.run)
	f := finding(
		"YL-005", "noncompliant", workflow.path, 0,
		sprintf("job %q provisions a lint tool by hand (%s); use %s", [job_id, step_label(step, index), installer_action]),
	)
}

deny contains f if {
	workflows_applicable
	some workflow in input.workflows
	some [job_id, index, step] in workflow_enabled_steps(workflow)
	is_string(step.uses)
	some action in lint_actions
	startswith(step.uses, sprintf("%s@", [action]))
	f := finding(
		"YL-005", "noncompliant", workflow.path, 0,
		sprintf("job %q lints through %s (%s); run the Make gate with %s instead", [job_id, action, step_label(step, index), installer_action]),
	)
}
