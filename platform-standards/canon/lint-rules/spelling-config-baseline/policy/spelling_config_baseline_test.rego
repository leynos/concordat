# Fixture tests for spelling-config-baseline (PD-007 to PD-014).
package canon.lint_rules.spelling_config_baseline_test

import rego.v1

import data.canon.lint_rules.spelling_config_baseline as policy

profile(findings) := {
  [finding.rule_id, finding.verdict, finding.line, finding.msg] | some finding in findings
}

# A release above the floor is accepted.
test_above_floor if {
  findings := policy.deny with input as data.fixtures.above_floor
  count(findings) == 0
}

# A pin newer than every published text compares with the newest.
test_agents_above_newest_text if {
  findings := policy.deny with input as data.fixtures.agents_above_newest_text
  count(findings) == 0
}

# A reworded block drifts from the published text.
test_agents_drifted if {
  findings := policy.deny with input as data.fixtures.agents_drifted
  profile(findings) == {
    ["PD-013", "noncompliant", 0, "AGENTS.md's spelling block differs from typos-config-builder v0.1.3's docs/agents-md-spelling.md; copy it verbatim"],
  }
}

# A second `make spelling` instruction outside the block duplicates it.
test_agents_duplicate_guidance if {
  findings := policy.deny with input as data.fixtures.agents_duplicate_guidance
  profile(findings) == {
    ["PD-013", "noncompliant", 6, "AGENTS.md gives spelling guidance outside the canonical block; the block replaces it"],
  }
}

# Markers in the wrong order bound no block.
test_agents_end_before_start if {
  findings := policy.deny with input as data.fixtures.agents_end_before_start
  profile(findings) == {
    ["PD-013", "noncompliant", 0, "AGENTS.md does not carry exactly one spelling block between <!-- typos-config-builder:agents-md:start --> and <!-- typos-config-builder:agents-md:end -->"],
  }
}

test_agents_missing if {
  findings := policy.deny with input as data.fixtures.agents_missing
  profile(findings) == {
    ["PD-013", "noncompliant", 0, "AGENTS.md is missing; it must carry typos-config-builder's spelling block between its markers"],
  }
}

# The text alone, without markers, is not the block.
test_agents_no_markers if {
  findings := policy.deny with input as data.fixtures.agents_no_markers
  profile(findings) == {
    ["PD-013", "noncompliant", 0, "AGENTS.md does not carry exactly one spelling block between <!-- typos-config-builder:agents-md:start --> and <!-- typos-config-builder:agents-md:end -->"],
  }
}

# `typos.local.toml` guidance outside the block is a repository's own, not a duplicate.
test_agents_overlay_mention if {
  findings := policy.deny with input as data.fixtures.agents_overlay_mention
  count(findings) == 0
}

# Whitespace is normalized, so a rewrapped block still matches.
test_agents_reflowed if {
  findings := policy.deny with input as data.fixtures.agents_reflowed
  count(findings) == 0
}

# Two blocks leave the canonical one ambiguous.
test_agents_two_blocks if {
  findings := policy.deny with input as data.fixtures.agents_two_blocks
  profile(findings) == {
    ["PD-013", "noncompliant", 0, "AGENTS.md does not carry exactly one spelling block between <!-- typos-config-builder:agents-md:start --> and <!-- typos-config-builder:agents-md:end -->"],
  }
}

test_below_floor if {
  findings := policy.deny with input as data.fixtures.below_floor
  profile(findings) == {
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe pins typos-config-builder v0.1.2, below the floor v0.1.3"],
  }
}

# A branch moves, so it is not an immutable release.
test_branch_pin if {
  findings := policy.deny with input as data.fixtures.branch_pin
  profile(findings) == {
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe pins typos-config-builder to \"main\", which is not a release tag; pin one at or above v0.1.3"],
  }
}

test_ci_direct_typos if {
  findings := policy.deny with input as data.fixtures.ci_direct_typos
  profile(findings) == {
    ["PD-010", "noncompliant", 0, "job \"spelling\" runs typos directly (Run typos); run make spelling, whose gate owns Typos and never drift-checks"],
  }
}

