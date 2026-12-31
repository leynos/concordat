# Fixture tests for CV-005 main-owned CodeScene coverage publication.
package canon.lint_rules.main_owned_codescene_coverage_test

import rego.v1

import data.canon.lint_rules.main_owned_codescene_coverage as policy

profile(findings) := {
  [finding.verdict, finding.path, finding.msg] | some finding in findings
}

# The compliant fixture spells neither baseline path, so this is also the
# case where both workflows take the shared action's defaults and their
# coverage identities match on those.
test_compliant_workflows_have_no_findings if {
  findings := policy.deny with input as data.fixtures.compliant
  count(findings) == 0
}

test_explicit_baseline_identity_matches if {
  findings := policy.deny with input as data.fixtures.explicit_baseline_match
  count(findings) == 0
}

test_mismatched_python_baseline_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.mismatched_python_baseline
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request coverage baseline has no matching main publisher"],
  }
}

test_mismatched_rust_baseline_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.mismatched_rust_baseline
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request coverage baseline has no matching main publisher"],
  }
}

test_unrelated_pr_workflow_does_not_require_ratchet if {
  findings := policy.deny with input as data.fixtures.unrelated_pr_workflow
  count(findings) == 0
}

test_pr_check_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.pr_check
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow invokes CodeScene"],
  }
}

test_pr_upload_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.pr_upload
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow invokes CodeScene"],
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow receives CS_ACCESS_TOKEN"],
  }
}

test_pr_shell_check_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.pr_shell_check
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow invokes CodeScene"],
  }
}

# A direct command-line upload that names the token outside the sanctioned
# places is reported by the token clause; the action is the intended route.
test_main_shell_upload_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.main_shell_upload
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.1.if"],
  }
}

test_missing_main_upload_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.missing_main_upload
  profile(findings) == {
    ["noncompliant", ".github/workflows", "no main-only workflow writes the ratchet baseline and explicitly uploads CodeScene coverage"],
    ["noncompliant", ".github/workflows", "pull requests ratchet coverage on Linux with no Linux lane on the trunk push"],
  }
}

test_missing_pr_ratchet_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.missing_pr_ratchet
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yaml", "pull-request workflow lacks ratcheting coverage generation"],
  }
}

# A ratcheting step that never runs ratchets nothing, so a pull request whose
# only ratchet is disabled by its `if` still lacks one.
test_a_ratchet_step_disabled_by_if_does_not_count if {
  findings := policy.deny with input as data.fixtures.pr_ratchet_step_disabled_by_if
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yaml", "pull-request workflow lacks ratcheting coverage generation"],
  }
}

test_a_ratchet_step_disabled_by_an_expression_does_not_count if {
  findings := policy.deny with input as data.fixtures.pr_ratchet_step_disabled_by_expression
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yaml", "pull-request workflow lacks ratcheting coverage generation"],
  }
}

# The disabled-step rule holds on the matrix path too: a matrix-switched
# ratchet behind `if: false` ratchets on no leg, whatever the legs set.
test_a_matrix_ratchet_step_disabled_by_if_does_not_count if {
  findings := policy.deny with input as data.fixtures.pr_matrix_ratchet_step_disabled_by_if
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow lacks ratcheting coverage generation"],
  }
}

test_main_dispatch_wrong_branch_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.main_dispatch_wrong_branch
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene publication is not restricted to a main-only workflow"],
    ["noncompliant", ".github/workflows", "no main-only workflow writes the ratchet baseline and explicitly uploads CodeScene coverage"],
  }
}

test_main_dispatch_extra_trigger_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.main_dispatch_extra_trigger
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene publication is not restricted to a main-only workflow"],
    ["noncompliant", ".github/workflows", "no main-only workflow writes the ratchet baseline and explicitly uploads CodeScene coverage"],
  }
}

# A document that cannot be decoded is reported as indeterminate and nothing
# further is claimed about the repository: it has no readable coverage lane,
# so asserting that its publisher is missing would be a guess.
test_malformed_workflow_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.malformed
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "workflow shape cannot be evaluated safely"],
  }
}

# A reusable job hides its own steps, not the document. The finding names the
# job so an operator knows what was not read; the workflow's other jobs stay
# readable, which is what keeps the rule from going silent on a repository
# whose pull-request lane happens to delegate one leg.
test_a_reusable_job_is_indeterminate_by_name if {
  findings := policy.deny with input as data.fixtures.reusable
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "job coverage delegates to a reusable workflow this audit cannot read"],
  }
}

test_unrelated_reusable_workflow_is_ignored if {
  findings := policy.deny with input as data.fixtures.unrelated_reusable
  count(findings) == 0
}

# The shared action keeps one baseline per job, so a job with two coverage
# steps needs only one of them to ratchet.
test_a_job_ratchets_on_one_of_its_coverage_steps if {
  findings := policy.deny with input as data.fixtures.multiple_pr_coverage_steps
  count(findings) == 0
}

# Each job needs its own ratchet: a second job generating coverage without one
# is still reported.
test_a_second_job_without_a_ratchet_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.pr_second_job_without_ratchet
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow lacks ratcheting coverage generation"],
  }
}

# `with-ratchet: ${{ matrix.ratchet }}` ratchets on the legs whose entry sets
# the key true; one such leg is a ratcheting job.
test_a_matrix_switched_ratchet_with_a_true_leg_ratchets if {
  findings := policy.deny with input as data.fixtures.pr_matrix_ratchet_with_a_true_leg
  count(findings) == 0
}

