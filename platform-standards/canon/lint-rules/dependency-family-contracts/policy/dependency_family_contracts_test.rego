# Fixture tests for DF-001 to DF-009, dependency family contracts.
package canon.lint_rules.dependency_family_contracts_test

import rego.v1

import data.canon.lint_rules.dependency_family_contracts as policy

ids(findings) := {finding.rule_id | some finding in findings}

profile(findings) := {[finding.rule_id, finding.verdict] | some finding in findings}

# One narrow group takes both PyO3 packages ahead of the catch-all.
test_compliant_family if {
  findings := policy.deny with input as data.fixtures.compliant_family
  count(findings) == 0
}

# No narrow group: the catch-all takes both (H1 for a split family).
test_split_family if {
  findings := policy.deny with input as data.fixtures.split_family
  profile(findings) == {["DF-001", "noncompliant"]}
}

# A narrow group exists but an earlier group takes pyo3 first.
test_shadowed_family if {
  findings := policy.deny with input as data.fixtures.shadowed_family
  profile(findings) == {["DF-003", "noncompliant"]}
}

# Every family member is held back for its breaking class: nothing can move,
# so the missing narrow group is not reported.
test_family_all_ignored_catch_all if {
  findings := policy.deny with input as data.fixtures.family_all_ignored_catch_all
  count(findings) == 0
}

# An optional member is still declared, so the family still splits.
test_optional_member if {
  findings := policy.deny with input as data.fixtures.optional_member
  ids(findings) == {"DF-001"}
}

# A workspace member is updated through its covered root, so the split is seen
# in the nested manifest, and the grouped variant is clean.
test_nested_manifest_split if {
  findings := policy.deny with input as data.fixtures.nested_manifest_split
  ids(findings) == {"DF-001"}
  some finding in findings
  finding.path == "rust/native/Cargo.toml"
}

test_nested_manifest_grouped if {
  findings := policy.deny with input as data.fixtures.nested_manifest_grouped
  count(findings) == 0
}

# A renamed bridge left to the catch-all is an unprotected type-identity family.
test_renamed_bridge_unprotected if {
  findings := policy.deny with input as data.fixtures.renamed_bridge_unprotected
  ids(findings) == {"DF-001"}
}

# A group naming the published package takes the bridge with PyO3.
test_renamed_bridge_grouped_by_published_name if {
  findings := policy.deny with input as data.fixtures.renamed_bridge_grouped_by_published_name
  count(findings) == 0
}

# A group naming only the alias takes nothing: Dependabot matches the published name.
test_renamed_bridge_grouped_by_alias if {
  findings := policy.deny with input as data.fixtures.renamed_bridge_grouped_by_alias
  ids(findings) == {"DF-001"}
}

# An ignore rule on a member protects an independently versioned tuple, but
# it also holds that member back while its family partner can still update.
test_maturin_pyo3_ignored if {
  findings := policy.deny with input as data.fixtures.maturin_pyo3_ignored
  ids(findings) == {"DF-001"}
}

# With every member held back for its breaking class nothing can drift apart.
test_maturin_family_all_ignored if {
  findings := policy.deny with input as data.fixtures.maturin_family_all_ignored
  count(findings) == 0
}

# An exact pin is not an upper bound.
test_maturin_exact_pin if {
  findings := policy.deny with input as data.fixtures.maturin_exact_pin
  ids(findings) == {"DF-002"}
}

test_maturin_bounded if {
  findings := policy.deny with input as data.fixtures.maturin_bounded
  count(findings) == 0
}

# A pure-Python repository with a copied wheel template does not declare PyO3,
# so no maturin/PyO3 relationship applies.
test_pure_python_template if {
  findings := policy.deny with input as data.fixtures.pure_python_template
  count(findings) == 0
}

# A relationship whose catalog entry records no migration still yields its
# finding; reading `rel.migrations` directly suppressed the whole rule.
test_pylint_catch_all if {
  findings := policy.deny with input as data.fixtures.pylint_catch_all
  ids(findings) == {"DF-001"}
}

