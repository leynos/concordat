# TP-001 to TP-004: tests and linters run in parallel unless a named exemption
# says what they share.
#
# The Python envelope read every test and lint command of the root Makefile (and
# the files it includes, with its variables resolved statically) and of every
# workflow and composite action, the serial groups of `.config/nextest.toml`,
# the `#[serial]` attributes of the Rust sources, and the pytest and pylint
# configuration. This policy decides what those facts mean:
#
# - TP-001: a pytest run without xdist workers (`-n`, from the command line,
#   `PYTEST_ADDOPTS` or the configuration's `addopts`);
# - TP-002: a Rust serial lane: `--test-threads=1`, `NEXTEST_TEST_THREADS=1`,
#   or a nextest test group or profile limited to one thread;
# - TP-003: `#[serial]` without a key is never compliant; a keyed
#   `#[serial(name)]` needs a "stays serial because" comment within three lines
#   above it, or an exemption;
# - TP-004: a pylint run without `--jobs` where the configuration sets no
#   `jobs`.
#
# An exemption names the repository, the site and a reason; a blank reason
# voids it. A site is `Makefile:<target>`, `<workflow path>:<job>`,
# `.config/nextest.toml:<group>` or `.config/nextest.toml:profile.<name>`; for
# TP-003 it is the source path or `serial(<key>)`. TP-005 reports evidence the
# reader could not establish, and an unresolved command is indeterminate under
# its own rule id.
#
# Findings carry the configured severity, which defaults to `warning` so the
# package ships as a survey; an envelope defect is always an error.
package canon.lint_rules.test_parallelism

import rego.v1

finding(id, severity, verdict, path, msg) := {
	"rule_id": id,
	"severity": severity,
	"verdict": verdict,
	"path": path,
	"line": 0,
	"msg": msg,
}

envelope_ok if {
	input.schema_version == 1
	input.kind == "policy-input/test-parallelism"
	is_array(input.uses)
	is_array(input.serial_files)
	is_array(input.problems)
	is_object(input.config)
}

default severity := "warning"

severity := data.parameters.severity

default exemptions := []

exemptions := data.parameters.exemptions

repository_name := input.repository.name

# -- exemptions ----------------------------------------------------------------

exempt(site) if {
	some entry in exemptions
	entry.repository == repository_name
	entry.site == site
	trim_space(entry.reason) != ""
}

site_path(site) := split(site, ":")[0]

# -- envelope --------------------------------------------------------------------

deny contains finding("EN-001", "error", "indeterminate", "", msg) if {
	not envelope_ok
	msg := "policy input is not a policy-input/test-parallelism envelope at schema version 1"
}

deny contains finding("TP-005", severity, "indeterminate", "", msg) if {
	envelope_ok
	some problem in input.problems
	msg := sprintf("the test-parallelism audit could not read part of the checkout: %s", [problem])
}

# -- commands ------------------------------------------------------------------

rule_ids := {
	"pytest": "TP-001",
	"serial-lane": "TP-002",
	"pylint": "TP-004",
}

advice := {
	"pytest": "run pytest under xdist, for example `-n auto` (or `-n $(PYTEST_XDIST_WORKERS)`), or name an exemption with the shared resource that forces serial runs",
	"serial-lane": "remove the single-thread cap, or name an exemption with the shared resource it protects",
	"pylint": "pass `--jobs 0` (or set `jobs = 0` in the pylint configuration), or name an exemption",
}

deny contains finding(rule_ids[use.kind], severity, "noncompliant", site_path(use.site), msg) if {
	envelope_ok
	some use in input.uses
	use.state == "serial"
	not exempt(use.site)
	msg := sprintf("%s runs serially at %s (%s): `%s`; %s", [use.kind, use.site, use.detail, use.command, advice[use.kind]])
}

deny contains finding(rule_ids[use.kind], severity, "indeterminate", site_path(use.site), msg) if {
	envelope_ok
	some use in input.uses
	use.state == "unresolved"
	not exempt(use.site)
	msg := sprintf("%s at %s holds a word the audit could not resolve, so its parallelism is unknown: `%s`", [use.kind, use.site, use.command])
}

# -- TP-003: #[serial] ---------------------------------------------------------

deny contains finding("TP-003", severity, "noncompliant", file.path, msg) if {
	envelope_ok
	some file in input.serial_files
	file.unkeyed > 0
	msg := sprintf("%s has %d unkeyed `#[serial]` attribute(s); an unkeyed attribute serializes against every other one in the process, so give each a key that names the shared state, or remove it", [file.path, file.unkeyed])
}

deny contains finding("TP-003", severity, "noncompliant", file.path, msg) if {
	envelope_ok
	some file in input.serial_files
	some entry in file.keyed
	not entry.has_reason
	not exempt(file.path)
	not exempt(sprintf("serial(%s)", [entry.key]))
	msg := sprintf("%s:%d has `#[serial(%s)]` with no \"stays serial because\" comment in the three lines above it; a key alone is not a reason, so say what state the tests share, or name an exemption", [file.path, entry.line, entry.key])
}
