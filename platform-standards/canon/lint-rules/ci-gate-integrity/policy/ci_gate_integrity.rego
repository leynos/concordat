# GI-001 to GI-004: a gate that reads green without checking anything.
#
# The envelope builder reads the workflows, the Makefile and the Rust sources
# and settles each fact; the policy only turns facts into findings. The readers
# are narrow on purpose: what they cannot settle is not a finding.
package canon.lint_rules.ci_gate_integrity

import rego.v1

ENVELOPE_KIND := "policy-input/ci-gate-integrity"

finding(rule_id, level, verdict, path, line, message) := {
	"rule_id": rule_id,
	"severity": level,
	"verdict": verdict,
	"path": path,
	"line": line,
	"msg": message,
}

default severity := "warning"

severity := data.parameters.severity

known_envelope if {
	input.kind == ENVELOPE_KIND
	input.schema_version == 1
}

deny contains finding("EN-001", "error", "indeterminate", ".", 0, msg) if {
	not known_envelope
	msg := "the policy input is not a ci-gate-integrity envelope this rule knows"
}

deny contains finding("EN-001", severity, "indeterminate", ".", 0, msg) if {
	known_envelope
	some problem in input.problems
	msg := sprintf("not checked: %s", [problem])
}

deny contains finding("GI-001", severity, "noncompliant", step.path, 0, msg) if {
	known_envelope
	some step in input.soft_steps
	msg := sprintf(
		"job %s, %s: %s, so a failing gate does not fail the run",
		[step.job, step.step, step.reason],
	)
}

deny contains finding("GI-002", severity, "noncompliant", ".github", 0, msg) if {
	known_envelope
	count(input.unpinned) > 0
	listed := [sprintf("%s x%d (%s)", [reference.uses, reference.count, reference.path]) |
		some reference in input.unpinned
	]
	total := sum([reference.count | some reference in input.unpinned])
	msg := sprintf(
		"%d `uses:` reference(s) are not pinned to a full commit SHA: %s",
		[total, concat(", ", listed)],
	)
}

deny contains finding("GI-003", severity, "noncompliant", doctest.path, doctest.line, msg) if {
	known_envelope
	some doctest in input.unrun_doctests
	msg := sprintf(
		"%s has doctests, and no command in the Makefile or the workflows runs them; add `cargo test --doc`",
		[doctest.manifest],
	)
}

deny contains finding("GI-004", severity, "noncompliant", "Makefile", masked.line, msg) if {
	known_envelope
	some masked in input.masked
	msg := sprintf("target `%s`: %s", [masked.target, masked.how])
}
