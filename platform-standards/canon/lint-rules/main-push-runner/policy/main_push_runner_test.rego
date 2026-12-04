# Fixture tests for MP-001, the runner of a job that runs on a push to main.
package canon.lint_rules.main_push_runner_test

import rego.v1

import data.canon.lint_rules.main_push_runner as policy

profile(findings) := {
  [finding.verdict, finding.path, finding.msg] | some finding in findings
}

verdicts(findings) := {[finding.verdict, finding.path] | some finding in findings}

test_hosted_runner_is_compliant if {
  findings := policy.deny with input as data.fixtures.compliant_hosted
  count(findings) == 0
}

test_push_arm_on_github_is_compliant if {
  findings := policy.deny with input as data.fixtures.compliant_expression
  count(findings) == 0
}

test_ubicloud_for_pull_requests_only_is_compliant if {
  findings := policy.deny with input as data.fixtures.compliant_pr_arm
  count(findings) == 0
}

# The job fills the Ubicloud cache the pull-request lanes restore: it stays.
test_cache_writer_stays_on_ubicloud if {
  findings := policy.deny with input as data.fixtures.cache_writer
  count(findings) == 0
}

test_non_writer_on_ubicloud_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.non_writer
  verdicts(findings) == {
    ["noncompliant", ".github/workflows/ci.yml"],
  }
}

test_message_names_the_job if {
  findings := policy.deny with input as data.fixtures.non_writer
  some finding in findings
  contains(finding.msg, "job test runs on Ubicloud on a push to main")
}

# A bare `push` trigger has no branch filter, so it reaches main.
test_unfiltered_push_reaches_main if {
  findings := policy.deny with input as data.fixtures.non_writer_unfiltered_push
  verdicts(findings) == {
    ["noncompliant", ".github/workflows/ci.yml"],
  }
}

test_pull_request_only_workflow_is_out_of_scope if {
  findings := policy.deny with input as data.fixtures.pull_request_only
  count(findings) == 0
}

test_push_to_another_branch_is_out_of_scope if {
  findings := policy.deny with input as data.fixtures.other_branch_push
  count(findings) == 0
}

test_job_guarded_to_pull_requests_is_out_of_scope if {
  findings := policy.deny with input as data.fixtures.guarded_to_pull_requests
  count(findings) == 0
}

# `on` read as the boolean `true` by a YAML 1.1 loader is still the trigger.
test_true_trigger_key_is_read if {
  findings := policy.deny with input as data.fixtures.true_trigger_key
  verdicts(findings) == {
    ["noncompliant", ".github/workflows/ci.yml"],
  }
}

test_array_runs_on_is_read if {
  findings := policy.deny with input as data.fixtures.array_runs_on
  verdicts(findings) == {
    ["noncompliant", ".github/workflows/ci.yml"],
  }
}

# The runner travels from the calling job to the called workflow.
test_reusable_non_writer_is_judged_at_the_caller if {
  findings := policy.deny with input as data.fixtures.reusable_non_writer
  profile(findings) == {
    [
      "noncompliant",
      ".github/workflows/ci.yml",
      "job build runs on Ubicloud on a push to main and fills no Ubicloud cache; choose a GitHub-hosted runner on push, for example `github.event_name == 'push' && 'ubuntu-latest' || '<ubicloud label>'`, or name an exemption with a reason",
    ],
  }
}

test_reusable_writer_stays if {
  findings := policy.deny with input as data.fixtures.reusable_writer
  count(findings) == 0
}

test_reusable_on_a_hosted_label_is_compliant if {
  findings := policy.deny with input as data.fixtures.reusable_hosted
  count(findings) == 0
}

test_reusable_workflow_no_push_reaches_is_out_of_scope if {
  findings := policy.deny with input as data.fixtures.reusable_not_reached
  count(findings) == 0
}