# Type identity: one group, with the lock giving the resolved identities.
test_fluent_grouped if {
  findings := policy.deny with input as data.fixtures.fluent_grouped
  count(findings) == 0
}

# Sibling edges show the packages coexist; only a provider-origin edge links
# them through the type boundary.
test_fluent_coexist_only if {
  findings := policy.deny with input as data.fixtures.fluent_coexist_only
  profile(findings) == {["DF-006", "indeterminate"]}
}

test_fluent_split if {
  findings := policy.deny with input as data.fixtures.fluent_split
  ids(findings) == {"DF-001"}
}

# Type identity without a lock cannot be judged, never compliant.
test_fluent_without_lock if {
  findings := policy.deny with input as data.fixtures.fluent_without_lock
  profile(findings) == {["DF-006", "indeterminate"]}
}

# Unrelated duplicate crate versions are not a defect.
test_unrelated_duplicates if {
  findings := policy.deny with input as data.fixtures.unrelated_duplicates
  count(findings) == 0
}

# A reviewed exception silences the relationship it names.
test_split_with_exception if {
  findings := policy.deny with input as data.fixtures.split_with_exception
  count(findings) == 0
}

# An exception without a review trigger is a problem, and the finding stays.
test_split_with_incomplete_exception if {
  findings := policy.deny with input as data.fixtures.split_with_incomplete_exception
  profile(findings) == {["DF-001", "noncompliant"], ["DF-006", "indeterminate"]}
}

# No Dependabot configuration cannot be judged.
test_no_dependabot if {
  findings := policy.deny with input as data.fixtures.no_dependabot
  profile(findings) == {["DF-006", "indeterminate"]}
}

# An unparsable manifest is indeterminate, not compliant.
test_unparsable_manifest if {
  findings := policy.deny with input as data.fixtures.unparsable_manifest
  profile(findings) == {["DF-006", "indeterminate"]}
}

# A Cargo manifest no declared surface governs is reported, not passed over.
test_undeclared_manifest if {
  findings := policy.deny with input as data.fixtures.undeclared_manifest
  profile(findings) == {["DF-006", "indeterminate"]}
}

# An undeclared manifest naming no related package draws no finding.
test_undeclared_unrelated_manifest if {
  findings := policy.deny with input as data.fixtures.undeclared_unrelated_manifest
  count(findings) == 0
}

# An undeclared manifest that cannot be decoded is indeterminate.
test_undeclared_unparsable_manifest if {
  findings := policy.deny with input as data.fixtures.undeclared_unparsable_manifest
  profile(findings) == {["DF-006", "indeterminate"]}
}

# A Python project outside the root is read, not reported as unreadable.
test_nested_pyproject if {
  findings := policy.deny with input as data.fixtures.nested_pyproject
  count({f | some f in findings; f.rule_id == "DF-006"}) == 0
}

# Nothing declared means no relationship applies.
test_no_declarations if {
  findings := policy.deny with input as data.fixtures.no_declarations
  count(findings) == 0
}

# Another package's envelope is refused rather than read. The payload carries
# an unreviewed action pin and duplicate pip/uv coverage, so a policy that
# judged either anyway would report more than the one rejection.
test_wrong_kind if {
  findings := policy.deny with input as data.fixtures.wrong_kind
  profile(findings) == {["DF-006", "indeterminate"]}
}

# The same payload with the declared kind is judged: the envelope gate, not
# the absence of facts, is what silences it above.
test_the_wrong_kind_payload_is_judgeable_when_its_kind_is_declared if {
  findings := policy.deny with input as data.fixtures.duplicate_pip_uv_action_pin
  profile(findings) == {["DF-008", "noncompliant"], ["DF-009", "noncompliant"]}
}

# maturin and PyO3 join one multi-ecosystem group. That arrives in one pull
# request but selects no compatible versions and proves no ABI compatibility,
# so it is not protection for an independently versioned tuple.
test_maturin_multi_group if {
  findings := policy.deny with input as data.fixtures.maturin_multi_group
  ids(findings) == {"DF-002"}
}