test_ci_drift_builder if {
  findings := policy.deny with input as data.fixtures.ci_drift_builder
  profile(findings) == {
    ["PD-010", "noncompliant", 0, "job \"spelling\" drift-checks typos.toml with typos-config-builder --check (Check typos.toml drift); run make spelling, whose gate owns Typos and never drift-checks"],
  }
}

test_ci_drift_git_diff if {
  findings := policy.deny with input as data.fixtures.ci_drift_git_diff
  profile(findings) == {
    ["PD-010", "noncompliant", 0, "job \"spelling\" drift-checks typos.toml with git diff (Check typos.toml is current); run make spelling, whose gate owns Typos and never drift-checks"],
  }
}

test_ci_legacy_script if {
  findings := policy.deny with input as data.fixtures.ci_legacy_script
  profile(findings) == {
    ["PD-010", "noncompliant", 0, "job \"spelling\" runs vendored spelling machinery (step 1); run make spelling, whose gate owns Typos and never drift-checks"],
  }
}

test_ci_legacy_target if {
  findings := policy.deny with input as data.fixtures.ci_legacy_target
  profile(findings) == {
    ["PD-010", "noncompliant", 0, "job \"spelling\" runs a legacy spelling helper target (step 1); run make spelling, whose gate owns Typos and never drift-checks"],
  }
}

# A workflow that cannot be decoded is indeterminate, never passed.
test_ci_malformed if {
  findings := policy.deny with input as data.fixtures.ci_malformed
  profile(findings) == {
    ["PD-010", "indeterminate", 0, ".github/workflows/broken.yml could not be decoded: invalid YAML: while parsing a flow node\nexpected the node content, but found '<stream end>'\n  in \"<unicode string>\", line 2, column 1:\n    \n    ^ (line: 2)"],
  }
}

# An undecodable workflow might run typos, so the repository's scope is unknown, never passed.
test_ci_malformed_only if {
  findings := policy.deny with input as data.fixtures.ci_malformed_only
  profile(findings) == {
    ["PD-010", "indeterminate", 0, ".github/workflows/broken.yml could not be decoded, so whether the repository gates spelling is unknown: invalid YAML: while parsing a flow node\nexpected the node content, but found '<stream end>'\n  in \"<unicode string>\", line 2, column 1:\n    \n    ^ (line: 2)"],
  }
}

test_ci_typos_action if {
  findings := policy.deny with input as data.fixtures.ci_typos_action
  profile(findings) == {
    ["PD-010", "noncompliant", 0, "job \"spelling\" runs the crate-ci/typos action (Typos); run make spelling instead"],
  }
}

# The canonical gate: uvx, a release at the floor, a binding status, and every file in place.
test_compliant if {
  findings := policy.deny with input as data.fixtures.compliant
  count(findings) == 0
}

# The default command renders typos.toml but neither runs Typos nor checks phrases.
test_default_command if {
  findings := policy.deny with input as data.fixtures.default_command
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "no recipe reachable from \"spelling\" runs typos-config-builder gate"],
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe runs typos-config-builder without gate; gate regenerates typos.toml, runs Typos, and checks phrases in one step"],
  }
}

# The gate may run from a prerequisite of the spelling target.
test_delegated if {
  findings := policy.deny with input as data.fixtures.delegated
  count(findings) == 0
}

# The builder runs its own pinned Typos; a second, direct run is the legacy shape.
test_direct_typos if {
  findings := policy.deny with input as data.fixtures.direct_typos
  profile(findings) == {
    ["PD-007", "noncompliant", 4, "\"spelling\"-path recipe runs typos directly; gate runs the builder's pinned Typos"],
  }
}

# The 0.1.x design regenerates typos.toml on every run and never drift-checks it.
test_drift_check if {
  findings := policy.deny with input as data.fixtures.drift_check
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "no recipe reachable from \"spelling\" runs typos-config-builder gate"],
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe drift-checks typos.toml with --check; gate regenerates it from the live dictionary instead"],
  }
}

