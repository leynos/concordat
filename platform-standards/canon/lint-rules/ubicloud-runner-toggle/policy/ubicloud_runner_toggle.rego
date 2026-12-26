# Evaluate the literal runner choices in the decoded workflow envelope.
package canon.lint_rules.ubicloud_runner_toggle

import rego.v1

finding(verdict, path, message) := {
	"rule_id": "UR-001",
	"severity": "error",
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

# Match a complete two-arm expression. Only disjunctions may precede the
# toggle, otherwise an earlier false operand could defeat the off switch.
choice := `^\$\{\{\s*(.+?)\s*&&\s*'(ubuntu|macos|windows)-[a-z0-9.-]+'\s*\|\|\s*'ubicloud-[a-z0-9.-]+'\s*\}\}$`

toggle := `^vars\.UBICLOUD_RUNNERS\s*==\s*'off'$`

safe(value) if {
	text := regex.replace(value, `\s+`, " ")
	groups := regex.find_all_string_submatch_n(choice, trim_space(text), 1)[0]
	regex.match(toggle, trim_space(groups[1]))
}

safe(value) if {
	text := regex.replace(value, `\s+`, " ")
	groups := regex.find_all_string_submatch_n(choice, trim_space(text), 1)[0]
	guard := trim_space(groups[1])
	startswith(guard, "(")
	endswith(guard, ")")
	terms := split(substring(guard, 1, count(guard) - 2), "||")
	last := count(terms) - 1
	regex.match(toggle, trim_space(terms[last]))
	every term in array.slice(terms, 0, last) {
		safe_prefix(term)
	}
}

safe_prefix(term) if {
	regex.match(`^\s*github\.[a-zA-Z0-9_.]+(\s*(==|!=)\s*('[^']+'|github\.[a-zA-Z0-9_.]+|true|false))?\s*$`, term)
}

runner_fields(job) := direct | calls if {
	direct := {value | value := job["runs-on"]}
	calls := {value | job.uses; value := job["with"].runner}
}

# Follow only matrix axes actually used as runner selectors.
choices(job) := direct | indirect if {
	direct := {value |
		some field in runner_fields(job)
		walk(field, [_, value])
		is_string(value)
	}
	indirect := {value |
		some field in direct
		axis := regex.find_all_string_submatch_n(`matrix\.([a-zA-Z0-9_-]+)`, field, -1)[_][1]
		walk(job.strategy.matrix, [path, value])
		axis in path
		is_string(value)
	}
}

deny contains finding("noncompliant", workflow.path, msg) if {
	valid
	some workflow in input.workflows
	some name, job in workflow.parsed.jobs
	some value in choices(job)
	contains(lower(value), "ubicloud-")
	not safe(value)
	msg := sprintf("Job %s must guard its Ubicloud runner with vars.UBICLOUD_RUNNERS == 'off' after any fork and Dependabot checks and select a hosted fallback", [name])
}