# Only one member joins the group, so the other still arrives alone.
test_maturin_multi_group_one_member if {
  findings := policy.deny with input as data.fixtures.maturin_multi_group_one_member
  ids(findings) == {"DF-002"}
}

# Members in different groups arrive in different pull requests.
test_maturin_multi_group_split if {
  findings := policy.deny with input as data.fixtures.maturin_multi_group_split
  ids(findings) == {"DF-002"}
}

# A group the file never defines protects nothing.
test_maturin_multi_group_undefined if {
  findings := policy.deny with input as data.fixtures.maturin_multi_group_undefined
  ids(findings) == {"DF-002"}
}

# Patterns that miss a member leave it outside the group.
test_maturin_multi_group_patterns_miss if {
  findings := policy.deny with input as data.fixtures.maturin_multi_group_patterns_miss
  ids(findings) == {"DF-002"}
}

# A tuple grouped only by a shared multi-ecosystem group, with no bound or
# ignore rule, is reported: the group coordinates delivery but does not select
# compatible versions.
test_maturin_multi_group_only_is_unprotected if {
  findings := policy.deny with input as data.fixtures.maturin_multi_group
  some finding in findings
  finding.rule_id == "DF-002"
  finding.verdict == "noncompliant"
}

# A member of the root workspace is read through the governed root, so a split
# PyO3 family in the member is reported with the member's path.
test_workspace_member_split if {
  findings := policy.deny with input as data.fixtures.workspace_member_split
  ids(findings) == {"DF-001"}
  some finding in findings
  finding.path == "native/Cargo.toml"
}

test_workspace_member_grouped if {
  findings := policy.deny with input as data.fixtures.workspace_member_grouped
  count(findings) == 0
}

# The member job and the workspace-root job both reach the member. Ignoring
# every family member in the member job must not hide that the root job can
# still update them, so the missing narrow group is reported.
test_workspace_member_root_job_updates if {
  findings := policy.deny with input as data.fixtures.workspace_member_root_job_updates
  ids(findings) == {"DF-001"}
  some finding in findings
  finding.path == "native/Cargo.toml"
}

# A grouped member job does not hide an ungrouped workspace-root job that can
# update the same family members. Grouping is judged for every reaching job.
test_workspace_member_grouped_root_ungrouped if {
  findings := policy.deny with input as data.fixtures.workspace_member_grouped_root_ungrouped
  ids(findings) == {"DF-001"}
  some finding in findings
  finding.path == "native/Cargo.toml"
}

# A catch-all ahead of an existing narrow family group hides the narrow group
# from the selected matches. The narrow group still matches every member and is
# shadowed, so the repair is DF-003 (move it ahead), never DF-001 (add a group).
test_catch_all_shadows_family if {
  findings := policy.deny with input as data.fixtures.catch_all_shadows_family
  profile(findings) == {["DF-003", "noncompliant"]}
  every finding in findings {
    contains(finding.msg, "move it ahead of the shadowing group")
  }
}

# A multi-ecosystem job retained by its entry-level group for one member must
# count in holdback just as it counts in grouping: the plain job's ignore does
# not hold the whole family back while that active job can still update pyo3.
test_family_multi_group_entry_group_one_member if {
  findings := policy.deny with input as data.fixtures.family_multi_group_entry_group_one_member
  profile(findings) == {["DF-001", "noncompliant"]}
  every finding in findings {
    contains(finding.msg, "pyo3-build-config is held back")
    contains(finding.msg, "pyo3 can still update")
  }
}

# One shadowed job and one ungrouped job need separate repairs: the shadowed
# member job is DF-003 (move its group ahead) and the root job with no family
# group is DF-001 (add one), so neither finding hides the other.
test_workspace_member_shadowed_root_ungrouped if {
  findings := policy.deny with input as data.fixtures.workspace_member_shadowed_root_ungrouped
  ids(findings) == {"DF-001", "DF-003"}
  some added in findings
  added.rule_id == "DF-001"
  contains(added.msg, "add a group for the family")
  some shadowed in findings
  shadowed.rule_id == "DF-003"
  contains(shadowed.msg, "move it ahead of the shadowing group")
}

