# Policy tests for the tool-acquisition rule package (TA-001).
#
# The fixtures are built inline from a run body, so each test names the one
# fact it changes. Every test runs under the manifest's default parameters.
package canon.lint_rules.tool_acquisition_test

import data.canon.lint_rules.tool_acquisition as policy
import rego.v1

parameters := {
	"severity": "warning",
	"exemptions": [{
		"repository": "leynos/example",
		"path": ".github/workflows/smoke.yml",
		"rationale": "installs the repository's own published crate to prove the release",
		"review_trigger": "review when the release job publishes prebuilt binaries",
	}],
}

blank_review_parameters := {
	"severity": "warning",
	"exemptions": [{
		"repository": "leynos/example",
		"path": ".github/workflows/ci.yml",
		"rationale": "a reason",
		"review_trigger": " ",
	}],
}

workflow_at(path, run) := {
	"error": null,
	"path": path,
	"parsed": {"jobs": {"lint": {"steps": [{"name": "Install", "run": run}]}}},
}

envelope(workflows) := {
	"schema_version": 1,
	"kind": "policy-input/whitaker-provisioning",
	"repository": {"name": "leynos/example"},
	"workflows": workflows,
	"actions": [],
	"scripts": [],
}

surfaces(actions, scripts) := {
	"schema_version": 1,
	"kind": "policy-input/whitaker-provisioning",
	"repository": {"name": "leynos/example"},
	"workflows": [],
	"actions": actions,
	"scripts": scripts,
}

action_at(path, run) := {
	"error": null,
	"path": path,
	"parsed": {"runs": {"using": "composite", "steps": [{"name": "Install", "run": run}]}},
}

script_at(path, text) := {"error": null, "path": path, "text": text}

one(run) := envelope([workflow_at(".github/workflows/ci.yml", run)])

findings(fixture) := fs if {
	fs := policy.deny with input as fixture with data.parameters as parameters
}

profile(fixture) := {[f.rule_id, f.severity, f.verdict, f.path] | some f in findings(fixture)}

messages(fixture) := {f.msg | some f in findings(fixture)}

raised := {["TA-001", "warning", "noncompliant", ".github/workflows/ci.yml"]}

# -- must raise ------------------------------------------------------------------

test_cargo_install_of_a_consumed_tool_raises if {
	profile(one("cargo install merman-cli --version 0.7.0")) == raised
}

# The anchor is the command word, not the start of the line.
test_indented_chained_install_raises if {
	profile(one("if [ -z \"$(command -v merman)\" ]; then\n  cd /tmp && cargo install merman-cli --locked\nfi")) == raised
}

test_install_after_a_keyword_raises if {
	profile(one("if cargo install ripgrep; then echo ok; fi")) == raised
}

test_install_in_a_loop_raises if {
	profile(one("for t in merman-cli nixie; do\n  cargo install \"$t\"\ndone")) == raised
}

test_continued_install_raises if {
	profile(one("cargo install \\\n  --locked \\\n  cargo-nextest")) == raised
}

test_toolchain_and_prefixes_raise if {
	profile(one("CARGO_NET_RETRY=5 sudo cargo +nightly install typos-cli")) == raised
}

test_git_install_raises if {
	profile(one("cargo install --git https://github.com/leynos/nixie --rev abc123")) == raised
}

test_exact_version_and_locked_do_not_suppress if {
	profile(one("cargo install --locked merman-cli@0.7.0")) == raised
}

# -- must not raise ----------------------------------------------------------------

test_the_repositorys_own_crate_does_not_raise if {
	count(findings(one("cargo install --path ."))) == 0
	count(findings(one("cargo install --locked --path crates/my-cli"))) == 0
	count(findings(one("cargo install --path=crates/my-cli"))) == 0
}

test_listing_the_installed_crates_does_not_raise if {
	count(findings(one("cargo install --list | grep -qx 'tool v1.0:'"))) == 0
	count(findings(one("if cargo install --list | grep -q merman-cli; then :; fi"))) == 0
}

test_echoing_the_text_does_not_raise if {
	count(findings(one("echo cargo install merman-cli"))) == 0
	count(findings(one("echo \"run: cargo install merman-cli\""))) == 0
	count(findings(one("echo 'ok; cargo install merman-cli'"))) == 0
}

