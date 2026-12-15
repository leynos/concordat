# Fixture tests for yaml-lint-baseline (YL-001 to YL-005).
package canon.lint_rules.yaml_lint_baseline_test

import rego.v1

import data.canon.lint_rules.yaml_lint_baseline as policy

profile(findings) := {
  [finding.rule_id, finding.verdict, finding.path, finding.line, finding.msg] | some finding in findings
}

# A decoding failure carries the parser's own message, which is not the policy's to pin.
kinds(findings) := {
  [finding.rule_id, finding.verdict, finding.path] | some finding in findings
}

# `$$(mktemp)` is shell text; no finding may report it as a Make variable.
mentions_mktemp(findings) if {
  some finding in findings
  contains(finding.msg, "mktemp")
}

# Labels must be a list.
test_actionlint_labels_not_list if {
  findings := policy.deny with input as data.fixtures.actionlint_labels_not_list
  profile(findings) == {
    ["YL-004", "noncompliant", ".github/actionlint.yaml", 0, ".github/actionlint.yaml must carry `self-hosted-runner.labels` as a list"],
  }
}

# An actionlint configuration that cannot be decoded is indeterminate.
test_actionlint_malformed if {
  findings := policy.deny with input as data.fixtures.actionlint_malformed
  kinds(findings) == {
    ["YL-004", "indeterminate", ".github/actionlint.yaml"],
  }
}

# The actionlint configuration must exist.
test_actionlint_missing if {
  findings := policy.deny with input as data.fixtures.actionlint_missing
  profile(findings) == {
    ["YL-004", "noncompliant", ".github/actionlint.yaml", 0, ".github/actionlint.yaml is missing; it must declare the estate's self-hosted runner labels"],
  }
}

# A configuration without the runner section declares no labels.
test_actionlint_no_section if {
  findings := policy.deny with input as data.fixtures.actionlint_no_section
  profile(findings) == {
    ["YL-004", "noncompliant", ".github/actionlint.yaml", 0, ".github/actionlint.yaml must list the runner label \"ubicloud-*\", so actionlint accepts the estate's self-hosted runners"],
  }
}

# The estate's runner label must be declared.
test_actionlint_other_labels if {
  findings := policy.deny with input as data.fixtures.actionlint_other_labels
  profile(findings) == {
    ["YL-004", "noncompliant", ".github/actionlint.yaml", 0, ".github/actionlint.yaml must list the runner label \"ubicloud-*\", so actionlint accepts the estate's self-hosted runners"],
  }
}

# The runner section must be a mapping.
test_actionlint_section_not_mapping if {
  findings := policy.deny with input as data.fixtures.actionlint_section_not_mapping
  profile(findings) == {
    ["YL-004", "noncompliant", ".github/actionlint.yaml", 0, ".github/actionlint.yaml must carry `self-hosted-runner.labels` as a list"],
  }
}

# A recipe that only prints the version lints nothing.
test_actionlint_version if {
  findings := policy.deny with input as data.fixtures.actionlint_version
  profile(findings) == {
    ["YL-002", "noncompliant", "Makefile", 11, "\"lint\"-path recipe runs actionlint only to print information; it lints nothing"],
  }
}

# actionlint also reads `actionlint.yml`.
test_actionlint_yml_spelling if {
  findings := policy.deny with input as data.fixtures.actionlint_yml_spelling
  count(findings) == 0
}

# yamllint reads `.yamllint` before `.yamllint.yml`, so it overrides the governed file.
test_alternate_dotless if {
  findings := policy.deny with input as data.fixtures.alternate_dotless
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint", 0, ".yamllint takes precedence over or duplicates .yamllint.yml; remove it and keep one local configuration"],
  }
}

# An alternate name does not stand in for the governed local file.
test_alternate_only if {
  findings := policy.deny with input as data.fixtures.alternate_only
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint", 0, ".yamllint takes precedence over or duplicates .yamllint.yml; remove it and keep one local configuration"],
    ["YL-003", "noncompliant", ".yamllint.yml", 0, ".yamllint.yml is missing; it must extend .yamllint-estate.yml"],
  }
}

# yamllint reads `.yamllint.yaml` before `.yamllint.yml`, so it overrides the governed file.
test_alternate_yaml if {
  findings := policy.deny with input as data.fixtures.alternate_yaml
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint.yaml", 0, ".yamllint.yaml takes precedence over or duplicates .yamllint.yml; remove it and keep one local configuration"],
  }
}

# A copy that differs from the canonical file is a fork.
test_base_drifted if {
  findings := policy.deny with input as data.fixtures.base_drifted
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint-estate.yml", 0, ".yamllint-estate.yml differs from the canonical estate yamllint base; copy it verbatim"],
  }
}

# The estate base file must be present.
test_base_missing if {
  findings := policy.deny with input as data.fixtures.base_missing
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint-estate.yml", 0, ".yamllint-estate.yml is missing; copy the canonical estate yamllint base verbatim"],
  }
}

# A `&&` chain that ends in `make lint` still runs it.
test_ci_chained if {
  findings := policy.deny with input as data.fixtures.ci_chained
  count(findings) == 0
}

