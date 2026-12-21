package canon.lint_rules.transient_scope_lifecycle_test

import rego.v1

import data.canon.lint_rules.transient_scope_lifecycle as policy

test_uncollected_scope if {
	some f in policy.deny with input as data.fixtures.scope
	f.verdict == "noncompliant"
	f.line == 4
	f.severity == "warning"
}

test_invalid_schema if {
	some f in policy.deny with input as {}
	f.rule_id == "EN-001"
}