test_a_matrix_switched_ratchet_with_no_true_leg_does_not if {
  findings := policy.deny with input as data.fixtures.pr_matrix_ratchet_with_no_true_leg
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow lacks ratcheting coverage generation"],
  }
}

test_each_pr_generator_requires_a_matching_main_identity if {
  findings := policy.deny with input as data.fixtures.multiple_pr_generators_one_unmatched
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request coverage baseline has no matching main publisher"],
  }
}

test_aliased_token_references_are_noncompliant if {
  findings := policy.deny with input as data.fixtures.aliased_token_references
  profile(findings) == {
    ["noncompliant", ".github/workflows/workflow-env.yml", "pull-request workflow receives CS_ACCESS_TOKEN"],
    ["noncompliant", ".github/workflows/job-env.yml", "pull-request workflow receives CS_ACCESS_TOKEN"],
    ["noncompliant", ".github/workflows/step-env.yml", "pull-request workflow receives CS_ACCESS_TOKEN"],
    ["noncompliant", ".github/workflows/action-input.yml", "pull-request workflow receives CS_ACCESS_TOKEN"],
  }
}

test_non_object_workflow_uses_safe_finding_path if {
  findings := policy.deny with input as data.fixtures.non_object_workflow
  profile(findings) == {
    ["indeterminate", ".github/workflows", "workflow shape cannot be evaluated safely"],
  }
}

test_duplicate_findings_retain_count_and_paths if {
  findings := policy.deny with input as data.fixtures.duplicate_pr_coverage
  count(findings) == 2
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow lacks ratcheting coverage generation"],
    ["noncompliant", ".github/workflows/other-ci.yml", "pull-request workflow lacks ratcheting coverage generation"],
  }
}

test_environment_prefixed_pr_cli_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.pr_shell_environment_prefix
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow invokes CodeScene"],
  }
}

test_environment_prefixed_main_cli_upload_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.main_shell_environment_prefix
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.1.if"],
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.1.run"],
  }
}

# --------------------------------------------------------------------------
# Clause 1: a pull-request lane ratchets and keeps its report local.
# --------------------------------------------------------------------------

test_pr_coverage_omitting_publish_artefact_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause1_publish_artefact_omitted
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request coverage does not set publish-artefact false"],
  }
}

test_pr_coverage_publishing_its_artefact_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause1_publish_artefact_true
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request coverage does not set publish-artefact false"],
  }
}

test_pr_coverage_with_local_artefact_is_compliant if {
  findings := policy.deny with input as data.fixtures.clause1_publish_artefact_false
  count(findings) == 0
}

# A YAML 1.1 loader resolves the unquoted `on:` key to the boolean True, which
# JSON renders as "true". Reading only the string key would classify both
# workflows below as triggerless, and every trigger-derived clause would then
# range over an empty set.
test_boolean_trigger_key_compliant_repository_has_no_findings if {
  findings := policy.deny with input as data.fixtures.clause1_boolean_trigger_key_compliant
  count(findings) == 0
}

test_boolean_trigger_key_pull_request_codescene_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause1_boolean_trigger_key_pr_codescene
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request workflow invokes CodeScene"],
  }
}

# --------------------------------------------------------------------------
# Clause 2: the single publisher runs under a queueing concurrency block, and
# the token is named only in the credential-check step and the upload's
# access-token input. The guards on the upload step and the `codescene`
# environment are no longer audited (rule 0.4.0).
# --------------------------------------------------------------------------

test_publisher_cancelling_in_progress_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause2_publisher_cancels_in_progress
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "main coverage publisher cancels in progress rather than queueing"],
  }
}

test_publisher_cancelling_by_expression_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause2_publisher_cancels_by_expression
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "main coverage publisher cancels in progress rather than queueing"],
  }
}

test_publisher_without_cancel_key_is_compliant if {
  findings := policy.deny with input as data.fixtures.clause2_publisher_without_cancel_key_is_compliant
  count(findings) == 0
}

test_publisher_without_concurrency_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause2_publisher_without_concurrency
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "main coverage publisher has no concurrency block"],
  }
}

test_two_main_publishers_are_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause2_two_publishers
  profile(findings) == {
    ["noncompliant", ".github/workflows", "more than one main-only workflow uploads CodeScene coverage: .github/workflows/coverage-main.yml, .github/workflows/coverage-publish.yml"],
  }
}

# --------------------------------------------------------------------------
# Clause 3: the installer digest the uploader stopped reading is gone.
# --------------------------------------------------------------------------

test_installer_checksum_input_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause3_installer_checksum_input
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "workflow passes the removed installer-checksum input"],
  }
}

test_digest_refresher_workflow_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause3_digest_refresher_workflow
  profile(findings) == {
    ["noncompliant", ".github/workflows/get-codescene-sha.yml", "workflow refreshes the CodeScene installer digest"],
  }
}

# --------------------------------------------------------------------------
# Clause 4: generate-coverage keys the ratchet baseline by `runner.os` and
# saves it only on a push to main, so a platform that ratchets on pull
# requests needs that platform on the trunk push or it never has a baseline.
# --------------------------------------------------------------------------

test_windows_pr_ratchet_without_trunk_lane_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause4_windows_pr_without_trunk_lane
  profile(findings) == {
    ["noncompliant", ".github/workflows", "pull requests ratchet coverage on Windows with no Windows lane on the trunk push"],
  }
}

test_windows_pr_ratchet_with_trunk_lane_is_compliant if {
  findings := policy.deny with input as data.fixtures.clause4_windows_pr_with_trunk_lane
  count(findings) == 0
}