# A shadowed narrow group in the workspace-root job is DF-003 even though the
# member-directory job groups the family cleanly.
test_workspace_member_grouped_root_shadowed if {
  findings := policy.deny with input as data.fixtures.workspace_member_grouped_root_shadowed
  ids(findings) == {"DF-003"}
  some finding in findings
  finding.path == "native/Cargo.toml"
}

# A workspace-root job that ignores every family member for every class cannot
# move the family, so the grouped member job alone coordinates it.
test_workspace_member_grouped_root_ignored_family if {
  findings := policy.deny with input as data.fixtures.workspace_member_grouped_root_ignored_family
  count(findings) == 0
}

# A root job that ignores only major can still split the family in minor and
# patch. The major class is clean because that job cannot move it.
test_workspace_member_grouped_root_major_ignored if {
  findings := policy.deny with input as data.fixtures.workspace_member_grouped_root_major_ignored
  ids(findings) == {"DF-001"}
  matches := [finding |
    some finding in findings
    finding.rule_id == "DF-001"
    contains(finding.msg, "minor update class")
  ]
  count(matches) == 1
  patches := [finding |
    some finding in findings
    finding.rule_id == "DF-001"
    contains(finding.msg, "patch update class")
  ]
  count(patches) == 1
  majors := [finding |
    some finding in findings
    finding.rule_id == "DF-001"
    contains(finding.msg, "major update class")
  ]
  count(majors) == 0
}

# The shape Dependabot needs: the group entry takes pyo3, its build crate and
# maturin into one pull request, and a plain entry ignores them and keeps the
# rest. The family is grouped, and the plain entries' breaking-class ignores
# hold every tuple member back.
# The group entry still takes maturin, so the plain entry's breaking-class
# ignore protects nothing and the tuple is reported. The PyO3 family is taken
# by the multi-ecosystem group alone, so Dependabot's selection between that
# and the shadowed entry-level narrow group is unverified (DF-006).
test_maturin_ignore_beside_group if {
  findings := policy.deny with input as data.fixtures.maturin_ignore_beside_group
  profile(findings) == {["DF-002", "noncompliant"], ["DF-006", "indeterminate"]}
}

# The handling group entry ignores maturin but the plain pip entry does not, so
# that job can still move it alone and the tuple is reported; the PyO3 family
# precedence is likewise unverified.
test_maturin_ignore_on_group_only if {
  findings := policy.deny with input as data.fixtures.maturin_ignore_on_group_only
  profile(findings) == {["DF-002", "noncompliant"], ["DF-006", "indeterminate"]}
}

# The release-branch entry ignores maturin, but the audited-branch entries that
# can still update it do not, so counting that rule would suppress DF-002.
test_maturin_release_branch_ignore if {
  findings := policy.deny with input as data.fixtures.maturin_release_branch_ignore
  ids(findings) == {"DF-002"}
}

# An entry whose target-branch names the audited branch still updates it, so
# the family stays grouped and the surface stays monitored.
test_maturin_target_branch_audited if {
  findings := policy.deny with input as data.fixtures.maturin_target_branch_audited
  count(findings) == 0
}

# The audited-branch jobs hold every tuple member back while a release-branch
# pip job in the same ecosystem ignores nothing. Excluding that entry keeps
# the tuple protected; removing branch filtering would report DF-002.
test_maturin_release_branch_unignored if {
  findings := policy.deny with input as data.fixtures.maturin_release_branch_unignored
  count(findings) == 0
}

# Without Git metadata the audited branch is unknown, so a target-branch entry
# cannot be compared: the result is uncertain rather than missing coverage.
test_maturin_branch_unknown if {
  findings := policy.deny with input as data.fixtures.maturin_branch_unknown
  profile(findings) == {["DF-006", "indeterminate"]}
  some finding in findings
  contains(finding.msg, "audited branch is unknown")
}

test_maturin_two_entries if {
  findings := policy.deny with input as data.fixtures.maturin_two_entries
  count(findings) == 0
}