# A comment is not executed.
test_ci_decoy_comment if {
  findings := policy.deny with input as data.fixtures.ci_decoy_comment
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# The same holds for double quotes.
test_ci_decoy_double_quoted if {
  findings := policy.deny with input as data.fixtures.ci_decoy_double_quoted
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# Printing the words is not running the gate.
test_ci_decoy_echo if {
  findings := policy.deny with input as data.fixtures.ci_decoy_echo
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# A separator inside quoted text is data, not a command boundary.
test_ci_decoy_quoted if {
  findings := policy.deny with input as data.fixtures.ci_decoy_quoted
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# A dry run executes no recipe.
test_ci_dry_run if {
  findings := policy.deny with input as data.fixtures.ci_dry_run
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# An environment assignment before `make` is still `make lint`.
test_ci_env_prefix if {
  findings := policy.deny with input as data.fixtures.ci_env_prefix
  count(findings) == 0
}

# Installing shellcheck by hand forks the pinned version.
test_ci_hand_rolled_apt if {
  findings := policy.deny with input as data.fixtures.ci_hand_rolled_apt
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint\" provisions a lint tool by hand (step 2); use leynos/shared-actions/.github/actions/install-yaml-lint"],
  }
}

# Downloading actionlint by hand forks the pinned version.
test_ci_hand_rolled_download if {
  findings := policy.deny with input as data.fixtures.ci_hand_rolled_download
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint\" provisions a lint tool by hand (step 2); use leynos/shared-actions/.github/actions/install-yaml-lint"],
  }
}

# Installing yamllint by hand forks the pinned version.
test_ci_hand_rolled_uv if {
  findings := policy.deny with input as data.fixtures.ci_hand_rolled_uv
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint\" provisions a lint tool by hand (step 2); use leynos/shared-actions/.github/actions/install-yaml-lint"],
  }
}

# An installer after the lint step changes nothing for it.
test_ci_installer_after if {
  findings := policy.deny with input as data.fixtures.ci_installer_after
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint\" runs the lint gate (step 1) without an earlier step using leynos/shared-actions/.github/actions/install-yaml-lint"],
  }
}

# A step that never runs installs nothing.
test_ci_installer_disabled if {
  findings := policy.deny with input as data.fixtures.ci_installer_disabled
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint\" runs the lint gate (step 2) without an earlier step using leynos/shared-actions/.github/actions/install-yaml-lint"],
  }
}

# An installer in another job does not reach this job's PATH.
test_ci_installer_other_job if {
  findings := policy.deny with input as data.fixtures.ci_installer_other_job
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint\" runs the lint gate (step 1) without an earlier step using leynos/shared-actions/.github/actions/install-yaml-lint"],
  }
}

# `continue-on-error` on the job does the same.
test_ci_job_continue_on_error if {
  findings := policy.deny with input as data.fixtures.ci_job_continue_on_error
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# A lint job that never runs is not CI enforcement.
test_ci_lint_disabled if {
  findings := policy.deny with input as data.fixtures.ci_lint_disabled
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# A path-qualified make is still make.
test_ci_make_path if {
  findings := policy.deny with input as data.fixtures.ci_make_path
  count(findings) == 0
}

# A workflow that cannot be decoded is indeterminate beside a clean one.
test_ci_malformed if {
  findings := policy.deny with input as data.fixtures.ci_malformed
  kinds(findings) == {
    ["YL-005", "indeterminate", ".github/workflows/broken.yml"],
  }
}

# A workflow that cannot be decoded leaves the lint lane unproven.
test_ci_malformed_only if {
  findings := policy.deny with input as data.fixtures.ci_malformed_only
  kinds(findings) == {
    ["YL-005", "indeterminate", ".github/workflows/broken.yml"],
  }
}

# A multi-line script runs `make lint` on its own line.
test_ci_multi_line if {
  findings := policy.deny with input as data.fixtures.ci_multi_line
  count(findings) == 0
}

# A lint job with no installer step has no pinned tools.
test_ci_no_installer if {
  findings := policy.deny with input as data.fixtures.ci_no_installer
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint\" runs the lint gate (step 2) without an earlier step using leynos/shared-actions/.github/actions/install-yaml-lint"],
  }
}

# No job runs the lint gate.
test_ci_no_lint if {
  findings := policy.deny with input as data.fixtures.ci_no_lint
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# Other lint-named targets are not the gate.
test_ci_other_lint_targets if {
  findings := policy.deny with input as data.fixtures.ci_other_lint_targets
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# A pipe leaves the gate's status to the last command.
test_ci_piped if {
  findings := policy.deny with input as data.fixtures.ci_piped
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# A redirect after the target does not mask its status.
test_ci_redirected if {
  findings := policy.deny with input as data.fixtures.ci_redirected
  count(findings) == 0
}

# A reusable workflow may run the gate, so absence is not proven.
test_ci_reusable_only if {
  findings := policy.deny with input as data.fixtures.ci_reusable_only
  profile(findings) == {
    ["YL-005", "indeterminate", ".github/workflows", 0, "no workflow provably runs `make lint`; a job calls a reusable workflow that was not inspected"],
  }
}

# `|| true` leaves the exit status unable to fail the job.
test_ci_soft_skip if {
  findings := policy.deny with input as data.fixtures.ci_soft_skip
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# `continue-on-error` turns a failing step into a pass.
test_ci_step_continue_on_error if {
  findings := policy.deny with input as data.fixtures.ci_step_continue_on_error
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows", 0, "no CI job runs `make lint`; the YAML lint gate is not enforced in CI"],
  }
}

# A third-party lint action bypasses the Make gate.
test_ci_third_party_action if {
  findings := policy.deny with input as data.fixtures.ci_third_party_action
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint\" lints through raven-actions/actionlint (step 2); run the Make gate with leynos/shared-actions/.github/actions/install-yaml-lint instead"],
  }
}

# Each lint job needs its own installer.
test_ci_two_jobs if {
  findings := policy.deny with input as data.fixtures.ci_two_jobs
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint-again\" runs the lint gate (step 1) without an earlier step using leynos/shared-actions/.github/actions/install-yaml-lint"],
  }
}