test_macos_pr_ratchet_without_trunk_lane_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.clause4_macos_pr_without_trunk_lane
  profile(findings) == {
    ["noncompliant", ".github/workflows", "pull requests ratchet coverage on macOS with no macOS lane on the trunk push"],
  }
}

test_unclassified_runner_label_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.clause4_unclassified_runner_label
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "coverage job coverage has no recognized runner platform"],
  }
}

test_ubicloud_labels_are_one_linux_platform if {
  findings := policy.deny with input as data.fixtures.clause4_ubicloud_label_is_linux
  count(findings) == 0
}

# A repository that generates no coverage anywhere has nothing for a main
# publisher to publish, so it is not a CV-005 subject.
test_repository_without_a_coverage_lane_is_not_a_subject if {
  findings := policy.deny with input as data.fixtures.no_coverage_lane
  count(findings) == 0
}

# The uploader defaults `mode` to "upload". A publisher that omits the input
# uploads, and is the wiring the estate's reference repositories use; reading
# the spelling rather than the effective value would report correct wiring as
# broken and teach people to edit a working workflow to satisfy the audit.
test_publisher_omitting_the_upload_mode_is_compliant if {
  findings := policy.deny with input as data.fixtures.clause2_upload_mode_defaulted
  count(findings) == 0
}

test_a_main_only_check_step_is_not_a_publisher if {
  findings := policy.deny with input as data.fixtures.clause2_check_mode_is_not_a_publisher
  profile(findings) == {
    ["noncompliant", ".github/workflows", "no main-only workflow writes the ratchet baseline and explicitly uploads CodeScene coverage"],
  }
}

test_a_reusable_job_is_reported_beside_a_visible_job if {
  findings := policy.deny with input as data.fixtures.reusable_job_beside_a_visible_job
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "job windows delegates to a reusable workflow this audit cannot read"],
  }
}

# The clause that matters: a delegated job must not hide its neighbour. This
# is the reference wiring's shape, and treating the whole document as
# unreadable made the rule silent about a lane it could see perfectly well.
test_a_reusable_job_does_not_hide_its_neighbour if {
  findings := policy.deny with input as data.fixtures.reusable_job_does_not_hide_its_neighbour
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "job windows delegates to a reusable workflow this audit cannot read"],
    ["noncompliant", ".github/workflows/ci.yml", "pull-request coverage does not set publish-artefact false"],
  }
}

# A runner label written as an expression is classified only when every
# literal it can select agrees on a platform. The estate's fork fallback
# chooses between two Linux labels, so it does.
test_a_fork_fallback_between_two_linux_labels_classifies if {
  findings := policy.deny with input as data.fixtures.clause4_fork_fallback_expression_agrees
  count(findings) == 0
}

# A comparison operand such as `'dependabot[bot]'` is not a runner: only the
# literals in value position are candidates, and here both are Linux.
test_a_fork_fallback_with_a_comparison_literal_classifies if {
  findings := policy.deny with input as data.fixtures.clause4_fork_fallback_with_comparison_literal_agrees
  count(findings) == 0
}

# A quoted literal that is only a comparison operand leaves no candidate
# runner, so the platform stays unresolved rather than guessed.
test_a_comparison_literal_alone_is_not_a_runner if {
  findings := policy.deny with input as data.fixtures.clause4_comparison_literal_alone_is_no_runner
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "coverage job coverage has no recognized runner platform"],
  }
}

# A matrix reference names no literal at all.
test_a_matrix_runner_is_unresolved if {
  findings := policy.deny with input as data.fixtures.clause4_matrix_runner_is_unresolved
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "coverage job coverage has no recognized runner platform"],
  }
}

# A bare `||` fallback names a variable the repository does not control: the
# variable may select any runner, so the literal default concludes nothing.
test_a_variable_with_a_linux_default_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.clause4_variable_with_linux_default_is_indeterminate
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "coverage job coverage has no recognized runner platform"],
  }
}

test_an_expression_whose_arms_disagree_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.clause4_expression_arms_disagree
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "coverage job coverage has no recognized runner platform"],
  }
}

test_an_expression_naming_an_unknown_label_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.clause4_expression_names_an_unknown_label
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "coverage job coverage has no recognized runner platform"],
  }
}

# --------------------------------------------------------------------------
# The envelope guard. A document of another shape is indeterminate: nothing
# about the repository has been read, so nothing about it can be asserted.
# --------------------------------------------------------------------------

test_a_future_schema_version_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.envelope_wrong_schema_version
  profile(findings) == {
    ["indeterminate", ".github/workflows", "workflow envelope has an unknown shape"],
  }
}

test_a_missing_schema_version_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.envelope_without_schema_version
  profile(findings) == {
    ["indeterminate", ".github/workflows", "workflow envelope has an unknown shape"],
  }
}

test_another_packages_envelope_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.envelope_wrong_kind
  profile(findings) == {
    ["indeterminate", ".github/workflows", "workflow envelope has an unknown shape"],
  }
}

test_a_non_array_workflows_field_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.envelope_workflows_not_an_array
  profile(findings) == {
    ["indeterminate", ".github/workflows", "workflow envelope has an unknown shape"],
  }
}

# The retired shape: the upload binds the token in its env and guards on it.
test_token_in_step_env_is_stray if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage/steps/2/env", "value": {"CS_ACCESS_TOKEN": "${{ secrets.CS_ACCESS_TOKEN }}"}},
    {"op": "replace", "path": "/workflows/1/parsed/jobs/coverage/steps/2/if", "value": "env.CS_ACCESS_TOKEN != '' && github.ref == 'refs/heads/main'"},
    {"op": "replace", "path": "/workflows/1/parsed/jobs/coverage/steps/2/with/access-token", "value": "${{ env.CS_ACCESS_TOKEN }}"},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.2.env.CS_ACCESS_TOKEN"],
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.2.if"],
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.2.with.access-token"],
  }
}

