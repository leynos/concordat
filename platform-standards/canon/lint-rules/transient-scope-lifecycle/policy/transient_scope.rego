package canon.lint_rules.transient_scope_lifecycle

import rego.v1

# Only complete, reviewed shell programs can establish the evidence contract.
# A copied launch line or a declaration supplied by the checkout cannot.
approved := {"4ffebce3321191256d81538fdb5a265208bc24d843d23193bbdbff754e5f897a", "0dd8a9385b7c01c73852ddd99cc4c218058a2481c8b9ad92886dab4b0439b9cf"}

valid if {
	input.kind == "policy-input/transient-scope-lifecycle"
	input.schema_version == 1
	is_array(input.scopes)
	is_array(input.unreadable)
}

deny contains f if {
	not valid
	f := {"rule_id": "EN-001", "severity": "error", "verdict": "indeterminate", "path": "", "line": 0, "msg": "expected transient scope lifecycle input version 1"}
}

deny contains f if {
	valid
	some path in input.unreadable
	f := {"rule_id": "TS-001", "severity": "warning", "verdict": "indeterminate", "path": path, "line": 0, "msg": "cannot inspect this file for transient scopes"}
}

problem(site) := ["noncompliant", "remove --wait from the scope invocation"] if {
	site.wait
} else := ["noncompliant", "preserve the launcher status across the pipeline or fallback"] if {
	site.masked
} else := ["noncompliant", "collect failed scopes or verify live timeout evidence before guaranteed unit-specific cleanup"] if {
	site.collection == "manual"
} else := ["indeterminate", "resolve the scope options and verify status and cleanup"] if {
	site.collection == "unknown"
} else := ["indeterminate", "verify durable logs, scope identity and launcher status before automatic collection"]

deny contains f if {
	valid
	some site in input.scopes
	not site.digest in approved
	result := problem(site)
	f := {"rule_id": "TS-001", "severity": "warning", "verdict": result[0], "path": site.path, "line": site.line, "msg": result[1]}
}
