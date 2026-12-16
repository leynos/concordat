# Policy tests for the tool-acquisition rule package (TA-001, TA-004 and TA-005).
#
# The fixtures are built inline from a run body, so each test names the one
# fact it changes. Every test runs under the manifest's default parameters.
package canon.lint_rules.tool_acquisition_test

import data.canon.lint_rules.tool_acquisition as policy
import rego.v1

parameters := {
	"severity": "warning",
	"exemptions": [
		{
			"repository": "leynos/example",
			"path": ".github/workflows/smoke.yml",
			"rationale": "installs the repository's own published crate to prove the release",
			"review_trigger": "review when the release job publishes prebuilt binaries",
		},
	],
}

blank_review_parameters := {
	"severity": "warning",
	"exemptions": [
		{
			"repository": "leynos/example",
			"path": ".github/workflows/ci.yml",
			"rationale": "a reason",
			"review_trigger": " ",
		},
	],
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
	fixture := envelope([
		{
			"error": null,
			"path": ".github/workflows/ci.yml",
			"parsed": {"jobs": {"lint": {"steps": [{"uses": "leynos/shared-actions/.github/actions/install-nixie@abc"}]}}},
		},
	])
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
	contains(msg, "actions/install-mdtablefix@<pin>` for mdtablefix")
	contains(msg, "actions/install-nixie@<pin>` for merman-cli")
}

test_a_git_install_names_the_repository if {
	some msg in messages(one("cargo install --git https://github.com/leynos/nixie.git"))
	contains(msg, "compiles nixie from source")
}

test_a_variable_crate_is_named_as_written if {
	some msg in messages(one("cargo install --locked \"$package\""))
	contains(msg, "compiles $package from source")
}

# -- keywords and prefixes only in command position -------------------------------

test_a_keyword_inside_an_echo_does_not_raise if {
	count(findings(one("echo if cargo install merman-cli"))) == 0
	count(findings(one("echo then cargo install merman-cli"))) == 0
	count(findings(one("printf do cargo install x"))) == 0
}

test_more_command_positions_raise if {
	profile(one("if true; then\n  :\nelif cargo install ripgrep; then :; fi")) == raised
	profile(one("while ! cargo install ripgrep; do sleep 1; done")) == raised
	profile(one("until cargo install ripgrep; do sleep 1; done")) == raised
	profile(one("case $x in\n  linux) cargo install ripgrep ;;\nesac")) == raised
}

test_assignments_and_options_after_env_raise if {
	profile(one("env CARGO_NET_RETRY=5 cargo install merman-cli")) == raised
	profile(one("env -i PATH=$PATH CARGO_HOME=/x cargo install merman-cli")) == raised
	profile(one("A=1 env B=2 cargo install merman-cli")) == raised
}

# -- a command with no operand installs nothing to consume -------------------------

test_a_bare_cargo_install_is_the_repositorys_own_crate if {
	count(findings(one("cargo install"))) == 0
	count(findings(one("cargo install --locked --force"))) == 0
}

# -- --path must stay inside the checkout --------------------------------------------

test_a_path_outside_the_checkout_is_a_consumed_tool if {
	some msg in messages(one("cargo install --path /opt/vendor/some-tool"))
	contains(msg, "compiles some-tool from source")
	profile(one("cargo install --path ../other-repo/crates/other-tool")) == raised
	profile(one("cargo install --path=../tool")) == raised
	profile(one("cargo install --path ~/src/tool")) == raised
}

test_a_path_inside_the_checkout_stays_exempt if {
	count(findings(one("cargo install --path ./crates/my-cli"))) == 0
	count(findings(one("cargo install --path crates/a..b"))) == 0
}

# -- quoted crate names keep their names -----------------------------------------------

test_a_quoted_routed_tool_is_still_reported if {
	some msg in messages(one("cargo binstall --no-confirm \"merman-cli\""))
	contains(msg, "install-nixie")
}