# A job-level binding reaches every step in the job, the checked-out code's included.
test_token_in_job_env_is_stray if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage/env", "value": {"TOKEN": "${{ secrets.CS_ACCESS_TOKEN }}"}},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.env.TOKEN"],
  }
}

# A workflow-level binding reaches every job.
test_token_in_workflow_env_is_stray if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/env", "value": {"CS_ACCESS_TOKEN": "${{ secrets.CS_ACCESS_TOKEN }}"}},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at env.CS_ACCESS_TOKEN"],
  }
}

# A run body interpolating the secret puts it in a shell process.
test_token_in_another_run_is_stray if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage/steps/0", "value": {"run": "curl -H 'token: ${{ secrets.CS_ACCESS_TOKEN }}' https://example.invalid"}},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.0.run"],
  }
}

# Another action's input hands the secret across an unapproved boundary.
test_token_in_another_action_input_is_stray if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage/steps/0", "value": {"uses": "example/action@v1", "with": {"token": "${{ secrets.CS_ACCESS_TOKEN }}"}}},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.0.with.token"],
  }
}

# Expression contexts are case-insensitive, so the search is too.
test_lower_case_token_reference_is_stray if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage/steps/0", "value": {"run": "echo ${{ secrets.cs_access_token }}"}},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.0.run"],
  }
}

# A skipped check leaves the upload skipping forever, and its command is then unsanctioned.
test_check_step_with_a_condition_is_not_sanctioned if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage/steps/1/if", "value": "github.actor != 'x'"},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.1.run"],
  }
}

# The check step binds nothing; an env on it is refused with the token or without.
test_check_step_with_env_is_not_sanctioned if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage/steps/1/env", "value": {"UNRELATED": "1"}},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.1.run"],
  }
}

# The upload's condition reads the check's output, not the token.
test_token_in_the_upload_condition_is_stray if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "replace", "path": "/workflows/1/parsed/jobs/coverage/steps/2/if", "value": "steps.codescene-token.outputs.available == 'true' && secrets.CS_ACCESS_TOKEN != '' && github.ref == 'refs/heads/main'"},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.2.if"],
  }
}

# The clause is about the token, not about env blocks in general.
test_unrelated_env_is_not_a_finding if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage/env", "value": {"RUST_LOG": "debug"}},
  ])
  findings := policy.deny with input as fixture
  count(findings) == 0
}

# A variable named for the token is a reference even when bound from another
# secret: the key is read as well as the value.
test_token_named_variable_is_stray if {
  fixture := json.patch(data.fixtures.clause2_direct_token_step_output_guard, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage/steps/0/env", "value": {"CS_ACCESS_TOKEN": "${{ secrets.OTHER }}"}},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage.steps.0.env.CS_ACCESS_TOKEN"],
  }
}

# A step that omits `mode` still uploads, so the token clause holds it too.
test_defaulted_mode_upload_with_token_in_job_env_is_stray if {
  fixture := json.patch(data.fixtures.clause2_upload_mode_defaulted, [
    {"op": "add", "path": "/workflows/1/parsed/jobs/coverage-upload/env", "value": {"CS_ACCESS_TOKEN": "${{ secrets.CS_ACCESS_TOKEN }}"}},
  ])
  findings := policy.deny with input as fixture
  profile(findings) == {
    ["noncompliant", ".github/workflows/coverage-main.yml", "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at jobs.coverage-upload.env.CS_ACCESS_TOKEN"],
  }
}

# --------------------------------------------------------------------------
# Local reusable workflows: a call to `./.github/workflows/<file>` is read as
# the callee's jobs under the caller's triggers.
# --------------------------------------------------------------------------

test_a_local_call_to_a_clean_callee_adds_no_finding if {
  findings := policy.deny with input as data.fixtures.local_call_resolves_to_a_clean_callee
  count(findings) == 0
}

# The callee's coverage step is judged as the caller's own, so a pull-request
# lane that hides its coverage behind a local call cannot publish its report
# unnoticed. The finding names the caller, which is the document that runs.
test_a_local_callee_is_judged_under_the_callers_triggers if {
  findings := policy.deny with input as data.fixtures.local_call_resolves_to_a_leaking_callee
  profile(findings) == {
    ["noncompliant", ".github/workflows/ci.yml", "pull-request coverage does not set publish-artefact false"],
  }
}

test_a_local_call_to_a_missing_file_stays_indeterminate if {
  findings := policy.deny with input as data.fixtures.local_call_to_a_missing_file
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "job call delegates to a reusable workflow this audit cannot read"],
  }
}

# A chain that calls itself never resolves within the depth limit.
test_a_local_call_that_loops_stays_indeterminate if {
  findings := policy.deny with input as data.fixtures.local_call_that_loops
  count(findings) > 0
  every finding in findings {
    finding.verdict == "indeterminate"
  }
}

test_an_external_call_stays_indeterminate if {
  findings := policy.deny with input as data.fixtures.external_call_stays_unresolved
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "job call delegates to a reusable workflow this audit cannot read"],
  }
}

# --------------------------------------------------------------------------
# Named exemptions: a workflow that tests the CodeScene actions themselves.
# --------------------------------------------------------------------------

named(fixture, repository) := json.patch(fixture, [
  {"op": "replace", "path": "/repository/name", "value": repository},
])

