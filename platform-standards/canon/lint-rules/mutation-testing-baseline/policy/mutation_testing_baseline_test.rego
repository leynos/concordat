# Fixture tests for MT-001, scheduled mutation testing.
package canon.lint_rules.mutation_testing_baseline_test

import rego.v1

import data.canon.lint_rules.mutation_testing_baseline as policy

verdicts(name) := {[finding.verdict, finding.msg] | some finding in findings} if {
  findings := policy.deny with input as data.fixtures[name]
}

test_compliant_and_out_of_scope_checkouts_are_clean if {
  every name in [
    "compliant_rust",
    "compliant_python",
    "compliant_both",
    "no_languages",
    "no_tests",
    "tool_config_only",
    "exempt",
  ] {
    count(verdicts(name)) == 0
  }
}

test_missing_call if {
  verdicts("missing") == {["noncompliant", "no scheduled mutation testing for Rust: no workflow calls mutation-cargo.yml"]}
}

test_both_languages_need_both_calls if {
  verdicts("one_of_two") == {["noncompliant", "no scheduled mutation testing for Python: no workflow calls mutation-mutmut.yml"]}
}

test_branch_and_tag_pins_are_refused if {
  every name in ["branch_pin", "tag_pin"] {
    verdicts(name) == {["noncompliant", "the Rust mutation call in job cargo is not pinned to a full commit SHA"]}
  }
}

test_false_expression_disables_a_call_however_spaced if {
  every condition in ["false", "${{false}}", "${{  false  }}"] {
    findings := policy.deny with input as data.fixtures.compliant_rust
      with input.workflows as [object.union(data.fixtures.compliant_rust.workflows[0], {"parsed": {"jobs": {"cargo": {"if": condition}}}})]
    count(findings) == 1
  }
}

test_local_call_takes_no_ref if {
  count(verdicts("local_call")) == 0
  verdicts("local_call_with_ref") == {["noncompliant", "the Rust mutation call in job cargo is not pinned to a full commit SHA"]}
}

test_dynamic_reference_is_indeterminate if {
  verdicts("dynamic_ref") == {["indeterminate", "job cargo names the mutation workflow by an expression"]}
}

test_no_schedule if {
  verdicts("no_schedule") == {["noncompliant", "the Rust mutation call in job cargo has no schedule"]}
}

test_no_dispatch if {
  verdicts("no_dispatch") == {["noncompliant", "the Rust mutation call in job cargo cannot be started by hand (no workflow_dispatch)"]}
}

test_pull_request_trigger if {
  verdicts("pull_request") == {["noncompliant", "the Rust mutation call in job cargo runs on a pull request or merge group"]}
}

test_unreadable_workflow_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.unreadable
  {finding.verdict | some finding in findings} == {"indeterminate"}
}

test_exemption_covers_one_language_only if {
  verdicts("exempt_one_language") == {["noncompliant", "no scheduled mutation testing for Python: no workflow calls mutation-mutmut.yml"]}
}

test_exemption_without_a_reason_is_void if {
  findings := policy.deny with input as data.fixtures.exempt
    with data.parameters.exemptions as [{"repository": "leynos/femtologging", "reason": "  "}]
  count(findings) == 1
}

test_nested_manifest_is_in_scope if {
  verdicts("nested_manifest") == {["noncompliant", "no scheduled mutation testing for Rust: no workflow calls mutation-cargo.yml"]}
}

test_unread_project_file_is_indeterminate_without_a_language if {
  verdicts("unread_project") == {["indeterminate", "cannot tell which languages are tested: cannot read pyproject.toml: Permission denied"]}
}

test_every_finding_is_a_warning if {
  findings := policy.deny with input as data.fixtures.missing
  {finding.severity | some finding in findings} == {"warning"}
}

test_wrong_envelope_is_an_error if {
  findings := policy.deny with input as {"kind": "other"}
  {[finding.severity, finding.verdict] | some finding in findings} == {["error", "indeterminate"]}
}