test_a_quoted_whitaker_tool_is_still_left_to_its_rule if {
	count(findings(one("cargo install 'cargo-dylint'"))) == 0
}

# -- a command mixing routed and unrouted tools is told how to install each ------------

test_a_mixed_command_names_a_remedy_for_every_tool if {
	some msg in messages(one("cargo install merman-cli cargo-nextest"))
	contains(msg, "actions/install-nixie@<pin>` for merman-cli")
	contains(msg, "install-tool@<pin>`")
	contains(msg, "for cargo-nextest")
}

# -- finding text from the audited repository is made printable --------------------------

test_a_control_character_in_a_step_name_is_replaced if {
	fixture := envelope([{
		"error": null,
		"path": ".github/workflows/ci.yml",
		"parsed": {"jobs": {"lint": {"steps": [{"name": "Install\u001b[2J", "run": "cargo install ripgrep"}]}}},
	}])
	some msg in messages(fixture)
	not contains(msg, "\u001b")
	contains(msg, "Install [2J")
}

# -- an exemption suppresses a finding, not a gap in the evidence ------------------------

test_an_exempt_workflow_that_cannot_be_read_stays_indeterminate if {
	fixture := envelope([{"error": "invalid YAML", "path": ".github/workflows/smoke.yml", "parsed": null}])
	profile(fixture) == {["TA-001", "warning", "indeterminate", ".github/workflows/smoke.yml"]}
}

test_an_exempt_workflow_without_jobs_stays_indeterminate if {
	fixture := envelope([{"error": null, "path": ".github/workflows/smoke.yml", "parsed": {"name": "smoke"}}])
	profile(fixture) == {["TA-001", "warning", "indeterminate", ".github/workflows/smoke.yml"]}
}

# -- shapes the reader cannot walk are indeterminate -------------------------------------

indeterminate_at(path) := {["TA-001", "warning", "indeterminate", path]}

test_a_workflow_that_decodes_to_a_scalar_or_nothing_is_indeterminate if {
	profile(envelope([{"error": null, "path": ".github/workflows/ci.yml", "parsed": "just text"}])) == indeterminate_at(".github/workflows/ci.yml")
	profile(envelope([{"error": null, "path": ".github/workflows/ci.yml", "parsed": null}])) == indeterminate_at(".github/workflows/ci.yml")
	profile(envelope([{"error": null, "path": ".github/workflows/ci.yml", "parsed": ["a"]}])) == indeterminate_at(".github/workflows/ci.yml")
}

test_malformed_jobs_and_steps_are_indeterminate if {
	path := ".github/workflows/ci.yml"
	profile(envelope([{"error": null, "path": path, "parsed": {"jobs": {"lint": "oops"}}}])) == indeterminate_at(path)
	profile(envelope([{"error": null, "path": path, "parsed": {"jobs": {"lint": {"steps": "oops"}}}}])) == indeterminate_at(path)
	profile(envelope([{"error": null, "path": path, "parsed": {"jobs": {"lint": {"steps": ["oops"]}}}}])) == indeterminate_at(path)
	profile(envelope([{"error": null, "path": path, "parsed": {"jobs": {"lint": {"steps": [{"run": ["a"]}]}}}}])) == indeterminate_at(path)
}

test_a_reusable_workflow_job_without_steps_is_readable if {
	count(findings(envelope([{"error": null, "path": ".github/workflows/ci.yml", "parsed": {"jobs": {"call": {"uses": "./.github/workflows/x.yml"}}}}]))) == 0
}

test_malformed_composite_actions_are_indeterminate if {
	path := ".github/actions/setup/action.yml"
	profile(surfaces([{"error": null, "path": path, "parsed": {"name": "x"}}], [])) == indeterminate_at(path)
	profile(surfaces([{"error": null, "path": path, "parsed": {"runs": {"steps": "oops"}}}], [])) == indeterminate_at(path)
}