# A line that only prints `typos` is a mention, not a run.
test_echo_mention if {
  findings := policy.deny with input as data.fixtures.echo_mention
  count(findings) == 0
}

# Git reads braces literally, so a brace list ignores neither cache file.
test_gitignore_braces if {
  findings := policy.deny with input as data.fixtures.gitignore_braces
  profile(findings) == {
    ["PD-011", "noncompliant", 0, ".gitignore does not ignore .typos-oxendict-base.json, the builder's untracked cache"],
    ["PD-011", "noncompliant", 0, ".gitignore does not ignore .typos-oxendict-base.toml, the builder's untracked cache"],
  }
}

# A glob that ignores the cache counts, as Git applies it.
test_gitignore_glob if {
  findings := policy.deny with input as data.fixtures.gitignore_glob
  count(findings) == 0
}

test_gitignore_missing if {
  findings := policy.deny with input as data.fixtures.gitignore_missing
  profile(findings) == {
    ["PD-011", "noncompliant", 0, ".gitignore is missing; it must list .typos-oxendict-base.json and .typos-oxendict-base.toml"],
  }
}

# Git lets the last matching pattern decide, so a later negation unignores the cache.
test_gitignore_negated if {
  findings := policy.deny with input as data.fixtures.gitignore_negated
  profile(findings) == {
    ["PD-011", "noncompliant", 0, ".gitignore does not ignore .typos-oxendict-base.json, the builder's untracked cache"],
  }
}

test_gitignore_none_listed if {
  findings := policy.deny with input as data.fixtures.gitignore_none_listed
  profile(findings) == {
    ["PD-011", "noncompliant", 0, ".gitignore does not ignore .typos-oxendict-base.json, the builder's untracked cache"],
    ["PD-011", "noncompliant", 0, ".gitignore does not ignore .typos-oxendict-base.toml, the builder's untracked cache"],
  }
}

test_gitignore_partial if {
  findings := policy.deny with input as data.fixtures.gitignore_partial
  profile(findings) == {
    ["PD-011", "noncompliant", 0, ".gitignore does not ignore .typos-oxendict-base.toml, the builder's untracked cache"],
  }
}

# A root-anchored `.gitignore` line names the same file.
test_gitignore_rooted if {
  findings := policy.deny with input as data.fixtures.gitignore_rooted
  count(findings) == 0
}

test_legacy_targets if {
  findings := policy.deny with input as data.fixtures.legacy_targets
  profile(findings) == {
    ["PD-008", "noncompliant", 5, "Makefile defines the legacy \"spelling-helper-test\" helper target; gate replaces it"],
    ["PD-008", "noncompliant", 8, "Makefile defines the legacy \"spelling-phrase-check\" helper target; gate replaces it"],
    ["PD-008", "noncompliant", 11, "Makefile defines the legacy \"spelling-config\" helper target; gate replaces it"],
  }
}

test_legacy_variables if {
  findings := policy.deny with input as data.fixtures.legacy_variables
  profile(findings) == {
    ["PD-008", "noncompliant", 1, "Makefile assigns TYPOS_VERSION; the builder pins its own Typos and dependencies"],
    ["PD-008", "noncompliant", 2, "Makefile assigns PATHSPEC_VERSION; the builder pins its own Typos and dependencies"],
    ["PD-008", "noncompliant", 3, "Makefile assigns TYPOS_CONFIG_BUILDER_COMMIT; the builder pins its own Typos and dependencies"],
    ["PD-008", "noncompliant", 4, "Makefile assigns TYPOS_CONFIG_BUILDER_REV; the builder pins its own Typos and dependencies"],
    ["PD-008", "noncompliant", 5, "Makefile assigns TYPOS_CONFIG_BUILDER_REVISION; the builder pins its own Typos and dependencies"],
    ["PD-008", "noncompliant", 6, "Makefile assigns TYPOS_CONFIG_BUILDER_SHA; the builder pins its own Typos and dependencies"],
  }
}

