# Fixture tests for TP-001 to TP-004 and the indeterminate verdicts.
package canon.lint_rules.test_parallelism_test

import data.canon.lint_rules.test_parallelism as policy
import rego.v1

findings(fixture) := fs if {
	fs := policy.deny with input as fixture with data.parameters as {"exemptions": []}
}

ids(fixture) := {f.rule_id | some f in findings(fixture)}

verdicts(fixture) := {[f.rule_id, f.verdict] | some f in findings(fixture)}

exempted(fixture, site) := fs if {
	entries := [{"repository": "leynos/example", "site": site, "reason": "shares the cluster"}]
	fs := policy.deny with input as fixture with data.parameters as {"exemptions": entries}
}

test_parallel_runs_are_compliant if {
	count(findings(data.fixtures.compliant)) == 0
}

test_an_empty_checkout_is_compliant if {
	count(findings(data.fixtures.empty)) == 0
}

test_a_wrong_envelope_is_refused if {
	verdicts(data.fixtures.wrong_kind) == {["EN-001", "indeterminate"]}
}

# -- TP-001 --------------------------------------------------------------------

test_pytest_without_workers_is_noncompliant if {
	verdicts(data.fixtures.pytest_serial) == {["TP-001", "noncompliant"]}
}

test_pytest_with_xdist_disabled_is_noncompliant if {
	verdicts(data.fixtures.pytest_no_xdist) == {["TP-001", "noncompliant"]}
}

test_pytest_with_an_unresolved_word_is_indeterminate if {
	verdicts(data.fixtures.pytest_unresolved) == {["TP-001", "indeterminate"]}
}

test_pytest_workers_from_configuration_are_compliant if {
	count(findings(data.fixtures.pytest_configured)) == 0
}

test_pytest_workers_from_a_make_variable_are_compliant if {
	count(findings(data.fixtures.variable_workers)) == 0
}

# -- TP-002 --------------------------------------------------------------------

test_test_threads_one_is_noncompliant if {
	verdicts(data.fixtures.serial_lane_threads) == {["TP-002", "noncompliant"]}
}

test_nextest_test_threads_in_the_environment_is_noncompliant if {
	verdicts(data.fixtures.serial_lane_env) == {["TP-002", "noncompliant"]}
}

test_a_serial_nextest_group_is_noncompliant if {
	fs := findings(data.fixtures.serial_group)
	{[f.rule_id, f.path] | some f in fs} == {["TP-002", ".config/nextest.toml"]}
}

# -- TP-003 --------------------------------------------------------------------

test_unkeyed_serial_is_noncompliant if {
	fs := findings(data.fixtures.unkeyed_serial)
	{[f.rule_id, f.path] | some f in fs} == {["TP-003", "src/db.rs"]}
}

test_unkeyed_serial_cannot_be_exempted if {
	count(exempted(data.fixtures.unkeyed_serial, "src/db.rs")) == 1
}

test_a_key_alone_is_not_a_reason if {
	verdicts(data.fixtures.keyed_unreasoned) == {["TP-003", "noncompliant"]}
}

test_a_keyed_serial_with_a_comment_is_compliant if {
	count(findings(data.fixtures.keyed_reasoned)) == 0
}

test_a_keyed_serial_is_exempt_by_path if {
	count(exempted(data.fixtures.keyed_unreasoned, "src/env.rs")) == 0
}

test_a_keyed_serial_is_exempt_by_key if {
	count(exempted(data.fixtures.keyed_unreasoned, "serial(cwd)")) == 0
}

# -- TP-004 --------------------------------------------------------------------

test_pylint_without_jobs_is_noncompliant if {
	verdicts(data.fixtures.pylint_serial) == {["TP-004", "noncompliant"]}
}

test_pylint_with_one_job_is_noncompliant if {
	verdicts(data.fixtures.pylint_one_job) == {["TP-004", "noncompliant"]}
}

test_pylint_jobs_from_configuration_are_compliant if {
	count(findings(data.fixtures.pylint_configured)) == 0
}

test_pylint_with_an_unresolved_word_is_indeterminate if {
	verdicts(data.fixtures.pylint_unresolved) == {["TP-004", "indeterminate"]}
}

# -- exemptions ----------------------------------------------------------------

test_a_named_exemption_covers_its_site if {
	count(exempted(data.fixtures.pytest_serial, "Makefile:test")) == 0
}

test_an_exemption_for_another_site_does_not_apply if {
	count(exempted(data.fixtures.pytest_serial, "Makefile:other")) == 1
}

test_an_exemption_for_another_repository_does_not_apply if {
	entries := [{"repository": "leynos/other", "site": "Makefile:test", "reason": "x"}]
	fs := policy.deny with input as data.fixtures.pytest_serial with data.parameters as {"exemptions": entries}
	count(fs) == 1
}

test_a_blank_reason_voids_an_exemption if {
	entries := [{"repository": "leynos/example", "site": "Makefile:test", "reason": "  "}]
	fs := policy.deny with input as data.fixtures.pytest_serial with data.parameters as {"exemptions": entries}
	count(fs) == 1
}

test_a_checkout_with_no_remote_has_no_exemptions if {
	entries := [{"repository": "leynos/example", "site": "Makefile:test", "reason": "x"}]
	fs := policy.deny with input as data.fixtures.no_remote with data.parameters as {"exemptions": entries}
	count(fs) == 1
}

# -- severity and unreadable evidence ------------------------------------------------

test_findings_default_to_warning if {
	{f.severity | some f in policy.deny with input as data.fixtures.pytest_serial with data.parameters as {}} == {"warning"}
}

test_severity_can_be_raised_to_error if {
	{f.severity | some f in policy.deny with input as data.fixtures.pytest_serial with data.parameters as {"severity": "error"}} == {"error"}
}

test_an_unreadable_file_is_indeterminate if {
	verdicts(data.fixtures.problems) == {["TP-005", "indeterminate"]}
}