test_a_node_action_without_steps_is_readable if {
	count(findings(surfaces([{"error": null, "path": ".github/actions/x/action.yml", "parsed": {"runs": {"using": "node24", "main": "index.js"}}}], []))) == 0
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

# -- TA-004: cargo-binstall installed by a route other than the shared actions ----

ta004 := {["TA-004", "warning", "noncompliant", ".github/workflows/ci.yml"]}

uses_step(step) := envelope([
	{
		"error": null,
		"path": ".github/workflows/ci.yml",
		"parsed": {"jobs": {"lint": {"steps": [step]}}},
	},
])

test_the_upstream_binstall_action_raises if {
	profile(uses_step({"name": "Binstall", "uses": "cargo-bins/cargo-binstall@8f137732cada3c067cb574fe3537fedfe2a6451d"})) == ta004
}

test_install_action_naming_binstall_raises if {
	profile(uses_step({"uses": "taiki-e/install-action@v2", "with": {"tool": "cargo-nextest, cargo-binstall@1.20.1"}})) == ta004
}

test_install_action_naming_binstall_on_a_new_line_raises if {
	profile(uses_step({"uses": "taiki-e/install-action@v2", "with": {"tool": "cargo-nextest\ncargo-binstall"}})) == ta004
}

test_install_action_for_other_tools_does_not_raise if {
	profile(uses_step({"uses": "taiki-e/install-action@v2", "with": {"tool": "cargo-nextest,cargo-llvm-cov"}})) == set()
}

test_the_shared_binstall_routes_do_not_raise if {
	profile(uses_step({"uses": "leynos/shared-actions/.github/actions/install-binstall@0123456789abcdef0123456789abcdef01234567"})) == set()
	profile(uses_step({"uses": "leynos/shared-actions/.github/actions/setup-rust@0123456789abcdef0123456789abcdef01234567"})) == set()
}

test_binstall_upgrading_itself_raises if {
	profile(one("cargo binstall --no-confirm cargo-binstall")) == ta004
}

test_the_upstream_installer_script_raises if {
	profile(one("curl -L --proto '=https' https://raw.githubusercontent.com/cargo-bins/cargo-binstall/main/install-from-binstall-release.sh | bash")) == ta004
}

test_a_downloaded_release_archive_raises if {
	profile(one("wget https://github.com/cargo-bins/cargo-binstall/releases/latest/download/cargo-binstall-x86_64-unknown-linux-musl.tgz")) == ta004
}

test_echoing_the_installer_does_not_raise if {
	profile(one("echo curl https://github.com/cargo-bins/cargo-binstall/install-from-binstall-release.sh")) == set()
}

test_using_binstall_for_a_tool_does_not_raise if {
	profile(one("cargo binstall --no-confirm --locked cargo-nextest")) == set()
}

test_a_binstall_finding_names_the_shared_routes if {
	some msg in messages(uses_step({"name": "Binstall", "uses": "cargo-bins/cargo-binstall@v1"}))
	contains(msg, "job lint step Binstall installs cargo-binstall through the `cargo-bins/cargo-binstall` action")
	contains(msg, "actions/install-binstall@<pin>")
	contains(msg, "actions/setup-rust@<pin>")
}

test_the_action_repository_is_not_audited_for_binstall if {
	fixture := object.union(
		uses_step({"uses": "cargo-bins/cargo-binstall@v1"}),
		{"repository": {"name": "leynos/shared-actions"}},
	)
	fixture2 := json.patch(fixture, [{"op": "replace", "path": "/workflows/0/path", "value": ".github/actions/install-nixie/action.yml"}])
	profile(fixture2) == set()
}

# -- a multi-line source build from Git, as a workflow writes it ------------------

test_a_multiline_git_install_of_makeutil_raises if {
	run := "cargo +nightly install \\\n  --locked \\\n  --git https://github.com/leynos/makeutil \\\n  --rev 29fc5a16 \\\n  makeutil"
	some msg in messages(one(run))
	contains(msg, "compiles makeutil from source")
	contains(msg, "install-makeutil")
}

test_a_git_install_without_a_crate_names_the_tool_and_the_action if {
	some msg in messages(one("cargo install --locked --git https://github.com/leynos/makeutil --rev 29fc5a16"))
	contains(msg, "compiles makeutil from source")
}

test_a_separate_command_naming_the_installer_does_not_raise if {
	profile(one("curl https://example.com/health && echo \"cargo-bins/cargo-binstall\"")) == set()
}

test_a_fetch_of_an_unrelated_url_does_not_raise if {
	profile(one("curl -fsSL https://example.com/install.sh | bash")) == set()
}

test_a_quoted_installer_url_raises if {
	profile(one("curl -fsSL \"https://raw.githubusercontent.com/cargo-bins/cargo-binstall/main/install-from-binstall-release.sh\" | bash")) == ta004
}

test_install_action_tools_separated_by_spaces_raise if {
	profile(uses_step({"uses": "taiki-e/install-action@v2", "with": {"tool": "cargo-nextest cargo-binstall@1.20.1"}})) == ta004
}

test_a_near_match_tool_name_does_not_raise if {
	profile(uses_step({"uses": "taiki-e/install-action@v2", "with": {"tool": "cargo-binstall-extras,my-cargo-binstall"}})) == set()
}

# -- TA-005: Mermaid CLI and its browser installed in CI ----------------------------

ta005 := {["TA-005", "error", "noncompliant", ".github/workflows/ci.yml"]}

# TA-005 blocks although the rest of the package only warns: `severity` is
# `warning` in every fixture here.
test_each_package_manager_install_of_mermaid_cli_is_an_error if {
	every command in [
		"npm install -g @mermaid-js/mermaid-cli",
		"npm i --global @mermaid-js/mermaid-cli@11.9.0",
		"sudo npm install --prefix tools @mermaid-js/mermaid-cli@^11",
		"pnpm add -g @mermaid-js/mermaid-cli",
		"pnpm --dir tools add @mermaid-js/mermaid-cli@11.9.0",
		"yarn global add @mermaid-js/mermaid-cli@11.9.0",
		"yarn add --dev @mermaid-js/mermaid-cli",
		"bun install --no-progress --global @mermaid-js/mermaid-cli@11.9.0",
		"bun add -g '@mermaid-js/mermaid-cli'",
		"bun install --global \"@mermaid-js/mermaid-cli@${MMDC_VERSION}\"",
		"corepack pnpm add -g @mermaid-js/mermaid-cli",
		"npm install mmdc@npm:@mermaid-js/mermaid-cli@11.9.0",
		"npm install github:mermaid-js/mermaid-cli#v11.9.0",
		"yarn workspace docs add @mermaid-js/mermaid-cli",
		"pnpm add -w @mermaid-js/mermaid-cli",
	] {
		profile(one(command)) == ta005
	}
}

test_each_on_demand_execution_of_mermaid_cli_is_an_error if {
	every command in [
		"npx @mermaid-js/mermaid-cli -i in.mmd -o out.svg",
		"npx --yes -p @mermaid-js/mermaid-cli@11.9.0 mmdc -i in.mmd",
		"npx --package=@mermaid-js/mermaid-cli mmdc -i in.mmd",
		"npx -y mmdc -i in.mmd",
		"npm exec --package=@mermaid-js/mermaid-cli -- mmdc -i in.mmd",
		"bun x @mermaid-js/mermaid-cli -i in.mmd",
		"bunx --bun mmdc -i in.mmd",
		"pnpm dlx @mermaid-js/mermaid-cli@11.9.0 -i in.mmd",
		"pnpm dlx mmdc -i in.mmd",
		"yarn dlx -p @mermaid-js/mermaid-cli mmdc -i in.mmd",
		"npx --cache /tmp/npm-cache mmdc --version",
		"npx mmdc -i in.mmd -p puppeteer.json",
		"npx -y @mermaid-js/mermaid-cli -i in.mmd -p puppeteer.json",
		"npm exec -- mmdc -i in.mmd -p puppeteer.json",
		"npx --cache=/tmp/npm-cache --registry https://registry.npmjs.org @mermaid-js/mermaid-cli",
		"npm --silent exec -- mmdc -i in.mmd",
		"npx -p prettier -p @mermaid-js/mermaid-cli prettier --check docs",
	] {
		profile(one(command)) == ta005
	}
}

# The step the estate carried: a continued, chained install followed by the
# browser download that broke.
test_a_chained_install_in_a_script_body_is_an_error if {
	profile(one("set -euxo pipefail\nif ! command -v mmdc; then\n  cd /tmp && bun install \\\n    --global @mermaid-js/mermaid-cli@11.9.0\nfi\nbun x @puppeteer/browsers install chrome-headless-shell\nmmdc --version")) == ta005
}

test_mermaid_cli_beside_install_nixie_is_still_an_error if {
	fixture := envelope([
		steps_at([
			{"uses": "leynos/shared-actions/.github/actions/install-nixie@0000000000000000000000000000000000000000"},
			{"name": "Install Mermaid CLI", "run": "bun install --global @mermaid-js/mermaid-cli@11.9.0"},
			{"run": "nixie --renderer merman"},
		]),
	])
	profile(fixture) == ta005
}

test_a_composite_action_install_is_an_error if {
	path := ".github/actions/diagrams/action.yml"
	fixture := surfaces([action_at(path, "npm install -g @mermaid-js/mermaid-cli")], [])
	profile(fixture) == {["TA-005", "error", "noncompliant", path]}
}

test_the_action_repository_is_audited_for_mermaid_cli if {
	path := ".github/actions/install-nixie/action.yml"
	fixture := object.union(
		surfaces([action_at(path, "npm install -g @mermaid-js/mermaid-cli")], []),
		{"repository": {"name": "leynos/shared-actions"}},
	)
	profile(fixture) == {["TA-005", "error", "noncompliant", path]}
}

test_the_mermaid_finding_names_the_step_and_the_migration if {
	some message in messages(one("npm install -g @mermaid-js/mermaid-cli"))
	every fragment in [
		".github/workflows/ci.yml job lint step Install",
		"Do not pin, repair or cache the browser install",
		"leynos/shared-actions/.github/actions/install-nixie@<pin>",
		"nixie --renderer merman",
	] {
		contains(message, fragment)
	}
}

test_mentions_and_other_packages_are_not_mermaid_cli_installs if {
	every command in [
		"nixie --renderer merman",
		"echo npm install -g @mermaid-js/mermaid-cli",
		"echo 'run; npm install -g @mermaid-js/mermaid-cli'",
		"# npm install -g @mermaid-js/mermaid-cli",
		"npm ci # not npm install @mermaid-js/mermaid-cli",
		"npm uninstall -g @mermaid-js/mermaid-cli",
		"npm view @mermaid-js/mermaid-cli version",
		"npm install @mermaid-js/mermaid-cli-extras",
		"npm install mermaid @mermaid-js/parser",
		"cat <<'DOC'\n```mermaid\ngraph TD; A-->B\n```\nDOC",
		"bun x @puppeteer/browsers install chrome-headless-shell",
		"npx puppeteer browsers install chrome && npx playwright test",
		"npx prettier --check mmdc",
		"npx prettier --check node_modules/@mermaid-js/mermaid-cli/package.json",
		"npm exec -- prettier --check node_modules/@mermaid-js/mermaid-cli/package.json",
		"npm exec -- npm view @mermaid-js/mermaid-cli version",
		"npm view install @mermaid-js/mermaid-cli",
		"bun x prettier --check mmdc",
		"npm exec -- prettier --package=@mermaid-js/mermaid-cli",
		"npx --package=prettier mmdc",
		"command -v mmdc",
	] {
		count(findings(one(command))) == 0
	}
}

# A developer's own script or Makefile is not a CI step.
test_mermaid_cli_outside_a_step_is_not_reported if {
	fixture := surfaces([], [script_at("Makefile", "tools:\n\tnpm install -g @mermaid-js/mermaid-cli\n")])
	count(findings(fixture)) == 0
}

steps_at(steps) := {
	"error": null,
	"path": ".github/workflows/ci.yml",
	"parsed": {"jobs": {"lint": {"steps": steps}}},
}

mermaid_exception := {
	"repository": "leynos/example",
	"path": ".github/workflows/ci.yml",
	"job": "lint",
	"step": "Compare with mmdc",
	"missing_behaviour": "the test asserts that output matches upstream mmdc, which Merman cannot stand in for",
	"browser_reason": "upstream mmdc renders through Chrome, and this job is the only one that runs it",
	"review_trigger": "review when the compatibility suite is retired",
}

with_exception(changes) := object.union(parameters, {"mermaid_cli_exceptions": [object.union(mermaid_exception, changes)]})

compare_step := {"name": "Compare with mmdc", "run": "npm install -g @mermaid-js/mermaid-cli@11.9.0"}

excepted(steps, changes) := {f.msg |
	some f in policy.deny with input as envelope([steps_at(steps)]) with data.parameters as with_exception(changes)
}

test_a_justified_exception_covers_its_step if {
	count(excepted([compare_step], {})) == 0
}

test_an_exception_with_a_blank_reason_covers_nothing if {
	every field in ["missing_behaviour", "browser_reason", "review_trigger"] {
		count(excepted([compare_step], {field: "  "})) == 1
	}
}

test_an_exception_without_a_reason_covers_nothing if {
	every field in ["missing_behaviour", "browser_reason", "review_trigger"] {
		incomplete := object.union(parameters, {"mermaid_cli_exceptions": [object.remove(mermaid_exception, [field])]})
		fs := policy.deny with input as envelope([steps_at([compare_step])]) with data.parameters as incomplete
		count(fs) == 1
	}
}

test_an_exception_for_another_place_covers_nothing if {
	every changes in [
		{"repository": "leynos/other"},
		{"path": ".github/workflows/release.yml"},
		{"job": "build"},
		{"step": "Install Mermaid CLI"},
	] {
		count(excepted([compare_step], changes)) == 1
	}
}

test_a_second_offending_step_is_outside_the_exception if {
	second := {"name": "Install Mermaid CLI", "run": "npx @mermaid-js/mermaid-cli --version"}
	some message in excepted([compare_step, second], {})
	count(excepted([compare_step, second], {})) == 1
	contains(message, "step Install Mermaid CLI")
}

# Two steps with one name cannot be told apart, so the exception covers neither.
test_an_exception_does_not_spread_to_a_namesake_step if {
	count(excepted([compare_step, compare_step], {})) > 0
}

test_a_file_exemption_does_not_cover_mermaid_cli if {
	path := ".github/workflows/smoke.yml"
	fixture := envelope([workflow_at(path, "npm install -g @mermaid-js/mermaid-cli")])
	profile(fixture) == {["TA-005", "error", "noncompliant", path]}
}

test_a_composite_action_exception_names_no_job if {
	path := ".github/actions/diagrams/action.yml"
	changes := {"path": path, "step": "Install"}
	fixture := surfaces([action_at(path, "npm install -g @mermaid-js/mermaid-cli")], [])
	entry := object.remove(object.union(mermaid_exception, changes), ["job"])
	fs := policy.deny with input as fixture with data.parameters as {"mermaid_cli_exceptions": [entry]}
	count(fs) == 0
	named := policy.deny with input as fixture with data.parameters as with_exception(changes)
	count(named) == 1
}

test_the_mermaid_severity_parameter_is_its_own if {
	relaxed := object.union(parameters, {"mermaid_cli_severity": "warning"})
	fs := policy.deny with input as one("npx mmdc") with data.parameters as relaxed
	{f.severity | some f in fs} == {"warning"}
}