test_matrix_runner_naming_ubicloud_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.matrix_runner
  verdicts(findings) == {
    ["noncompliant", ".github/workflows/ci.yml"],
  }
}

test_matrix_of_hosted_labels_is_compliant if {
  findings := policy.deny with input as data.fixtures.matrix_hosted
  count(findings) == 0
}

test_unreadable_expression_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.unreadable_expression
  profile(findings) == {
    [
      "indeterminate",
      ".github/workflows/ci.yml",
      "job test selects its runner from an expression this audit cannot read",
    ],
  }
}

test_undecodable_workflow_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.undecodable_workflow
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "workflow could not be read: invalid YAML: boom"],
  }
}

test_wrong_kind_is_refused if {
  findings := policy.deny with input as data.fixtures.wrong_kind
  profile(findings) == {
    [
      "indeterminate",
      ".github/workflows",
      "policy input is not a policy-input/main-owned-codescene-coverage envelope at schema version 1",
    ],
  }
}

test_no_workflows_is_compliant if {
  findings := policy.deny with input as data.fixtures.no_workflows
  count(findings) == 0
}

# A push filtered by tags alone never reaches a branch.
test_tag_only_push_is_out_of_scope if {
  findings := policy.deny with input as data.fixtures.tags_only_push
  count(findings) == 0
}

# A job that compiles through the shared setup action fills the Ubicloud cache.
test_shared_setup_action_is_a_cache_writer if {
  findings := policy.deny with input as data.fixtures.shared_action_writer
  count(findings) == 0
}

test_baseline_publisher_is_a_cache_writer if {
  findings := policy.deny with input as data.fixtures.baseline_publisher
  count(findings) == 0
}

# Only the caller's `runner` input is read, not its other inputs.
test_other_call_inputs_are_not_read_as_the_runner if {
  findings := policy.deny with input as data.fixtures.caller_with_other_expressions
  count(findings) == 0
}

test_caller_matrix_of_hosted_runners_is_compliant if {
  findings := policy.deny with input as data.fixtures.caller_matrix_runner
  count(findings) == 0
}

# A folded `runs-on` that spans lines (a fork fallback) is read, not refused:
# its Ubicloud arm still runs on a push.
test_folded_fork_fallback_is_read if {
  findings := policy.deny with input as data.fixtures.folded_fork_fallback
  verdicts(findings) == {["noncompliant", ".github/workflows/ci.yml"]}
}

test_folded_fork_fallback_guarded_to_pull_requests_is_out_of_scope if {
  findings := policy.deny with input as data.fixtures.folded_fork_fallback_pr_only
  count(findings) == 0
}

# Only the Ubicloud jobs are findings; each is reported by name.
test_every_non_writer_is_reported if {
  findings := policy.deny with input as data.fixtures.two_non_writers
  count(findings) == 2
}

exemptions := [{
  "repository": "leynos/demo",
  "workflow": "ci.yml",
  "job": "test",
  "reason": "needs a Ubicloud-only service",
}]

test_named_exemption_clears_the_job if {
  findings := policy.deny with input as data.fixtures.non_writer
    with data.parameters as {"exemptions": exemptions}
  count(findings) == 0
}

test_exemption_for_another_repository_does_not_apply if {
  other := [object.union(exemptions[0], {"repository": "leynos/other"})]
  findings := policy.deny with input as data.fixtures.non_writer
    with data.parameters as {"exemptions": other}
  count(findings) == 1
}

test_exemption_for_another_job_does_not_apply if {
  other := [object.union(exemptions[0], {"job": "lint"})]
  findings := policy.deny with input as data.fixtures.non_writer
    with data.parameters as {"exemptions": other}
  count(findings) == 1
}

# A blank reason voids the entry.
test_blank_reason_voids_the_exemption if {
  blank := [object.union(exemptions[0], {"reason": "  "})]
  findings := policy.deny with input as data.fixtures.non_writer
    with data.parameters as {"exemptions": blank}
  count(findings) == 1
}