test_no_gate if {
  findings := policy.deny with input as data.fixtures.no_gate
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "no recipe reachable from \"spelling\" runs typos-config-builder gate"],
  }
}

test_no_makefile if {
  findings := policy.deny with input as data.fixtures.no_makefile
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "root Makefile is missing; a \"spelling\" target must run typos-config-builder gate"],
  }
}

test_no_spelling_target if {
  findings := policy.deny with input as data.fixtures.no_spelling_target
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "the \"spelling\" target is absent; it must run typos-config-builder gate"],
  }
}

# A repository with no spelling setup is out of scope.
test_not_applicable if {
  findings := policy.deny with input as data.fixtures.not_applicable
  count(findings) == 0
}

test_other_repository if {
  findings := policy.deny with input as data.fixtures.other_repository
  profile(findings) == {
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe pins git+https://github.com/example/typos-config-builder.git@v0.1.3, not the github.com/leynos/typos-config-builder repository"],
  }
}

# An overlay that cannot be decoded is indeterminate, never passed.
test_overlay_malformed if {
  findings := policy.deny with input as data.fixtures.overlay_malformed
  profile(findings) == {
    ["PD-012", "indeterminate", 0, "typos.local.toml could not be decoded: invalid TOML: Invalid value (at end of document)"],
  }
}

test_overlay_missing if {
  findings := policy.deny with input as data.fixtures.overlay_missing
  profile(findings) == {
    ["PD-012", "noncompliant", 0, "typos.local.toml is missing; the gate needs a schema 1 overlay, even an empty one"],
  }
}

test_overlay_no_schema if {
  findings := policy.deny with input as data.fixtures.overlay_no_schema
  profile(findings) == {
    ["PD-012", "noncompliant", 0, "typos.local.toml declares schema none; the builder reads schema 1"],
  }
}

test_overlay_schema_2 if {
  findings := policy.deny with input as data.fixtures.overlay_schema_2
  profile(findings) == {
    ["PD-012", "noncompliant", 0, "typos.local.toml declares schema 2; the builder reads schema 1"],
  }
}

# The `${VAR}` reference form is unresolved in the same way as `$(VAR)`.
test_pin_unresolved_brace if {
  findings := policy.deny with input as data.fixtures.pin_unresolved_brace
  profile(findings) == {
    ["PD-007", "indeterminate", 9, "\"spelling\"-path recipe pins typos-config-builder with unresolved Make variables (git+https://github.com/leynos/typos-config-builder.git@${BUILDER_VERSION}); the release cannot be proven"],
  }
}

# A pin behind a conditionally assigned variable names no release the policy can read: unknown, not failed.
test_pin_unresolved_paren if {
  findings := policy.deny with input as data.fixtures.pin_unresolved_paren
  profile(findings) == {
    ["PD-007", "indeterminate", 9, "\"spelling\"-path recipe pins typos-config-builder with unresolved Make variables (git+https://github.com/leynos/typos-config-builder.git@$(BUILDER_VERSION)); the release cannot be proven"],
  }
}

# A commit is immutable but not a release, and cannot be compared with the floor.
test_sha_pin if {
  findings := policy.deny with input as data.fixtures.sha_pin
  profile(findings) == {
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe pins typos-config-builder to commit d6da92f02240a79a945c835f69bdd08a888da1d0; pin a release tag at or above v0.1.3"],
  }
}

# `|| true` masks the gate's status.
test_soft_skip if {
  findings := policy.deny with input as data.fixtures.soft_skip
  profile(findings) == {
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe soft-skips typos-config-builder gate; its exit status cannot fail the target"],
  }
}

test_unpinned if {
  findings := policy.deny with input as data.fixtures.unpinned
  profile(findings) == {
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe runs typos-config-builder without pinning a release; run it with uvx --from the tagged repository"],
  }
}