# Both members join one multi-ecosystem group, but their entry-level groups do
# not take the family together, so Dependabot's selection is unverified.
test_family_multi_group_precedence_unverified if {
  findings := policy.deny with input as data.fixtures.family_multi_group_precedence_unverified
  ids(findings) == {"DF-006"}
}

# A lone group entry takes only pyo3, so the family is split: its build crate
# has no group at all.
test_family_lone_group_entry if {
  findings := policy.deny with input as data.fixtures.family_lone_group_entry
  ids(findings) == {"DF-001"}
}

# pytest-bdd's breaking class is ignored in the plain entry and the group entry
# does not take it: nothing updates it, so the pytest tuple is held back.
test_pytest_bdd_ignored_beside_group_entry if {
  findings := policy.deny with input as data.fixtures.pytest_bdd_ignored_beside_group_entry
  count(findings) == 0
}

# An ignore rule covers only the classes it lists. Holding pyo3 back for minor
# alone splits the family in that class, where the catch-all takes its sibling,
# while the major and patch classes are still taken together by the narrow
# group. Reading the rule as a hold-back in every class would hide the minor
# split; reading the patch class as split would invent one.
test_family_ignore_is_read_per_class if {
  findings := policy.deny with input as data.fixtures.family_minor_ignore_patch_grouped
  matches := [finding |
    some finding in findings
    finding.rule_id == "DF-001"
    contains(finding.msg, "minor update class")
  ]
  count(matches) == 1
  count(findings) == 1
}

# Dependabot runs each covering entry as its own job. One job ignores the major
# class for every family member and the other ignores only patch: the second
# still updates the family in major, so the missing major-class group is
# reported rather than suppressed as fully held back.
test_family_jobs_ignore_different_classes if {
  findings := policy.deny with input as data.fixtures.family_jobs_ignore_different_classes
  profile(findings) == {["DF-001", "noncompliant"]}
  some finding in findings
  contains(finding.msg, "major update class")
}

# A patch-only ignore rule empties the update but leaves the breaking class
# free, so it does not protect the tuple.
test_pytest_bdd_patch_ignored if {
  findings := policy.deny with input as data.fixtures.pytest_bdd_patch_ignored
  ids(findings) == {"DF-002"}
}


# A target-specific declaration is a declaration; the family is grouped.
test_target_specific_member if {
  findings := policy.deny with input as data.fixtures.target_specific_member
  count(findings) == 0
}

# Two locked identities for the renamed bridge are a type-identity defect.
test_renamed_bridge_version_skew if {
  findings := policy.deny with input as data.fixtures.renamed_bridge_version_skew
  profile(findings) == {["DF-007", "noncompliant"]}
}

# A declaration that resolves away from the linked Fluent identity is a defect.
test_fluent_boundary_mismatch if {
  findings := policy.deny with input as data.fixtures.fluent_boundary_mismatch
  profile(findings) == {["DF-007", "noncompliant"]}
}

# A documented bound still held is compliant.
test_protected_bound_held if {
  findings := policy.deny with input as data.fixtures.protected_bound_held
  count(findings) == 0
}

# A declaration that admits a version the documented bound excluded.
test_protected_bound_relaxed if {
  findings := policy.deny with input as data.fixtures.protected_bound_relaxed
  profile(findings) == {["DF-005", "noncompliant"]}
}

# A bound this audit cannot parse is indeterminate, never held.
test_protected_bound_unknown if {
  findings := policy.deny with input as data.fixtures.protected_bound_unknown
  profile(findings) == {["DF-006", "indeterminate"]}
}

# Every derived occurrence still agrees with the canonical value.
test_derived_satisfied if {
  findings := policy.deny with input as data.fixtures.derived_satisfied
  count(findings) == 0
}

# A copied Makefile has drifted from the canonical requirement.
test_derived_drifted if {
  findings := policy.deny with input as data.fixtures.derived_drifted
  profile(findings) == {["DF-004", "noncompliant"]}
  some finding in findings
  finding.path == "Makefile"
}

# An equal comparison catches a copied pin that moved alone.
test_derived_equal_drifted if {
  findings := policy.deny with input as data.fixtures.derived_equal_drifted
  profile(findings) == {["DF-004", "noncompliant"]}
}

