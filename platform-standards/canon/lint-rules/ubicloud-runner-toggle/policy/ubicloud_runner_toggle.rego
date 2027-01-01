# Evaluate the literal runner choices in the decoded workflow envelope.
package canon.lint_rules.ubicloud_runner_toggle

import rego.v1

finding(verdict, path, message) := {
	"rule_id": "UR-001",
	"severity": "warning",
	"verdict": verdict,
	"path": path,
	"line": 0,
	"msg": message,
}

valid if {
	input.kind == "policy-input/main-owned-codescene-coverage"
	input.schema_version == 1
	is_array(input.workflows)
}

deny contains finding("indeterminate", ".github/workflows", "Expected decoded workflows at schema version 1") if not valid

deny contains finding("indeterminate", workflow.path, msg) if {
	valid
	some workflow in input.workflows
	workflow.error != null
	msg := sprintf("Cannot read workflow: %s", [workflow.error])
}

# Match a complete two-arm expression: hosted when the guard holds, else an
# Ubicloud label or a matrix value.
choice := `^\$\{\{\s*(.+?)\s*&&\s*'(ubuntu|macos|windows)-[a-z0-9.-]+'\s*\|\|\s*('ubicloud-[a-z0-9.-]+'|matrix(\.[a-zA-Z0-9_-]+|\[\s*'[a-zA-Z0-9_-]+'\s*\])+)\s*\}\}$`

# A matrix reference, written with dots, brackets or both.
matrix_reference := `matrix((\.[a-zA-Z0-9_-]+|\[\s*'[a-zA-Z0-9_-]+'\s*\])+)`

tokens(guard) := regex.find_n(`'[^']*'|\|\||&&|==|!=|<=|>=|[!()<>,]|[^\s()!=&|,'<>]+`, guard, -1)

# Parenthesis depth before the token at `i`.
depth(toks, i) := count([1 | some j, t in toks; j < i; t == "("]) - count([1 | some j, t in toks; j < i; t == ")"])

closing(toks, open) := min({j |
	some j, t in toks
	j > open
	t == ")"
	depth(toks, j + 1) == depth(toks, open)
})

# A span is an alternative when only "||", a parenthesis or nothing bounds it.
alternative(toks, first, last) if {
	bounded(toks, first - 1, "(")
	bounded(toks, last + 1, ")")
}

bounded(_, i, _) if i < 0

bounded(toks, i, _) if i >= count(toks)

bounded(toks, i, _) if toks[i] == "||"

bounded(toks, i, bracket) if toks[i] == bracket

# The toggle decides the guard when it, and every group around it, is an
# alternative. Negation, "&&" and function calls all break that chain.
decides(toks) if {
	some i, t in toks
	t == "vars.UBICLOUD_RUNNERS"
	toks[i + 1] == "=="
	toks[i + 2] == "'off'"
	alternative(toks, i, i + 2)
	not buried(toks, i)
}

# A group around the token at `i` that is not itself an alternative.
buried(toks, i) if {
	some open, p in toks
	p == "("
	open < i
	close := closing(toks, open)
	close > i
	not alternative(toks, open, close)
}

safe(value) if {
	text := regex.replace(value, `\s+`, " ")
	groups := regex.find_all_string_submatch_n(choice, trim_space(text), 1)[0]
	toks := tokens(groups[1])

	# An unbracketed operator would bind to the hosted label instead.
	count([t | some i, t in toks; t in {"||", "&&"}; depth(toks, i) == 0]) == 0
	decides(toks)
}

# A job that does not run while the variable is off obeys the switch too.
skipped_when_off(job) if {
	text := regex.replace(job["if"], `\s+`, " ")
	toks := tokens(trim_suffix(trim_prefix(trim_space(text), "${{"), "}}"))
	some i, t in toks
	t == "vars.UBICLOUD_RUNNERS"
	toks[i + 1] == "!="
	toks[i + 2] == "'off'"
	conjunct(toks, i, i + 2)
	not alternated(toks, i)
	not wrapped_loosely(toks, i)
}

conjunct(toks, first, last) if {
	joined(toks, first - 1, "(")
	joined(toks, last + 1, ")")
}

joined(_, i, _) if i < 0

joined(toks, i, _) if i >= count(toks)

joined(toks, i, _) if toks[i] == "&&"

joined(toks, i, bracket) if toks[i] == bracket

# An "||" beside the token, or beside a group around it, lets the job run.
alternated(toks, i) if {
	some j, t in toks
	t == "||"
	depth(toks, j) <= depth(toks, i)
	same_group(toks, i, j)
}

same_group(toks, i, j) if {
	every_depth := depth(toks, j)
	count([1 |
		some k, _ in toks
		k >= min([i, j])
		k <= max([i, j])
		depth(toks, k) < every_depth
	]) == 0
}

wrapped_loosely(toks, i) if {
	some open, p in toks
	p == "("
	open < i
	close := closing(toks, open)
	close > i
	not conjunct(toks, open, close)
}

runner_fields(job) := direct | calls if {
	direct := {value | value := job["runs-on"]}
	calls := {value | job.uses; value := job["with"].runner}
}

# Follow only the matrix properties used as runner selectors. A selector that is
# already guarded covers whatever its matrix arm names.
choices(job) := direct | indirect if {
	direct := {value |
		some field in runner_fields(job)
		walk(field, [_, value])
		is_string(value)
	}
	indirect := {value |
		some field in direct
		not safe(field)
		some reference in regex.find_all_string_submatch_n(matrix_reference, field, -1)
		segments := regex.find_n(`[a-zA-Z0-9_-]+`, reference[1], -1)
		walk(job.strategy.matrix, [path, value])
		is_string(value)
		under([part | some part in path; is_string(part)], segments)
	}
}

under(names, segments) if array.slice(names, 0, count(segments)) == segments

under(names, segments) if array.slice(names, 0, count(segments) + 1) == array.concat(["include"], segments)

deny contains finding("noncompliant", workflow.path, msg) if {
	valid
	some workflow in input.workflows
	some name, job in workflow.parsed.jobs
	not skipped_when_off(job)
	some value in choices(job)
	contains(lower(value), "ubicloud-")
	not safe(value)
	msg := sprintf("Job %s must guard its Ubicloud runner with vars.UBICLOUD_RUNNERS == 'off' as an alternative of its guard and select a hosted fallback", [name])
}