# A builder hidden behind an unresolved variable cannot be proven.
test_unresolved if {
  findings := policy.deny with input as data.fixtures.unresolved
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "no recipe reachable from \"spelling\" provably runs typos-config-builder gate; unresolved Make variables: BUILDER"],
  }
}

# cuprum's shape: uv tool run through variables, a `?=` version, a continuation line, and a conditional environment prefix.
test_uv_tool_run if {
  findings := policy.deny with input as data.fixtures.uv_tool_run
  count(findings) == 0
}

test_vendored if {
  findings := policy.deny with input as data.fixtures.vendored
  profile(findings) == {
    ["PD-009", "noncompliant", 0, "scripts/generate_typos_config.py is vendored spelling machinery; typos-config-builder owns generation and phrase checks"],
    ["PD-009", "noncompliant", 0, "scripts/tests/test_typos_rollout_check.py is vendored spelling machinery; typos-config-builder owns generation and phrase checks"],
    ["PD-009", "noncompliant", 0, "scripts/typos_rollout_check.py is vendored spelling machinery; typos-config-builder owns generation and phrase checks"],
  }
}

# Vendored machinery alone makes the repository a subject.
test_vendored_only if {
  findings := policy.deny with input as data.fixtures.vendored_only
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "root Makefile is missing; a \"spelling\" target must run typos-config-builder gate"],
    ["PD-009", "noncompliant", 0, "scripts/typos_rollout.py is vendored spelling machinery; typos-config-builder owns generation and phrase checks"],
    ["PD-011", "noncompliant", 0, ".gitignore is missing; it must list .typos-oxendict-base.json and .typos-oxendict-base.toml"],
    ["PD-012", "noncompliant", 0, "typos.local.toml is missing; the gate needs a schema 1 overlay, even an empty one"],
    ["PD-013", "noncompliant", 0, "AGENTS.md is missing; it must carry typos-config-builder's spelling block between its markers"],
  }
}

# An included Makefile may define anything, so the closure is not proven.
test_with_include if {
  findings := policy.deny with input as data.fixtures.with_include
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "Makefile includes other files; the spelling recipes cannot be proven"],
  }
}

# The floor is a parameter: raising it past the pinned release fails the gate.
test_raised_floor_rejects_the_pinned_release if {
  findings := policy.deny with input as data.fixtures.compliant with data.parameters.builder_floor as "v0.2.0"
  profile(findings) == {
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe pins typos-config-builder v0.1.3, below the floor v0.2.0"],
  }
}

# Another package's envelope is refused rather than read.
test_wrong_kind_is_indeterminate if {
  findings := policy.deny with input as object.union(data.fixtures.compliant, {"kind": "policy-input/other"})
  profile(findings) == {
    ["EN-001", "indeterminate", 0, "policy input is not a policy-input/spelling-config-baseline envelope at schema version 1"],
  }
}

# Each pin compares with the newest published text at or below it.
test_a_pin_compares_with_the_newest_text_at_or_below_it if {
  blocks := {"v0.1.3": data.parameters.agents_md_blocks["v0.1.3"], "v0.2.0": "## Spelling\n\nA later text."}
  findings := policy.deny with input as data.fixtures.above_floor with data.parameters.agents_md_blocks as blocks
  profile(findings) == {
    ["PD-013", "noncompliant", 0, "AGENTS.md's spelling block differs from typos-config-builder v0.2.0's docs/agents-md-spelling.md; copy it verbatim"],
  }
}

# A pin older than every published text compares with the earliest.
test_a_pin_older_than_every_text_compares_with_the_earliest if {
  blocks := {"v0.1.3": data.parameters.agents_md_blocks["v0.1.3"], "v0.2.0": "## Spelling\n\nA later text."}
  findings := policy.deny with input as data.fixtures.below_floor with data.parameters.agents_md_blocks as blocks
  profile(findings) == {
    ["PD-007", "noncompliant", 3, "\"spelling\"-path recipe pins typos-config-builder v0.1.2, below the floor v0.1.3"],
  }
}

