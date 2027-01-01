package canon.lint_rules.ci_gate_integrity_test

import data.canon.lint_rules.ci_gate_integrity as rule
import data.fixtures
import rego.v1

ids(envelope) := {finding.rule_id | some finding in rule.deny with input as envelope}

test_clean_checkout_has_no_findings if {
	count(rule.deny) == 0 with input as fixtures.clean
}

test_soft_gate_step_is_gi_001 if {
	ids(fixtures.soft_step) == {"GI-001"}
}

test_unpinned_reference_is_gi_002 if {
	ids(fixtures.unpinned) == {"GI-002"}
}

test_unrun_doctests_are_gi_003 if {
	ids(fixtures.doctests) == {"GI-003"}
}

test_masked_recipe_is_gi_004 if {
	ids(fixtures.masked) == {"GI-004"}
}

test_findings_are_warnings_by_default if {
	{finding.severity | some finding in rule.deny with input as fixtures.masked} == {"warning"}
}

test_unread_file_is_indeterminate if {
	{finding.verdict | some finding in rule.deny with input as fixtures.unread} == {"indeterminate"}
}

test_unread_file_says_not_checked if {
	every finding in rule.deny {
		startswith(finding.msg, "not checked: ")
	} with input as fixtures.unread
}

test_foreign_envelope_is_refused_as_an_error if {
	{finding.severity | some finding in rule.deny with input as fixtures.foreign} == {"error"}
}