test_a_comment_does_not_raise if {
	count(findings(one("# cargo install merman-cli\nmake test"))) == 0
	count(findings(one("make test # cargo install merman-cli"))) == 0
}

test_a_prebuilt_install_does_not_raise if {
	count(findings(one("cargo binstall --no-confirm ripgrep"))) == 0
	count(findings(one("cargo-binstall -y typos-cli"))) == 0
}

test_other_cargo_commands_do_not_raise if {
	count(findings(one("cargo build --release\ncargo test --workspace"))) == 0
}

test_a_uses_step_does_not_raise if {
	fixture := envelope([{
		"error": null,
		"path": ".github/workflows/ci.yml",
		"parsed": {"jobs": {"lint": {"steps": [{"uses": "leynos/shared-actions/.github/actions/install-nixie@abc"}]}}},
	}])
	count(findings(fixture)) == 0
}

# -- every surface CI could run -------------------------------------------------

test_a_composite_action_step_raises if {
	fixture := surfaces([action_at(".github/actions/setup/action.yml", "cargo install merman-cli")], [])
	profile(fixture) == {["TA-001", "warning", "noncompliant", ".github/actions/setup/action.yml"]}
}

test_a_makefile_recipe_raises if {
	fixture := surfaces([], [script_at("Makefile", "nixie:\n\t@cargo install --locked merman-cli\n\t-cargo install mdtablefix\n")])
	profile(fixture) == {["TA-001", "warning", "noncompliant", "Makefile"]}
}

test_a_script_raises if {
	fixture := surfaces([], [script_at("scripts/setup.sh", "#!/bin/sh\nset -e\ncargo install cross\n")])
	profile(fixture) == {["TA-001", "warning", "noncompliant", "scripts/setup.sh"]}
}

test_a_script_comment_or_echo_does_not_raise if {
	fixture := surfaces([], [script_at("scripts/setup.sh", "# cargo install cross\necho cargo install cross\n")])
	count(findings(fixture)) == 0
}

test_an_unreadable_script_is_indeterminate if {
	fixture := surfaces([], [{"error": "not UTF-8", "path": "scripts/setup.sh", "text": null}])
	profile(fixture) == {["TA-001", "warning", "indeterminate", "scripts/setup.sh"]}
}

test_an_unreadable_composite_action_is_indeterminate if {
	fixture := surfaces([{"error": "invalid YAML", "path": ".github/actions/setup/action.yml", "parsed": null}], [])
	profile(fixture) == {["TA-001", "warning", "indeterminate", ".github/actions/setup/action.yml"]}
}

# -- a hand-rolled prebuilt install of a tool with its own action ----------------

test_binstall_of_a_routed_tool_raises if {
	some msg in messages(one("cargo binstall --no-confirm merman-cli@${{ env.MERMAN_CLI_VERSION }}"))
	contains(msg, "by hand with `cargo binstall`")
	contains(msg, "install-nixie")
}

test_the_binstall_binary_of_a_routed_tool_raises if {
	profile(one("cargo-binstall -y --version 0.7.0 nixie")) == raised
	profile(one("cargo +stable quickinstall mdtablefix")) == raised
}

# A generic binstall is the sanctioned route.
test_binstall_of_another_tool_does_not_raise if {
	count(findings(one("cargo binstall --no-confirm cargo-nextest"))) == 0
	count(findings(one("cargo binstall --no-confirm --targets x86_64-unknown-linux-gnu cargo-llvm-cov"))) == 0
}

# -- another rule owns these tools -------------------------------------------------

test_whitaker_and_prover_tools_are_left_to_their_rules if {
	count(findings(one("cargo install --locked cargo-dylint --version 5.0.0"))) == 0
	count(findings(one("cargo install dylint-link whitaker-installer"))) == 0
	count(findings(one("cargo install --locked kani-verifier"))) == 0
}

test_a_whitaker_tool_beside_a_consumed_one_reports_only_the_consumed_one if {
	some msg in messages(one("cargo install cargo-dylint merman-cli"))
	contains(msg, "compiles merman-cli from source")
	not contains(msg, "cargo-dylint")
}

# -- the action repository's own actions -----------------------------------------------

action_repository_fixture(path) := {
	"schema_version": 1,
	"kind": "policy-input/whitaker-provisioning",
	"repository": {"name": "leynos/shared-actions"},
	"workflows": [],
	"actions": [action_at(path, "cargo binstall --no-confirm merman-cli")],
	"scripts": [],
}