# A floor that is not a release is named, not compared with every pin.
test_a_malformed_floor_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.compliant with data.parameters.builder_floor as "v0.2"
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "the builder_floor \"v0.2\" parameter is not a vMAJOR.MINOR.PATCH release, so it cannot be compared"],
  }
}

# A text keyed by something other than a release is named, and the others still compare.
test_a_malformed_text_key_is_indeterminate if {
  blocks := {"v0.1.3": data.parameters.agents_md_blocks["v0.1.3"], "latest": "## Spelling\n\nA later text."}
  findings := policy.deny with input as data.fixtures.compliant with data.parameters.agents_md_blocks as blocks
  profile(findings) == {
    ["PD-013", "indeterminate", 0, "the agents_md_blocks key \"latest\" parameter is not a vMAJOR.MINOR.PATCH release, so it cannot be compared"],
  }
}

# A gate whose pin cannot be proven compares with the newest published text.
test_an_unproven_pin_compares_with_the_newest_text if {
  blocks := {"v0.1.3": data.parameters.agents_md_blocks["v0.1.3"], "v0.2.0": "## Spelling\n\nA later text."}
  findings := policy.deny with input as data.fixtures.unpinned with data.parameters.agents_md_blocks as blocks
  some finding in findings
  finding.rule_id == "PD-013"
  finding.msg == "AGENTS.md's spelling block differs from typos-config-builder v0.2.0's docs/agents-md-spelling.md; copy it verbatim"
}

# Without any published text the block cannot be compared, so it is not passed.
test_no_configured_text_is_indeterminate if {
  findings := policy.deny with input as data.fixtures.compliant with data.parameters.agents_md_blocks as {}
  profile(findings) == {
    ["PD-013", "indeterminate", 0, "no canonical AGENTS.md spelling block is configured; the block cannot be compared"],
  }
}

# -- PD-014: the builder's interpreter -----------------------------------------

# `--python=3.15` is above the floor.
test_python_equals_form if {
  findings := policy.deny with input as data.fixtures.python_equals_form
  count(findings) == 0
}

# `-p 3.14` is the short form of the same option.
test_python_short_flag if {
  findings := policy.deny with input as data.fixtures.python_short_flag
  count(findings) == 0
}

# A managed-install request names its version.
test_python_free_threaded if {
  findings := policy.deny with input as data.fixtures.python_free_threaded
  count(findings) == 0
}

# A variable with one assignment is expanded before the version is read.
test_python_variable if {
  findings := policy.deny with input as data.fixtures.python_variable
  count(findings) == 0
}

# `env -u NAME` only unsets a variable, so it may prefix the runner.
test_env_unset_prefix if {
  findings := policy.deny with input as data.fixtures.env_unset_prefix
  count(findings) == 0
}

# The prefix does not hide an old interpreter from the floor.
test_env_unset_prefix_old if {
  findings := policy.deny with input as data.fixtures.env_unset_prefix_old
  profile(findings) == {
    ["PD-014", "noncompliant", 4, "\"spelling\"-path recipe runs typos-config-builder under Python 3.12, below the floor 3.14"],
  }
}

# A uv runner located by `$(shell command -v uv ...)` is the runner word.
test_uv_shell_lookup if {
  findings := policy.deny with input as data.fixtures.uv_shell_lookup
  count(findings) == 0
}

# Once resolved, the runner is judged like any other: no --python fails PD-014.
test_uvx_shell_lookup_absent if {
  findings := policy.deny with input as data.fixtures.uvx_shell_lookup_absent
  profile(findings) == {
    ["PD-014", "noncompliant", 4, "\"spelling\"-path recipe runs typos-config-builder without --python; the builder needs Python 3.14 or later, and a UV_PYTHON from a CI matrix can hand it an older one"],
  }
}

# Any other `$(shell ...)` value cannot be read, so the verdict is unknown.
test_other_shell_lookup if {
  findings := policy.deny with input as data.fixtures.other_shell_lookup
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "no recipe reachable from \"spelling\" provably runs typos-config-builder gate; unresolved Make variables: $(shell ...)"],
  }
}