exempting(path) := {"exemptions": [{
  "repository": "leynos/shared-actions",
  "path": path,
  "rationale": "tests of the CodeScene actions themselves",
  "review_trigger": "the uploader gains a hosted test project",
}]}

test_an_exempt_pull_request_workflow_may_invoke_codescene if {
  fixture := named(data.fixtures.pr_check, "leynos/shared-actions")
  findings := policy.deny with input as fixture with data.parameters as exempting(".github/workflows/ci.yml")
  not "pull-request workflow invokes CodeScene" in {f.msg | some f in findings}
}

test_an_exempt_dispatch_workflow_may_be_off_main if {
  fixture := named(data.fixtures.main_dispatch_extra_trigger, "leynos/shared-actions")
  findings := policy.deny with input as fixture with data.parameters as exempting(".github/workflows/coverage-main.yml")
  not "CodeScene publication is not restricted to a main-only workflow" in {f.msg | some f in findings}
}

test_an_exemption_names_the_repository if {
  fixture := named(data.fixtures.pr_check, "leynos/other")
  findings := policy.deny with input as fixture with data.parameters as exempting(".github/workflows/ci.yml")
  "pull-request workflow invokes CodeScene" in {f.msg | some f in findings}
}

test_an_exemption_names_the_exact_workflow if {
  fixture := named(data.fixtures.pr_check, "leynos/shared-actions")
  findings := policy.deny with input as fixture with data.parameters as exempting(".github/workflows/other.yml")
  "pull-request workflow invokes CodeScene" in {f.msg | some f in findings}
}

test_an_exemption_without_a_review_trigger_suppresses_nothing if {
  fixture := named(data.fixtures.pr_check, "leynos/shared-actions")
  blank := {"exemptions": [{
    "repository": "leynos/shared-actions",
    "path": ".github/workflows/ci.yml",
    "rationale": "tests of the CodeScene actions themselves",
    "review_trigger": " ",
  }]}
  findings := policy.deny with input as fixture with data.parameters as blank
  "pull-request workflow invokes CodeScene" in {f.msg | some f in findings}
}

# The exemption covers the two clauses that keep CodeScene calls off
# pull-request CI and in a main-only workflow, and nothing else: the token
# stays audited.
test_an_exemption_does_not_cover_the_token_clause if {
  fixture := named(data.fixtures.main_shell_upload, "leynos/shared-actions")
  findings := policy.deny with input as fixture with data.parameters as exempting(".github/workflows/coverage-main.yml")
  some f in findings
  contains(f.msg, "names CS_ACCESS_TOKEN outside")
}

# A pull-request `run` body that names the token receives it as surely as an
# `env` binding does (https://github.com/leynos/concordat/issues/438).
test_a_pull_request_run_body_naming_the_token_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.pr_token_in_a_run_body
  "pull-request workflow receives CS_ACCESS_TOKEN" in {f.msg | some f in findings}
}

# GitHub reads secret names without regard to case, so a lower-case reference
# in a pull-request run body receives the token just the same.
test_a_lower_case_token_in_a_pull_request_run_body_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.pr_lower_case_token_in_a_run_body
  "pull-request workflow receives CS_ACCESS_TOKEN" in {f.msg | some f in findings}
}

# --------------------------------------------------------------------------
# Matrix-switched runners: the platform that must also run on the trunk is the
# one the ratcheting legs name.
# --------------------------------------------------------------------------

# The ratchet runs only on the Linux leg, whose runner is a fork fallback
# between two Linux labels written with matrix references; the Windows leg
# does not ratchet, so it owes the trunk nothing.
test_the_ratcheting_leg_decides_the_matrix_platform if {
  findings := policy.deny with input as data.fixtures.pr_matrix_runner_follows_the_ratcheting_leg
  count(findings) == 0
}

# Without a switch every leg ratchets, so the trunk owes each platform.
test_unswitched_mixed_matrix_platforms_each_need_a_trunk_lane if {
  findings := policy.deny with input as data.fixtures.pr_matrix_runner_mixed_platforms_unswitched
  profile(findings) == {windows_without_trunk}
}

# A reference no leg defines names no runner, so it is not guessed.
test_a_matrix_reference_no_leg_defines_stays_indeterminate if {
  findings := policy.deny with input as data.fixtures.pr_matrix_runner_key_missing_from_legs
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "coverage job coverage has no recognized runner platform"],
  }
}

# A leg whose runner cannot be resolved is not discarded: the job's platform
# stays undecided although the other leg names Linux.
test_an_unresolvable_ratcheting_leg_keeps_the_platform_indeterminate if {
  findings := policy.deny with input as data.fixtures.pr_matrix_leg_value_is_unresolvable
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "coverage job coverage has no recognized runner platform"],
  }
}

# Only an `include`-only matrix is read; an axis would need GitHub's full
# expansion, so it is not guessed.
test_a_matrix_axis_is_left_unresolved if {
  findings := policy.deny with input as data.fixtures.pr_matrix_axis_is_not_expanded
  profile(findings) == {
    ["indeterminate", ".github/workflows/ci.yml", "coverage job coverage has no recognized runner platform"],
  }
}

# Two steps with complementary switches ratchet on every leg between them.
test_complementary_switches_cover_every_leg if {
  findings := policy.deny with input as data.fixtures.pr_matrix_complementary_switches_cover_every_leg
  count(findings) == 0
}

# A main publisher whose ratchet is switched by the matrix still writes the
# baseline pull requests compare against.
test_a_matrix_switched_main_publisher_is_recognized if {
  findings := policy.deny with input as data.fixtures.main_publisher_ratchet_switched_by_the_matrix
  count(findings) == 0
}