# The installer must be pinned to a full commit SHA.
test_ci_unpinned_installer if {
  findings := policy.deny with input as data.fixtures.ci_unpinned_installer
  profile(findings) == {
    ["YL-005", "noncompliant", ".github/workflows/ci.yml", 0, "job \"lint\" pins leynos/shared-actions/.github/actions/install-yaml-lint to \"v1\"; pin it to a full commit SHA"],
  }
}

# The reference wiring raises no finding.
test_compliant if {
  findings := policy.deny with input as data.fixtures.compliant
  count(findings) == 0
}

# A conditional rule on the lint path cannot be proven.
test_conditional if {
  findings := policy.deny with input as data.fixtures.conditional
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a conditional Make rule; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a conditional Make rule; its recipes cannot be proven"],
  }
}

# `-d` replaces the estate configuration inline.
test_config_data if {
  findings := policy.deny with input as data.fixtures.config_data
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint with -d, which overrides the estate configuration or hides warnings"],
  }
}

# An attached `-d` value replaces the estate configuration inline.
test_config_data_attached if {
  findings := policy.deny with input as data.fixtures.config_data_attached
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint with -drelaxed, which overrides the estate configuration or hides warnings"],
  }
}

# `--config-data=` replaces the estate configuration inline.
test_config_data_long if {
  findings := policy.deny with input as data.fixtures.config_data_long
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint with --config-data=relaxed, which overrides the estate configuration or hides warnings"],
  }
}

# `--config-file=` with another file replaces the estate configuration.
test_config_file_attached if {
  findings := policy.deny with input as data.fixtures.config_file_attached
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint with --config-file=relaxed.yml, which overrides the estate configuration or hides warnings"],
  }
}

# Naming the repository's own configuration file changes nothing.
test_config_file_local if {
  findings := policy.deny with input as data.fixtures.config_file_local
  count(findings) == 0
}

# `-c` with another file replaces the estate configuration.
test_config_file_other if {
  findings := policy.deny with input as data.fixtures.config_file_other
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint with -c relaxed.yml, which overrides the estate configuration or hides warnings"],
  }
}

# An attached `-c` value replaces the estate configuration.
test_config_short_attached if {
  findings := policy.deny with input as data.fixtures.config_short_attached
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint with -crelaxed.yml, which overrides the estate configuration or hides warnings"],
  }
}

# A literal `$(MAKE) target` chain is a proven edge of the lint closure.
test_delegated if {
  findings := policy.deny with input as data.fixtures.delegated
  count(findings) == 0
}

# Report-only Make options (`--no-print-directory`, `-s`) leave the edge proven.
test_delegated_flags if {
  findings := policy.deny with input as data.fixtures.delegated_flags
  count(findings) == 0
}

# An option that can change what the sub-make reads (`-k` here) is not proven.
test_delegated_redirecting_flag if {
  findings := policy.deny with input as data.fixtures.delegated_redirecting_flag
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
  }
}

# Make merges the prerequisites of a target split across plain rules.
test_split_lint if {
  findings := policy.deny with input as data.fixtures.split_lint
  count(findings) == 0
}

# Two rules with recipes for one target: Make keeps the later, so it is unproven.
test_split_lint_two_recipes if {
  findings := policy.deny with input as data.fixtures.split_lint_two_recipes
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a target with several rules with recipes or a double-colon definition"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a target with several rules with recipes or a double-colon definition"],
  }
}

# The override test covers every target the closure reaches: a second recipe
# for `yamllint` replaces the real one even though `lint` itself is clean.
test_overridden_prerequisite if {
  findings := policy.deny with input as data.fixtures.overridden_prerequisite
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a target with several rules with recipes or a double-colon definition"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a target with several rules with recipes or a double-colon definition"],
  }
}

# A leading `-` hides the sub-make's failure from Make, so the edge is unproven.
test_delegated_ignored if {
  findings := policy.deny with input as data.fixtures.delegated_ignored
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
  }
}

# `MAKEFLAGS=-n` changes what the sub-make does, so the edge is unproven.
test_delegated_makeflags if {
  findings := policy.deny with input as data.fixtures.delegated_makeflags
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
  }
}

# `.IGNORE` hides every recipe failure, whether global or per target.
test_ignore_global if {
  findings := policy.deny with input as data.fixtures.ignore_global
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
  }
}

# A variable-expanded `.IGNORE` prerequisite cannot be matched, so it fails closed.
test_ignore_variable if {
  findings := policy.deny with input as data.fixtures.ignore_variable
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
  }
}

# A target name that expands to `.IGNORE` is the special target all the same.
test_ignore_variable_target if {
  findings := policy.deny with input as data.fixtures.ignore_variable_target
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
  }
}

# An expanded target list can carry `.IGNORE` beside other names.
test_ignore_variable_list if {
  findings := policy.deny with input as data.fixtures.ignore_variable_list
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
  }
}

# A variable-named rule that replaces a reachable recipe counts as a second recipe.
test_overridden_by_variable if {
  findings := policy.deny with input as data.fixtures.overridden_by_variable
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a target with several rules with recipes or a double-colon definition"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a target with several rules with recipes or a double-colon definition"],
  }
}

# A multi-assigned variable names a rule's target, so it could be anything.
test_unresolved_target_variable if {
  findings := policy.deny with input as data.fixtures.unresolved_target_variable
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "a rule names its target through a variable the policy cannot resolve; the recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "a rule names its target through a variable the policy cannot resolve; the recipes cannot be proven"],
  }
}