# `env` with environment assignments only changes the environment of the runner.
test_env_assignment_prefix if {
  findings := policy.deny with input as data.fixtures.env_assignment_prefix
  count(findings) == 0
}

# The prefix does not hide a missing --python from PD-014.
test_env_assignment_prefix_old if {
  findings := policy.deny with input as data.fixtures.env_assignment_prefix_old
  profile(findings) == {
    ["PD-014", "noncompliant", 5, "\"spelling\"-path recipe runs typos-config-builder without --python; the builder needs Python 3.14 or later, and a UV_PYTHON from a CI matrix can hand it an older one"],
  }
}

# `$(if $(wildcard PATH),PATH,uv)` yields `uv` either way, so it is the runner word.
test_uv_wildcard_lookup if {
  findings := policy.deny with input as data.fixtures.uv_wildcard_lookup
  count(findings) == 0
}

# A fallback other than the tool word proves nothing about the runner.
test_wildcard_lookup_other_fallback if {
  findings := policy.deny with input as data.fixtures.wildcard_lookup_other_fallback
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "no recipe reachable from \"spelling\" runs typos-config-builder gate"],
  }
}

# A branch that reads another variable proves nothing: its value could hold a command.
test_wildcard_lookup_variable_branch if {
  findings := policy.deny with input as data.fixtures.wildcard_lookup_variable_branch
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "no recipe reachable from \"spelling\" runs typos-config-builder gate"],
  }
}

# The located branch must name the same tool as the fallback.
test_wildcard_lookup_mismatched_branch if {
  findings := policy.deny with input as data.fixtures.wildcard_lookup_mismatched_branch
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "no recipe reachable from \"spelling\" runs typos-config-builder gate"],
  }
}

# `$(or $(shell command -v uv ...),PATH)` is the runner word either way.
test_uv_or_lookup if {
  findings := policy.deny with input as data.fixtures.uv_or_lookup
  count(findings) == 0
}

# A fallback other than a path ending in the tool proves nothing about the runner.
test_or_lookup_other_fallback if {
  findings := policy.deny with input as data.fixtures.or_lookup_other_fallback
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "no recipe reachable from \"spelling\" provably runs typos-config-builder gate; unresolved Make variables: $(shell ...)"],
  }
}

# The fallback must end in the tool the lookup names.
test_or_lookup_mismatched_fallback if {
  findings := policy.deny with input as data.fixtures.or_lookup_mismatched_fallback
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "no recipe reachable from \"spelling\" provably runs typos-config-builder gate; unresolved Make variables: $(shell ...)"],
  }
}

# A quoted runner word (`"$(UV)" tool run`) is still the runner.
test_uv_quoted_runner if {
  findings := policy.deny with input as data.fixtures.uv_quoted_runner
  count(findings) == 0
}

# An unclosed quote makes one word of the whole command, which is no runner.
test_uv_unbalanced_quote if {
  findings := policy.deny with input as data.fixtures.uv_unbalanced_quote
  profile(findings) == {
    ["PD-007", "noncompliant", 0, "no recipe reachable from \"spelling\" runs typos-config-builder gate"],
  }
}

# The quotes do not hide a missing --python from PD-014.
test_uv_quoted_runner_old if {
  findings := policy.deny with input as data.fixtures.uv_quoted_runner_old
  profile(findings) == {
    ["PD-014", "noncompliant", 5, "\"spelling\"-path recipe runs typos-config-builder without --python; the builder needs Python 3.14 or later, and a UV_PYTHON from a CI matrix can hand it an older one"],
  }
}

# A fallback that may run something else than uv proves nothing about the runner.
test_shell_lookup_other_fallback if {
  findings := policy.deny with input as data.fixtures.shell_lookup_other_fallback
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "no recipe reachable from \"spelling\" provably runs typos-config-builder gate; unresolved Make variables: $(shell ...)"],
  }
}