# Each fixture goes through the same expansion as a real local call.
call_job(name) := {"uses": sprintf("./.github/workflows/%s.yml", [name])}

flow(name, job) := {
  "path": sprintf(".github/workflows/%s.yml", [name]),
  "parsed": {"on": "workflow_call", "jobs": {"run": job}},
}

root_call(job) := {"path": ".github/workflows/ci.yml", "parsed": {"on": "pull_request", "jobs": {"ci": job}}}

test_fourth_call_is_not_expanded if {
  chain := [root_call(call_job("a")), flow("a", call_job("b")), flow("b", call_job("c")), flow("c", call_job("d")), flow("d", {"steps": []})]
  expanded := policy.workflows with input as {"workflows": chain}
  count(policy.reusable_jobs(expanded[0])) == 1
}

test_forwarded_secret_survives_the_second_call if {
  forwarded := object.union(call_job("a"), {"secrets": {"renamed": "${{ secrets.CS_ACCESS_TOKEN }}"}})
  chain := [root_call(forwarded), flow("a", call_job("b")), flow("b", {"steps": []})]
  expanded := policy.workflows with input as {"workflows": chain}
  policy.workflow_exposes_token(expanded[0])
}

test_called_workflow_environment_is_checked_under_the_caller if {
  callee := object.union(flow("a", {"steps": []}), {"parsed": {"env": {"renamed": "${{ secrets.CS_ACCESS_TOKEN }}"}}})
  expanded := policy.workflows with input as {"workflows": [root_call(call_job("a")), callee]}
  count(expanded) == 1
  policy.workflow_exposes_token(expanded[0])
}

test_codescene_check_alone_does_not_require_a_baseline if {
  single := root_call({"steps": [{"uses": "upload-codescene-coverage", "with": {"mode": "check"}}]})
  policy.has_codescene_step(single)
  not policy.repository_has_coverage_lane with input as {"workflows": [single]}
}

test_disabled_matrix_baseline_is_not_compared if {
  job := data.fixtures.pr_matrix_ratchet_with_no_true_leg.workflows[0].parsed.jobs.coverage
  not policy.ratchet_candidate_step(job.steps[0], job)
}

test_an_axis_does_not_turn_a_raw_include_into_a_proven_leg if {
  job := data.fixtures.pr_matrix_ratchet_with_a_true_leg.workflows[0].parsed.jobs.coverage
  policy.job_has_ratcheting_coverage(job)
  not policy.job_has_ratcheting_coverage(object.union(job, {"strategy": {"matrix": {"os": ["linux"]}}}))
}

test_sanctioned_input_folds_the_secret_name if {
  policy.passes_token_secret({"with": {"access-token": "${{ secrets.cs_access_token }}"}})
}

test_sanctioned_check_folds_the_secret_name if {
  policy.token_check_step({"id": "check", "run": "echo ${{ secrets.cs_access_token != '' }}"})
}

# --------------------------------------------------------------------------
# Issue 542: four shapes the rule misread, each beside the violation that must
# still be caught.
# https://github.com/leynos/concordat/issues/542
# --------------------------------------------------------------------------

unrecognized_runner(job) := [
  "indeterminate",
  ".github/workflows/ci.yml",
  sprintf("coverage job %s has no recognized runner platform", [job]),
]

windows_without_trunk := [
  "noncompliant",
  ".github/workflows",
  "pull requests ratchet coverage on Windows with no Windows lane on the trunk push",
]

test_a_compared_matrix_value_does_not_select_a_runner if {
  findings := policy.deny with input as data.fixtures.pr_runner_condition_compares_a_matrix_value
  count(findings) == 0
}

test_disagreeing_runner_arms_stay_indeterminate if {
  findings := policy.deny with input as data.fixtures.pr_runner_condition_arms_disagree
  profile(findings) == {unrecognized_runner("build-test")}
}

test_matrix_legs_may_span_platforms_the_trunk_also_runs if {
  findings := policy.deny with input as data.fixtures.pr_matrix_legs_span_two_platforms_both_on_the_trunk
  count(findings) == 0
}

test_a_ratcheting_leg_platform_missing_on_the_trunk_is_noncompliant if {
  findings := policy.deny with input as data.fixtures.pr_matrix_legs_span_two_platforms_one_off_the_trunk
  profile(findings) == {windows_without_trunk}
}

test_a_leg_the_coverage_step_excludes_owes_no_trunk_lane if {
  findings := policy.deny with input as data.fixtures.pr_coverage_step_excluded_from_the_windows_leg
  count(findings) == 0
}

test_a_leg_the_coverage_step_runs_on_owes_a_trunk_lane if {
  findings := policy.deny with input as data.fixtures.pr_coverage_step_runs_on_the_windows_leg
  profile(findings) == {windows_without_trunk}
}

# Only a plain conjunction can prove a step skips a leg.
test_a_condition_with_an_or_excludes_no_leg if {
  findings := policy.deny with input as data.fixtures.pr_coverage_step_condition_with_an_or
  profile(findings) == {windows_without_trunk}
}

# A leg that does not set the key compares as null, which GitHub coerces.
test_a_condition_on_an_unset_leg_key_excludes_no_leg if {
  findings := policy.deny with input as data.fixtures.pr_coverage_step_condition_on_an_unset_leg_key
  profile(findings) == {windows_without_trunk}
}

# Legs may differ only where the leg value alone is the runner.
test_platforms_may_not_differ_inside_a_larger_runner_expression if {
  findings := policy.deny with input as data.fixtures.pr_matrix_runner_inside_a_larger_expression
  profile(findings) == {unrecognized_runner("build-test")}
}