test_the_action_repositorys_own_action_is_not_audited if {
	count(findings(action_repository_fixture(".github/actions/install-nixie/action.yml"))) == 0
}

test_a_local_copy_of_the_action_elsewhere_is_audited if {
	fixture := surfaces([action_at(".github/actions/install-nixie/action.yml", "cargo binstall --no-confirm merman-cli")], [])
	profile(fixture) == {["TA-001", "warning", "noncompliant", ".github/actions/install-nixie/action.yml"]}
}

# -- exemptions ----------------------------------------------------------------------

test_a_named_exemption_suppresses_the_finding if {
	fixture := envelope([workflow_at(".github/workflows/smoke.yml", "cargo install my-published-crate")])
	count(findings(fixture)) == 0
}

test_an_exemption_covers_its_own_path_only if {
	fixture := envelope([workflow_at(".github/workflows/ci.yml", "cargo install my-published-crate")])
	profile(fixture) == raised
}

test_an_exemption_for_another_repository_does_not_apply if {
	fixture := {
		"schema_version": 1,
		"kind": "policy-input/whitaker-provisioning",
		"repository": {"name": "leynos/other"},
		"workflows": [workflow_at(".github/workflows/smoke.yml", "cargo install my-published-crate")],
		"actions": [],
		"scripts": [],
	}
	profile(fixture) == {["TA-001", "warning", "noncompliant", ".github/workflows/smoke.yml"]}
}

test_an_exemption_without_a_review_trigger_is_ignored if {
	fixture := one("cargo install ripgrep")
	fs := policy.deny with input as fixture with data.parameters as blank_review_parameters
	count(fs) == 1
}

# -- the message names the route ------------------------------------------------------

test_merman_names_install_nixie if {
	some msg in messages(one("cargo install merman-cli"))
	contains(msg, "install-nixie")
	contains(msg, "merman-cli")
	contains(msg, ".github/workflows/ci.yml job lint step Install")
}

test_nixie_names_install_nixie if {
	some msg in messages(one("cargo install --locked nixie"))
	contains(msg, "install-nixie")
}

test_other_tools_name_install_tool_and_binstall if {
	some msg in messages(one("cargo install cargo-nextest"))
	contains(msg, "install-tool")
	contains(msg, "cargo binstall")
	not contains(msg, "install-nixie")
}

test_mdtablefix_names_install_mdtablefix if {
	some msg in messages(one("cargo install --locked mdtablefix"))
	contains(msg, "actions/install-mdtablefix@<pin>")
}

test_makeutil_names_install_makeutil if {
	some msg in messages(one("cargo install --git https://github.com/leynos/makeutil makeutil"))
	contains(msg, "actions/install-makeutil@<pin>")
}

test_several_routed_tools_name_each_action if {
	some msg in messages(one("cargo install merman-cli mdtablefix"))
	contains(msg, "`install-mdtablefix`")
	contains(msg, "`install-nixie`")
}

test_a_git_install_names_the_repository if {
	some msg in messages(one("cargo install --git https://github.com/leynos/nixie.git"))
	contains(msg, "compiles nixie from source")
}

test_a_quoted_crate_is_named_as_given_at_run_time if {
	some msg in messages(one("cargo install --locked \"$package\""))
	contains(msg, "compiles (a name given at run time) from source")
}

# -- fail closed ----------------------------------------------------------------------

test_an_unreadable_workflow_is_indeterminate if {
	fixture := envelope([{"error": "invalid YAML", "path": ".github/workflows/ci.yml", "parsed": null}])
	profile(fixture) == {["TA-001", "warning", "indeterminate", ".github/workflows/ci.yml"]}
}

test_a_workflow_without_jobs_is_indeterminate if {
	fixture := envelope([{"error": null, "path": ".github/workflows/ci.yml", "parsed": {"name": "ci"}}])
	profile(fixture) == {["TA-001", "warning", "indeterminate", ".github/workflows/ci.yml"]}
}

test_an_unknown_envelope_is_an_error_finding if {
	fixture := {"schema_version": 2, "kind": "policy-input/other"}
	fs := policy.deny with input as fixture with data.parameters as parameters
	{[f.rule_id, f.verdict] | some f in fs} == {["EN-001", "indeterminate"]}
}

test_no_workflows_is_compliant if {
	count(findings(envelope([]))) == 0
}