# The fallback must name the same tool as the lookup: uvx is not uv.
test_shell_lookup_mismatched_fallback if {
  findings := policy.deny with input as data.fixtures.shell_lookup_mismatched_fallback
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "no recipe reachable from \"spelling\" provably runs typos-config-builder gate; unresolved Make variables: $(shell ...)"],
  }
}

# An escape in the printf format can change the output, so it proves nothing.
test_shell_lookup_escaped_fallback if {
  findings := policy.deny with input as data.fixtures.shell_lookup_escaped_fallback
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "no recipe reachable from \"spelling\" provably runs typos-config-builder gate; unresolved Make variables: $(shell ...)"],
  }
}

# GNU Make accepts brace delimiters and a tab after `shell`; both stay unreadable.
test_shell_brace_form if {
  findings := policy.deny with input as data.fixtures.shell_brace_form
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "no recipe reachable from \"spelling\" provably runs typos-config-builder gate; unresolved Make variables: $(shell ...)"],
  }
}

test_shell_tab_form if {
  findings := policy.deny with input as data.fixtures.shell_tab_form
  profile(findings) == {
    ["PD-007", "indeterminate", 0, "no recipe reachable from \"spelling\" provably runs typos-config-builder gate; unresolved Make variables: $(shell ...)"],
  }
}

# A runner that names no interpreter takes whatever UV_PYTHON says.
test_python_absent if {
  findings := policy.deny with input as data.fixtures.python_absent
  profile(findings) == {
    ["PD-014", "noncompliant", 3, "\"spelling\"-path recipe runs typos-config-builder without --python; the builder needs Python 3.14 or later, and a UV_PYTHON from a CI matrix can hand it an older one"],
  }
}

# Python 3.12 is below the floor.
test_python_too_old if {
  findings := policy.deny with input as data.fixtures.python_too_old
  profile(findings) == {
    ["PD-014", "noncompliant", 3, "\"spelling\"-path recipe runs typos-config-builder under Python 3.12, below the floor 3.14"],
  }
}

# The same holds when the old version arrives through a variable.
test_python_variable_old if {
  findings := policy.deny with input as data.fixtures.python_variable_old
  profile(findings) == {
    ["PD-014", "noncompliant", 4, "\"spelling\"-path recipe runs typos-config-builder under Python 3.12, below the floor 3.14"],
  }
}

# `python3` names no version to compare.
test_python_non_version if {
  findings := policy.deny with input as data.fixtures.python_non_version
  profile(findings) == {
    ["PD-014", "indeterminate", 3, "\"spelling\"-path recipe names the builder's interpreter \"python3\", which is not a version the policy can compare"],
  }
}

# A variable the Makefile never assigns cannot be proven.
test_python_unresolved if {
  findings := policy.deny with input as data.fixtures.python_unresolved
  profile(findings) == {
    ["PD-014", "indeterminate", 3, "\"spelling\"-path recipe names the builder's interpreter with unresolved Make variables ($(CI_PYTHON)); the version cannot be proven"],
  }
}

# A quoted `>=` request is a version at the floor.
test_python_range if {
  findings := policy.deny with input as data.fixtures.python_range
  count(findings) == 0
}

# A backslash-newline inside an option is removed by the shell, not turned into a space.
test_python_continued if {
  findings := policy.deny with input as data.fixtures.python_continued
  count(findings) == 0
}

# A fully quoted option reaches the shell as the same option.
test_python_quoted_option if {
  findings := policy.deny with input as data.fixtures.python_quoted_option
  count(findings) == 0
}

test_gitignore_generated if {
  findings := policy.deny with input as data.fixtures.gitignore_generated
  profile(findings) == {
    ["PD-011", "noncompliant", 0, ".gitignore ignores typos.toml, which must be committed"],
  }
}

test_gitignore_reincluded if {
  findings := policy.deny with input as data.fixtures.gitignore_reincluded
  count(findings) == 0
}