test_installing_the_cli_on_a_pull_request_is_not_contact if {
  findings := policy.deny with input as data.fixtures.pr_installs_codescene_cli
  count(findings) == 0
}

test_installing_the_cli_off_main_is_not_publication if {
  findings := policy.deny with input as data.fixtures.dispatch_installs_codescene_cli
  count(findings) == 0
}

test_uploading_on_a_pull_request_is_still_contact if {
  findings := policy.deny with input as data.fixtures.pr_uploads_from_the_side
  profile(findings) == {["noncompliant", ".github/workflows/side.yml", "pull-request workflow invokes CodeScene"]}
}

test_an_install_step_must_not_receive_the_token if {
  findings := policy.deny with input as data.fixtures.pr_installs_codescene_cli_with_token
  profile(findings) == {["noncompliant", ".github/workflows/side.yml", "pull-request workflow receives CS_ACCESS_TOKEN"]}
}

test_an_install_step_must_not_be_passed_an_access_token if {
  findings := policy.deny with input as data.fixtures.pr_installs_codescene_cli_with_token_input
  profile(findings) == {["noncompliant", ".github/workflows/side.yml", "pull-request workflow receives CS_ACCESS_TOKEN"]}
}

stray_in_check_step := ["noncompliant", ".github/workflows/coverage-main.yml", concat("", [
  "CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command ",
  "and the upload's access-token input, at jobs.coverage-upload.steps.1.run",
])]

test_a_check_step_may_log_after_comparing_the_token if {
  findings := policy.deny with input as data.fixtures.check_step_logs_after_comparing
  count(findings) == 0
}

test_a_check_step_may_not_interpolate_the_token if {
  findings := policy.deny with input as data.fixtures.check_step_interpolates_the_token
  profile(findings) == {stray_in_check_step}
}

test_a_check_step_may_not_read_the_token_from_the_shell if {
  findings := policy.deny with input as data.fixtures.check_step_reads_a_shell_variable
  profile(findings) == {stray_in_check_step}
}

test_a_check_step_may_not_format_the_token if {
  findings := policy.deny with input as data.fixtures.check_step_formats_the_token
  profile(findings) == {stray_in_check_step}
}

test_a_check_step_may_not_compare_the_token_with_a_value if {
  findings := policy.deny with input as data.fixtures.check_step_compares_with_a_value
  profile(findings) == {stray_in_check_step}
}

# A matrix with an axis beside its `include` entries is not expanded here, so a
# ratchet it switches is unresolved: neither proven nor absent.
matrix_switched(input_document, workflow) := json.patch(input_document, [
  {
    "op": "add",
    "path": sprintf("/workflows/%d/parsed/jobs/coverage/strategy", [workflow]),
    "value": {"matrix": {"os": ["ubuntu-latest"], "include": [{"ratchet": true}]}},
  },
  {
    "op": "add",
    "path": sprintf("/workflows/%d/parsed/jobs/coverage/steps/0/with/with-ratchet", [workflow]),
    "value": "${{ matrix.ratchet }}",
  },
])

unresolved_at(path) := [
  "indeterminate", path,
  "coverage job coverage has a matrix-switched ratchet this audit cannot resolve",
]

test_an_unresolved_pull_request_ratchet_is_not_reported_as_missing if {
  findings := policy.deny with input as matrix_switched(data.fixtures.compliant, 0)
  profile(findings) == {unresolved_at(".github/workflows/ci.yml")}
}

# The same holds on the trunk: nothing may claim the baseline writer or the
# platform lane is absent when it only cannot be resolved.
test_an_unresolved_main_ratchet_is_not_reported_as_missing if {
  findings := policy.deny with input as matrix_switched(data.fixtures.compliant, 1)
  profile(findings) == {unresolved_at(".github/workflows/coverage-main.yaml")}
}

test_an_unresolved_ratchet_on_both_sides_is_only_indeterminate if {
  document := matrix_switched(matrix_switched(data.fixtures.compliant, 0), 1)
  findings := policy.deny with input as document
  profile(findings) == {
    unresolved_at(".github/workflows/ci.yml"),
    unresolved_at(".github/workflows/coverage-main.yaml"),
  }
}

# A proven ratchet beside an unresolved one does not prove the second step's
# baseline, so a pull request compared against it is not clean.
test_a_baseline_only_an_unresolved_step_writes_is_indeterminate if {
  document := json.patch(data.fixtures.compliant, [
    {
      "op": "add",
      "path": "/workflows/0/parsed/jobs/coverage/steps/0/with/baseline-rust-file",
      "value": "other.rust",
    },
    {
      "op": "add",
      "path": "/workflows/1/parsed/jobs/coverage/strategy",
      "value": {"matrix": {"os": ["ubuntu-latest"], "include": [{"ratchet": true}]}},
    },
    {
      "op": "add",
      "path": "/workflows/1/parsed/jobs/coverage/steps/1",
      "value": {
        "uses": "leynos/shared-actions/.github/actions/generate-coverage@pin",
        "with": {"with-ratchet": "${{ matrix.ratchet }}", "baseline-rust-file": "other.rust"},
      },
    },
  ])
  findings := policy.deny with input as document
  profile(findings) == {unresolved_at(".github/workflows/coverage-main.yaml")}
}