test_ignore_targets if {
  findings := policy.deny with input as data.fixtures.ignore_targets
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches a recipe whose failure `.IGNORE` hides; its recipes cannot be proven"],
  }
}

# A recipe prefix does not hide the assignment from the check.
test_delegated_prefixed_makeflags if {
  findings := policy.deny with input as data.fixtures.delegated_prefixed_makeflags
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
  }
}

# Any assignment that reaches the sub-make can change its recipes, so it is unproven.
test_delegated_variable_override if {
  findings := policy.deny with input as data.fixtures.delegated_variable_override
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
  }
}

# `-n` after a report-only flag is an option, not a target name.
test_delegated_option_target if {
  findings := policy.deny with input as data.fixtures.delegated_option_target
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the \"lint\" target reaches an unproven recursive Make invocation; its recipes cannot be proven"],
  }
}

# A `git ls-files` whose output is discarded lints one file by name.
test_discarded_ls_files if {
  findings := policy.deny with input as data.fixtures.discarded_ls_files
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# An escaped shell substitution is not a Make variable, so the guarded recipe
# that buffers the Git listing before linting satisfies YL-001.
test_guarded if {
  findings := policy.deny with input as data.fixtures.guarded
  count(findings) == 0
}

# The cleanup trap is optional, and the temporary file needs no fixed name.
test_guarded_no_trap if {
  findings := policy.deny with input as data.fixtures.guarded_no_trap
  count(findings) == 0
}

# A `;` between enumeration and linting runs the linter on partial output.
test_guarded_after_failure if {
  findings := policy.deny with input as data.fixtures.guarded_after_failure
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# Reading a different file breaks the data flow from Git to the linter.
test_guarded_different_file if {
  findings := policy.deny with input as data.fixtures.guarded_different_file
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# Discarding the listing to `/dev/null` proves nothing about what was linted.
test_guarded_discarded if {
  findings := policy.deny with input as data.fixtures.guarded_discarded
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# A list that omits `*.yaml` leaves those files unlinted.
test_guarded_missing_pathspec if {
  findings := policy.deny with input as data.fixtures.guarded_missing_pathspec
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# Without NUL delimiters the file list is not the one Git enumerated.
test_guarded_no_nul if {
  findings := policy.deny with input as data.fixtures.guarded_no_nul
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# The guarded wiring says nothing about strictness.
test_guarded_not_strict if {
  findings := policy.deny with input as data.fixtures.guarded_not_strict
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without --strict; warnings would not fail the target"],
  }
  not mentions_mktemp(findings)
}

# `|| true` after xargs leaves the linter's status unable to fail the target.
test_guarded_soft_skip if {
  findings := policy.deny with input as data.fixtures.guarded_soft_skip
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe soft-skips yamllint; its exit status cannot fail the target"],
  }
  not mentions_mktemp(findings)
}

# A genuine unresolved Make variable stays indeterminate; only `$$` is shell text.
test_guarded_unresolved if {
  findings := policy.deny with input as data.fixtures.guarded_unresolved
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 8, "\"lint\"-path recipe runs yamllint with unresolved Make variables: YAMLLINT_FLAGS; its flags cannot be proven"],
  }
  not mentions_mktemp(findings)
}

# A trap that exits zero masks both Git and linter failures.
test_guarded_trap_masks if {
  findings := policy.deny with input as data.fixtures.guarded_trap_masks
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# A pathspec that merely contains a required one selects other files.
test_guarded_pathspec_suffix if {
  findings := policy.deny with input as data.fixtures.guarded_pathspec_suffix
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# `--others` selects untracked files, so the tracked YAML may go unlinted.
test_guarded_untracked if {
  findings := policy.deny with input as data.fixtures.guarded_untracked
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# `xargs -a` reads another list, so the buffered enumeration is ignored.
test_guarded_xargs_arg_file if {
  findings := policy.deny with input as data.fixtures.guarded_xargs_arg_file
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# The pipeline form has the same input-source hazard.
test_xargs_arg_file if {
  findings := policy.deny with input as data.fixtures.xargs_arg_file
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# The pipeline form must reject selection modes as well.
test_untracked_ls_files if {
  findings := policy.deny with input as data.fixtures.untracked_ls_files
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# An informational xargs mode prints help and never runs the linter.
test_guarded_xargs_help if {
  findings := policy.deny with input as data.fixtures.guarded_xargs_help
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# Long spellings of the input-source option bypass a short-option-only check.
test_guarded_xargs_long_arg_file if {
  findings := policy.deny with input as data.fixtures.guarded_xargs_long_arg_file
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

test_xargs_long_arg_file if {
  findings := policy.deny with input as data.fixtures.xargs_long_arg_file
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# An unquoted glob is expanded by the shell before Git sees it, so the
# pathspecs that reach Git depend on the root directory's contents.
test_guarded_unquoted_pathspec if {
  findings := policy.deny with input as data.fixtures.guarded_unquoted_pathspec
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

test_unquoted_pathspec if {
  findings := policy.deny with input as data.fixtures.unquoted_pathspec
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# GNU short-option grouping puts the argument-file option after `-r` in one
# token, where a check that only looks at a token's first letters misses it.
test_guarded_xargs_cluster if {
  findings := policy.deny with input as data.fixtures.guarded_xargs_cluster
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

test_xargs_cluster if {
  findings := policy.deny with input as data.fixtures.xargs_cluster
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# A second command in the substitution changes what the variable holds, so the
# temporary file is no longer the one the listing was written to.
test_guarded_mktemp_extra if {
  findings := policy.deny with input as data.fixtures.guarded_mktemp_extra
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# In replacement mode xargs does not append the names, so only the fixed
# argument is linted.
test_guarded_xargs_replace if {
  findings := policy.deny with input as data.fixtures.guarded_xargs_replace
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

test_xargs_replace if {
  findings := policy.deny with input as data.fixtures.xargs_replace
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# The shell strips the quotes before xargs sees the token, so `--"help"` is
# still the informational option.
test_guarded_xargs_quoted_help if {
  findings := policy.deny with input as data.fixtures.guarded_xargs_quoted_help
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

test_xargs_quoted_help if {
  findings := policy.deny with input as data.fixtures.xargs_quoted_help
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# The fed invocation has no --strict and its status is masked by the following
# command; --strict from the second yamllint must not stand in for it.
test_strict_elsewhere if {
  findings := policy.deny with input as data.fixtures.strict_elsewhere
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe soft-skips yamllint; its exit status cannot fail the target"],
  }
}

# The shell removes one outer quote pair, so `"'*.yml'"` reaches Git with the
# apostrophes and matches no ordinary YAML file.
test_nested_quoted_pathspec if {
  findings := policy.deny with input as data.fixtures.nested_quoted_pathspec
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

test_guarded_nested_quoted_pathspec if {
  findings := policy.deny with input as data.fixtures.guarded_nested_quoted_pathspec
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# The expansion runs before the redirection is opened, so `((tmp=0))` can point
# xargs at another file than the one Git wrote.
test_guarded_arithmetic_argument if {
  findings := policy.deny with input as data.fixtures.guarded_arithmetic_argument
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# Equal argument tokens from a later invocation do not make the fed one bind.
test_pipeline_evidence_elsewhere if {
  findings := policy.deny with input as data.fixtures.pipeline_evidence_elsewhere
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe soft-skips yamllint; its exit status cannot fail the target"],
  }
}

# Without -0, xargs splits the NUL-delimited listing and misreads any name
# with a space, quote or backslash.
test_pipeline_no_null if {
  findings := policy.deny with input as data.fixtures.pipeline_no_null
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# `$$` hides the shell expansion from the unresolved-variable check, but the
# shell still supplies `--help` from YAMLLINT_FLAGS to the fed invocation.
test_pipeline_dollar_expansion if {
  findings := policy.deny with input as data.fixtures.pipeline_dollar_expansion
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# The shell removes the quotes, so `--"help"` reaches yamllint as `--help`.
test_pipeline_quoted_flag if {
  findings := policy.deny with input as data.fixtures.pipeline_quoted_flag
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

test_guarded_quoted_flag if {
  findings := policy.deny with input as data.fixtures.guarded_quoted_flag
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# A `#` at the start of a word begins a shell comment, so the redirection that
# should feed xargs is never read.
test_guarded_comment_redirection if {
  findings := policy.deny with input as data.fixtures.guarded_comment_redirection
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# A backslash-newline with no blank joins the pathspecs into one word; the
# parser cannot recover the recipe, so neither check is proven.
test_guarded_joined_pathspec if {
  findings := policy.deny with input as data.fixtures.guarded_joined_pathspec
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "Makefile parse was recovered from syntax errors; facts may be incomplete"],
    ["YL-002", "indeterminate", "Makefile", 0, "Makefile parse was recovered from syntax errors; facts may be incomplete"],
  }
  not mentions_mktemp(findings)
}

# `xargs -P -0` reads `-0` as the parallelism count, so the listing is not
# split on NUL and the remaining options do not prove a null-delimited read.
test_xargs_option_operand if {
  findings := policy.deny with input as data.fixtures.xargs_option_operand
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

test_guarded_xargs_option_operand if {
  findings := policy.deny with input as data.fixtures.guarded_xargs_option_operand
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# After `--` a word is a file name, so `yamllint -- --strict` names a file and
# leaves strict mode off.
test_strict_after_separator if {
  findings := policy.deny with input as data.fixtures.strict_after_separator
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without --strict; warnings would not fail the target"],
  }
}

test_guarded_strict_after_separator if {
  findings := policy.deny with input as data.fixtures.guarded_strict_after_separator
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without --strict; warnings would not fail the target"],
  }
  not mentions_mktemp(findings)
}

# The command word must end at the tool name, so `yamllint-helper` is another
# executable and does not run yamllint at all.
test_tool_name_suffix if {
  findings := policy.deny with input as data.fixtures.tool_name_suffix
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs yamllint"],
  }
}

test_guarded_tool_name_suffix if {
  findings := policy.deny with input as data.fixtures.guarded_tool_name_suffix
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs yamllint"],
  }
  not mentions_mktemp(findings)
}

# An unquoted glob is expanded by the shell, so `--*` can become `--help`.
test_tool_glob_flag if {
  findings := policy.deny with input as data.fixtures.tool_glob_flag
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

test_guarded_tool_glob_flag if {
  findings := policy.deny with input as data.fixtures.guarded_tool_glob_flag
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# After `--`, `-z` is a pathspec, so Git writes newline-delimited names.
test_ls_files_z_after_separator if {
  findings := policy.deny with input as data.fixtures.ls_files_z_after_separator
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

test_guarded_ls_files_z_after_separator if {
  findings := policy.deny with input as data.fixtures.guarded_ls_files_z_after_separator
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# A shell keeps the low eight bits of an exit status, so `exit 256` succeeds.
test_guarded_exit_overflow if {
  findings := policy.deny with input as data.fixtures.guarded_exit_overflow
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# `exit 127` is an ordinary failing status and remains accepted.
test_guarded_exit_small if {
  findings := policy.deny with input as data.fixtures.guarded_exit_small
  count(findings) == 0
}

# Without a separator, `exit 1 git ...` runs nothing and the shell continues,
# so the listing is never written and the target can succeed without linting.
test_guarded_exit_run_on if {
  findings := policy.deny with input as data.fixtures.guarded_exit_run_on
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# Only a shell-metacharacter boundary ends the command word, so a `+` glued to
# the name makes a different executable.
test_tool_name_plus_suffix if {
  findings := policy.deny with input as data.fixtures.tool_name_plus_suffix
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs yamllint"],
  }
}

test_guarded_tool_name_plus_suffix if {
  findings := policy.deny with input as data.fixtures.guarded_tool_name_plus_suffix
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs yamllint"],
  }
  not mentions_mktemp(findings)
}

# `--list-files` prints the names it would lint and exits zero, so it proves
# no more than `--version` does.
test_yamllint_list_files if {
  findings := policy.deny with input as data.fixtures.yamllint_list_files
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint only to print information; it lints nothing"],
  }
}

test_guarded_yamllint_list_files if {
  findings := policy.deny with input as data.fixtures.guarded_yamllint_list_files
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint only to print information; it lints nothing"],
  }
  not mentions_mktemp(findings)
}

# `argparse` accepts `--he` as an unambiguous prefix of `--help`.
test_yamllint_abbreviated_help if {
  findings := policy.deny with input as data.fixtures.yamllint_abbreviated_help
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint with an unrecognized option: --he; its effect cannot be proven"],
  }
}

test_guarded_yamllint_abbreviated_help if {
  findings := policy.deny with input as data.fixtures.guarded_yamllint_abbreviated_help
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint with an unrecognized option: --he; its effect cannot be proven"],
  }
  not mentions_mktemp(findings)
}

# A suffix glues onto the `mktemp` command name, so `mktemp-helper` is a
# different executable whose output need not be a temporary file.
test_guarded_mktemp_suffix if {
  findings := policy.deny with input as data.fixtures.guarded_mktemp_suffix
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# Without `--`, a tracked file named `-v/broken.yml` becomes yamllint's own
# option and the run prints a version instead of linting.
test_no_option_separator if {
  findings := policy.deny with input as data.fixtures.no_option_separator
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

test_guarded_no_option_separator if {
  findings := policy.deny with input as data.fixtures.guarded_no_option_separator
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# `actionlint; echo done` has no arguments: the name ends the command word, and
# `echo done` is a different command whose success cannot supply its status.
test_actionlint_separator if {
  findings := policy.deny with input as data.fixtures.actionlint_separator
  profile(findings) == {
    ["YL-002", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs actionlint"],
  }
}

# The same for the piped form: a `;` after the fed invocation leaves its status
# masked, and the `--strict --` after it belongs to another command.
test_yamllint_separator if {
  findings := policy.deny with input as data.fixtures.yamllint_separator
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe soft-skips yamllint; its exit status cannot fail the target"],
  }
}

# A leading environment assignment is an ordinary command position, so the
# producer still enumerates.
test_pipeline_env_prefix if {
  findings := policy.deny with input as data.fixtures.pipeline_env_prefix
  count(findings) == 0
}

# A pipeline inside a subshell is still one command, and its status is the
# subshell's.
test_pipeline_subshell if {
  findings := policy.deny with input as data.fixtures.pipeline_subshell
  count(findings) == 0
}

# A subshell after `||` is skipped by the shell when the first command
# succeeds, so it enumerates nothing either.
test_pipeline_skipped_subshell if {
  findings := policy.deny with input as data.fixtures.pipeline_skipped_subshell
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# A trailing unresolved reference keeps its closing parenthesis, so the
# indeterminate finding can still name it.
test_pipeline_trailing_reference if {
  findings := policy.deny with input as data.fixtures.pipeline_trailing_reference
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 8, "\"lint\"-path recipe runs yamllint with unresolved Make variables: FLAGS; its flags cannot be proven"],
  }
}

# A pipeline printed inside a quoted argument is not a command the shell runs.
test_pipeline_quoted_command if {
  findings := policy.deny with input as data.fixtures.pipeline_quoted_command
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# Another index can list nothing while the normal index has YAML.
test_pipeline_alternate_index if {
  findings := policy.deny with input as data.fixtures.pipeline_alternate_index
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# `--strict > --strict --` sends the report to a file and gives the linter no
# strictness at all.
test_pipeline_output_redirection if {
  findings := policy.deny with input as data.fixtures.pipeline_output_redirection
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# A producer after `||` is skipped when the first command succeeds, so it
# enumerates nothing.
test_pipeline_skipped if {
  findings := policy.deny with input as data.fixtures.pipeline_skipped
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# `</dev/null` is applied to xargs, which then reads no names and exits zero.
test_pipeline_stdin if {
  findings := policy.deny with input as data.fixtures.pipeline_stdin
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# `mktemp -d` makes a directory, so the listing's redirection fails.
test_guarded_mktemp_dir if {
  findings := policy.deny with input as data.fixtures.guarded_mktemp_dir
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
  not mentions_mktemp(findings)
}

# Under `.ONESHELL` a later line's success hides an earlier failure.
test_oneshell_guarded if {
  findings := policy.deny with input as data.fixtures.oneshell_guarded
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "the Makefile uses `.ONESHELL`, so a later recipe line can hide an earlier failure; the recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "the Makefile uses `.ONESHELL`, so a later recipe line can hide an earlier failure; the recipes cannot be proven"],
  }
}

# `$${SHELLCHECK}` is a shell expansion, so an empty value would switch the
# integration off exactly as an empty literal would.
test_actionlint_shell_expansion if {
  findings := policy.deny with input as data.fixtures.actionlint_shell_expansion
  profile(findings) == {
    ["YL-002", "indeterminate", "Makefile", 11, "\"lint\"-path recipe runs actionlint with shell expansions: -shellcheck=\"${SHELLCHECK}\"; its flags cannot be proven"],
  }
}

# Only a continuation that already has a proven argument boundary is folded.
# A backslash-newline inside a word is left as it is, because the shell joins
# the words on either side rather than separating them.
test_continuation_inside_a_word_is_left_unfolded if {
  policy.normalise_recipe_text("git ls-files -z '*.yml'\\\n'*.yaml'") == "git ls-files -z '*.yml'\\\n'*.yaml'"
}

test_continuation_after_a_blank_is_folded if {
  policy.normalise_recipe_text("git ls-files -z \\\n\t'*.yml'") == "git ls-files -z '*.yml'"
}

test_continuation_with_an_indented_next_line_is_folded if {
  policy.normalise_recipe_text("xargs -0 -r \\\n    yamllint") == "xargs -0 -r yamllint"
}

# Printing a command is not running it.
test_echo_decoy if {
  findings := policy.deny with input as data.fixtures.echo_decoy
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs yamllint"],
    ["YL-002", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs actionlint"],
  }
}

# Further runner labels beside the estate glob are the repository's own business.
test_extra_labels if {
  findings := policy.deny with input as data.fixtures.extra_labels
  count(findings) == 0
}

# A recipe that hides the tool behind an undefined variable is unproven.
test_hidden_tool if {
  findings := policy.deny with input as data.fixtures.hidden_tool
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "no recipe reachable from \"lint\" provably runs yamllint; unresolved Make variables: LINT_YAML"],
    ["YL-002", "indeterminate", "Makefile", 0, "no recipe reachable from \"lint\" provably runs actionlint; unresolved Make variables: LINT_YAML"],
  }
}

# The tools named literally in the lint recipe are as good as variables.
test_literal_tools if {
  findings := policy.deny with input as data.fixtures.literal_tools
  count(findings) == 0
}

# Extending yamllint's `default` skips the estate base.
test_local_extends_default if {
  findings := policy.deny with input as data.fixtures.local_extends_default
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint.yml", 0, ".yamllint.yml must set `extends: .yamllint-estate.yml`"],
  }
}

# Only the allowed keys may appear in the local file.
test_local_extra_keys if {
  findings := policy.deny with input as data.fixtures.local_extra_keys
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint.yml", 0, ".yamllint.yml sets \"ignore-from-file\"; the baseline allows only extends, ignore"],
    ["YL-003", "noncompliant", ".yamllint.yml", 0, ".yamllint.yml sets \"yaml-files\"; the baseline allows only extends, ignore"],
  }
}

# A local `ignore` block is the one extension the baseline allows.
test_local_ignore if {
  findings := policy.deny with input as data.fixtures.local_ignore
  count(findings) == 0
}

# `ignore` may also be a list of patterns.
test_local_ignore_list if {
  findings := policy.deny with input as data.fixtures.local_ignore_list
  count(findings) == 0
}

# `ignore` must be patterns, not a scalar.
test_local_ignore_number if {
  findings := policy.deny with input as data.fixtures.local_ignore_number
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint.yml", 0, ".yamllint.yml must give `ignore` as a block of patterns or a list"],
  }
}

# A local file that cannot be decoded is indeterminate, not absent.
test_local_malformed if {
  findings := policy.deny with input as data.fixtures.local_malformed
  kinds(findings) == {
    ["YL-003", "indeterminate", ".yamllint.yml"],
  }
}

# The repository's own configuration must exist and extend the base.
test_local_missing if {
  findings := policy.deny with input as data.fixtures.local_missing
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint.yml", 0, ".yamllint.yml is missing; it must extend .yamllint-estate.yml"],
  }
}

# A local file without `extends` skips the estate base.
test_local_no_extends if {
  findings := policy.deny with input as data.fixtures.local_no_extends
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint.yml", 0, ".yamllint.yml must set `extends: .yamllint-estate.yml`"],
  }
}

# A local file that is not a mapping cannot extend anything.
test_local_non_mapping if {
  findings := policy.deny with input as data.fixtures.local_non_mapping
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint.yml", 0, ".yamllint.yml must be a YAML mapping that extends .yamllint-estate.yml"],
  }
}

# A local `rules` block forks the estate policy.
test_local_sets_rules if {
  findings := policy.deny with input as data.fixtures.local_sets_rules
  profile(findings) == {
    ["YL-003", "noncompliant", ".yamllint.yml", 0, ".yamllint.yml sets \"rules\"; the baseline allows only extends, ignore"],
  }
}

# Make options and further targets around `lint` still run the lint gate.
test_make_flags if {
  findings := policy.deny with input as data.fixtures.make_flags
  count(findings) == 0
}

# The lint closure never runs actionlint.
test_no_actionlint if {
  findings := policy.deny with input as data.fixtures.no_actionlint
  profile(findings) == {
    ["YL-002", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs actionlint"],
  }
}

# The tools exist but no `lint` target gathers them.
test_no_lint_target if {
  findings := policy.deny with input as data.fixtures.no_lint_target
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "required Make target \"lint\" is absent"],
    ["YL-002", "noncompliant", "Makefile", 0, "required Make target \"lint\" is absent"],
  }
}

# Linting `.` reaches vendored and ignored trees.
test_no_ls_files if {
  findings := policy.deny with input as data.fixtures.no_ls_files
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# An unfed linter is reported even when it also lacks --strict; otherwise it
# would be reported nowhere, because the no-strict finding requires enumeration
# evidence.
test_unfed_no_strict if {
  findings := policy.deny with input as data.fixtures.unfed_no_strict
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# An unresolved flag variable does not hide the missing enumeration either.
test_unfed_unresolved if {
  findings := policy.deny with input as data.fixtures.unfed_unresolved
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# Without a Makefile neither tool can run in the gate.
test_no_makefile if {
  findings := policy.deny with input as data.fixtures.no_makefile
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "root Makefile is missing"],
    ["YL-002", "noncompliant", "Makefile", 0, "root Makefile is missing"],
  }
}

# Without `--strict`, warnings do not fail the gate.
test_no_strict if {
  findings := policy.deny with input as data.fixtures.no_strict
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without --strict; warnings would not fail the target"],
  }
}

# `--no-warnings` hides what `--strict` exists to fail on.
test_no_warnings if {
  findings := policy.deny with input as data.fixtures.no_warnings
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint with --no-warnings, which overrides the estate configuration or hides warnings"],
  }
}

# The lint closure never runs yamllint.
test_no_yamllint if {
  findings := policy.deny with input as data.fixtures.no_yamllint
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs yamllint"],
  }
}

# A checkout with no YAML is out of scope.
test_not_applicable if {
  findings := policy.deny with input as data.fixtures.not_applicable
  count(findings) == 0
}

# Targets that nothing in the lint closure reaches are not the gate.
test_not_in_lint if {
  findings := policy.deny with input as data.fixtures.not_in_lint
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs yamllint"],
    ["YL-002", "noncompliant", "Makefile", 0, "no recipe reachable from \"lint\" runs actionlint"],
  }
}

# A list that misses `*.yaml` leaves those files unlinted.
test_one_pathspec if {
  findings := policy.deny with input as data.fixtures.one_pathspec
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint without a `git ls-files` list covering *.yml and *.yaml; select tracked YAML only"],
  }
}

# Other targets whose names end in lint are not mistaken for the lint gate.
test_other_lint_targets_beside_lint if {
  findings := policy.deny with input as data.fixtures.other_lint_targets_beside_lint
  count(findings) == 0
}

# The double-dash spelling of an empty `-shellcheck=` does the same.
test_shellcheck_long if {
  findings := policy.deny with input as data.fixtures.shellcheck_long
  profile(findings) == {
    ["YL-002", "noncompliant", "Makefile", 11, "\"lint\"-path recipe runs actionlint with --shellcheck=, which switches off the shellcheck integration"],
  }
}

# An empty `-shellcheck=` switches off the script analysis.
test_shellcheck_off if {
  findings := policy.deny with input as data.fixtures.shellcheck_off
  profile(findings) == {
    ["YL-002", "noncompliant", "Makefile", 11, "\"lint\"-path recipe runs actionlint with -shellcheck=, which switches off the shellcheck integration"],
  }
}

# An empty `-shellcheck` value in the next word switches off the script analysis.
test_shellcheck_separate if {
  findings := policy.deny with input as data.fixtures.shellcheck_separate
  profile(findings) == {
    ["YL-002", "noncompliant", "Makefile", 11, "\"lint\"-path recipe runs actionlint with -shellcheck \"\", which switches off the shellcheck integration"],
  }
}

# A `-` prefix or `|| true` leaves the tool's status unable to fail the target.
test_soft_skip if {
  findings := policy.deny with input as data.fixtures.soft_skip
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe soft-skips yamllint; its exit status cannot fail the target"],
    ["YL-002", "noncompliant", "Makefile", 11, "\"lint\"-path recipe soft-skips actionlint; its exit status cannot fail the target"],
  }
}

# A flag behind an undefined Make variable is unproven.
test_unresolved if {
  findings := policy.deny with input as data.fixtures.unresolved
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 8, "\"lint\"-path recipe runs yamllint with unresolved Make variables: YAMLLINT_FLAGS; its flags cannot be proven"],
  }
}

# A `--version` probe is not provisioning.
test_version_probe if {
  findings := policy.deny with input as data.fixtures.version_probe
  count(findings) == 0
}

# An included Makefile cannot be read, so the closure is unproven.
test_with_include if {
  findings := policy.deny with input as data.fixtures.with_include
  profile(findings) == {
    ["YL-001", "indeterminate", "Makefile", 0, "Makefile includes other files; the recipes cannot be proven"],
    ["YL-002", "indeterminate", "Makefile", 0, "Makefile includes other files; the recipes cannot be proven"],
  }
}

# xargs options with a numeric argument are read through, and `-s` is `--strict`.
test_xargs_options if {
  findings := policy.deny with input as data.fixtures.xargs_options
  count(findings) == 0
}

# YAML without workflows owes the yamllint checks only.
test_yaml_only if {
  findings := policy.deny with input as data.fixtures.yaml_only
  count(findings) == 0
}

# YAML without workflows and without a Makefile still owes the gate.
test_yaml_only_no_makefile if {
  findings := policy.deny with input as data.fixtures.yaml_only_no_makefile
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 0, "root Makefile is missing"],
    ["YL-002", "noncompliant", "Makefile", 0, "root Makefile is missing"],
  }
}

# A recipe that only prints the version lints nothing.
test_yamllint_version if {
  findings := policy.deny with input as data.fixtures.yamllint_version
  profile(findings) == {
    ["YL-001", "noncompliant", "Makefile", 8, "\"lint\"-path recipe runs yamllint only to print information; it lints nothing"],
  }
}