# A declared sibling file is missing: the canonical value cannot be checked
# against it, so the derived input is indeterminate.
test_derived_sibling_missing if {
  findings := policy.deny with input as data.fixtures.derived_sibling_missing
  profile(findings) == {["DF-006", "indeterminate"]}
}

# A declared sibling has drifted from the canonical value.
test_derived_sibling_drifted if {
  findings := policy.deny with input as data.fixtures.derived_sibling_drifted
  profile(findings) == {["DF-004", "noncompliant"]}
}

# An action pin not in the reviewed SHAs is unapproved.
test_action_pin_unreviewed if {
  findings := policy.deny with input as data.fixtures.action_pin_unreviewed
  profile(findings) == {["DF-009", "noncompliant"]}
}

# A reviewed exception removes that manifest's declaration from the tuple
# check. The root declaration carries the only ceiling and the exempted nested
# declaration is unbounded, so honouring the exemption leaves the tuple
# protected; without the exemption the nested declaration would be DF-002.
test_tuple_exemption_excludes_its_declarations if {
  findings := policy.deny with input as data.fixtures.tuple_exemption_elsewhere
  ids(findings) == set()
}

test_tuple_without_exemption_is_unprotected if {
  without := object.union(data.fixtures.tuple_exemption_elsewhere, {"exceptions": []})
  findings := policy.deny with input as without
  ids(findings) == {"DF-002"}
}

test_duplicate_pip_uv if {
  findings := policy.deny with input as data.fixtures.duplicate_pip_uv
  profile(findings) == {["DF-008", "noncompliant"]}
}

# A contract naming no relationship in the data is indeterminate.
test_contract_unknown if {
  findings := policy.deny with input as data.fixtures.contract_unknown
  profile(findings) == {["DF-006", "indeterminate"]}
}

# Exempting the only declared member of a contract leaves the undeclared one
# missing: the relationship is still indeterminate.
test_contract_exempt_member_missing if {
  findings := policy.deny with input as data.fixtures.contract_exempt_member_missing
  profile(findings) == {["DF-006", "indeterminate"]}
}

# An exempted manifest's older resolved identity is not compared with the one
# the rest of the workspace links.
test_fluent_exempt_nested_skew if {
  findings := policy.deny with input as data.fixtures.fluent_exempt_nested_skew
  count(findings) == 0
}

# A ceiling on one declaration and a breaking-class ignore rule on another
# protect the member together.
test_maturin_mixed_protection if {
  findings := policy.deny with input as data.fixtures.maturin_mixed_protection
  count(findings) == 0
}

# pytest-bdd 9.0.1 fixed the incompatibility the pytest relationship records, so
# a lock or a requirement floor at or above it protects the tuple without a bound.
test_pytest_bdd_locked_fixed if {
  findings := policy.deny with input as data.fixtures.pytest_bdd_locked_fixed
  count(findings) == 0
}

test_pytest_bdd_floor_fixed if {
  findings := policy.deny with input as data.fixtures.pytest_bdd_floor_fixed
  count(findings) == 0
}

# Below the fix, or with nothing known, the tuple stays unprotected. 9.0.0 still
# breaks on pytest 9.2.
test_pytest_bdd_locked_old if {
  findings := policy.deny with input as data.fixtures.pytest_bdd_locked_old
  ids(findings) == {"DF-002"}
}

test_pytest_bdd_locked_before_fix if {
  findings := policy.deny with input as data.fixtures.pytest_bdd_locked_before_fix
  ids(findings) == {"DF-002"}
}

test_pytest_bdd_floor_before_fix if {
  findings := policy.deny with input as data.fixtures.pytest_bdd_floor_before_fix
  ids(findings) == {"DF-002"}
}

# A member whose version and update class are both unknown is indeterminate,
# never either compliant or noncompliant.
test_pytest_bdd_unknown if {
  findings := policy.deny with input as data.fixtures.pytest_bdd_unknown
  profile(findings) == {["DF-006", "indeterminate"]}
}