# A second main uploader whose ratchet is unresolved may be the one that
# writes the pull request's baseline, so no match is not yet proven.
test_an_unresolved_uploader_may_match_beside_a_proven_publisher if {
  switched := matrix_switched(data.fixtures.compliant, 1)
  other := json.patch(switched.workflows[1], [
    {"op": "add", "path": "/path", "value": ".github/workflows/coverage-other.yml"},
    {"op": "add", "path": "/parsed/jobs/coverage/steps/0/with/baseline-rust-file", "value": "other.rust"},
  ])
  document := json.patch(data.fixtures.compliant, [
    {"op": "add", "path": "/workflows/0/parsed/jobs/coverage/steps/0/with/baseline-rust-file", "value": "other.rust"},
    {"op": "add", "path": "/workflows/-", "value": other},
  ])
  findings := policy.deny with input as document
  profile(findings) == {unresolved_at(".github/workflows/coverage-other.yml")}
}

# The other shells the step may run in expand a variable their own way.
test_a_check_step_may_not_read_the_token_in_any_shell if {
  expansions := ["$env:CS_ACCESS_TOKEN", "${env:CS_ACCESS_TOKEN}", "%CS_ACCESS_TOKEN%", "!CS_ACCESS_TOKEN!", "%cs_access_token:~0,4%"]
  accepted := [expansion |
    some expansion in expansions
    policy.token_check_step({"id": "check", "run": sprintf("echo ${{ secrets.CS_ACCESS_TOKEN != '' }} %s", [expansion])})
  ]
  accepted == []
}

test_a_check_step_may_not_hide_the_token_behind_quoted_braces if {
  run := "echo ${{ secrets.CS_ACCESS_TOKEN != '' }}\necho ${{ format('}}{0}', secrets.CS_ACCESS_TOKEN) }}"
  not policy.token_check_step({"id": "check", "run": run})
}

# `&&` inside a quoted literal joins no terms.
test_a_quoted_conjunction_proves_no_skip if {
  step := {"if": "matrix.note == 'x&&matrix.smoke==false&&y'"}
  not policy.step_skips_leg(step, {"note": "x&&matrix.smoke==false&&y", "smoke": true})
  policy.step_skips_leg({"if": "matrix.smoke == false && github.ref == 'a&&b'"}, {"smoke": true})
}

# A matrix that expands and skips every leg ratchets on no platform, which is
# an answer rather than an unrecognized runner.
test_a_coverage_step_skipped_on_every_leg_owes_no_platform if {
  document := json.patch(data.fixtures.compliant, [
    {"op": "replace", "path": "/workflows/0/parsed/jobs/coverage/runs-on", "value": "${{ matrix.os }}"},
    {
      "op": "add",
      "path": "/workflows/0/parsed/jobs/coverage/strategy",
      "value": {"matrix": {"include": [{"os": "ubuntu-latest", "enabled": false}]}},
    },
    {"op": "add", "path": "/workflows/0/parsed/jobs/coverage/steps/0/if", "value": "matrix.enabled == true"},
  ])
  findings := policy.deny with input as document
  count(findings) == 0
}

# A leg's fallback literal does not say what a bare variable arm selects.
test_a_leg_with_a_bare_variable_arm_stays_indeterminate if {
  document := json.patch(data.fixtures.compliant, [
    {"op": "replace", "path": "/workflows/0/parsed/jobs/coverage/runs-on", "value": "${{ matrix.os }}"},
    {
      "op": "add",
      "path": "/workflows/0/parsed/jobs/coverage/strategy",
      "value": {"matrix": {"include": [{"os": "${{ vars.RUNNER || 'ubuntu-latest' }}"}]}},
    },
  ])
  findings := policy.deny with input as document
  profile(findings) == {unrecognized_runner("coverage")}
}

test_a_ratchet_skipped_on_every_leg_does_not_cover_a_step_that_runs if {
  document := json.patch(data.fixtures.compliant, [
    {
      "op": "add",
      "path": "/workflows/0/parsed/jobs/coverage/strategy",
      "value": {"matrix": {"include": [{"enabled": false}]}},
    },
    {"op": "add", "path": "/workflows/0/parsed/jobs/coverage/steps/0/if", "value": "matrix.enabled == true"},
    {
      "op": "add",
      "path": "/workflows/0/parsed/jobs/coverage/steps/1",
      "value": {
        "uses": "leynos/shared-actions/.github/actions/generate-coverage@pin",
        "with": {"publish-artefact": "false"},
      },
    },
  ])
  findings := policy.deny with input as document
  profile(findings) == {["noncompliant", ".github/workflows/ci.yml", "pull-request workflow lacks ratcheting coverage generation"]}
}

# A trunk job whose runner is known cannot stand in for another platform, even
# while its ratchet is unresolved. It still reports its own finding.
test_an_unresolved_linux_trunk_job_does_not_cover_windows if {
  windows := json.patch(data.fixtures.compliant, [
    {"op": "replace", "path": "/workflows/0/parsed/jobs/coverage/runs-on", "value": "windows-latest"},
  ])
  findings := policy.deny with input as matrix_switched(windows, 1)
  profile(findings) == {windows_without_trunk, unresolved_at(".github/workflows/coverage-main.yaml")}
}

test_an_unresolved_trunk_job_on_an_unknown_runner_may_cover_any_platform if {
  windows := json.patch(data.fixtures.compliant, [
    {"op": "replace", "path": "/workflows/0/parsed/jobs/coverage/runs-on", "value": "windows-latest"},
  ])
  document := json.patch(matrix_switched(windows, 1), [
    {"op": "replace", "path": "/workflows/1/parsed/jobs/coverage/runs-on", "value": "${{ matrix.os }}"},
  ])
  findings := policy.deny with input as document
  profile(findings) == {unresolved_at(".github/workflows/coverage-main.yaml")}
}
