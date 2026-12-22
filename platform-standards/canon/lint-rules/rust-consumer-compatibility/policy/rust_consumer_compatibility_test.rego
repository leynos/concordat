package canon.lint_rules.rust_consumer_compatibility_test

import rego.v1

import data.canon.lint_rules.rust_consumer_compatibility as policy

features := {"features": [], "set_features": [], "exclusions": [], "uncovered": [], "unknown_keys": []}

crate := {
	"path": "Cargo.toml",
	"name": "one",
	"is_library": true,
	"publish": "unset",
	"has_table": true,
	"rust_version": "1.90",
	"features": features,
}

envelope(crates, exceptions) := {
	"schema_version": 1,
	"kind": "policy-input/rust-consumer-compatibility",
	"evaluated_on": "2027-01-01",
	"crates": crates,
	"exceptions": exceptions,
	"unreadable": [],
}

exception := {
	"package": "one",
	"clause": "FC-001",
	"reason": "Undecided.",
	"issue": "https://github.com/leynos/example/issues/1",
	"review_by": "2027-01-01",
}

undeclared := object.union(crate, {"has_table": false})

test_a_declared_library_passes if {
	count(policy.deny) == 0 with input as envelope([crate], [])
}

test_an_undeclared_library_warns if {
	found := policy.deny with input as envelope([undeclared], [])
	count(found) == 1
	some item in found
	item.severity == "warning"
}

test_an_exception_holds_on_its_review_date if {
	count(policy.deny) == 0 with input as envelope([undeclared], [exception])
}

test_an_expired_exception_reports_and_waives_nothing if {
	late := object.union(exception, {"review_by": "2026-12-31"})
	count(policy.deny) == 2 with input as envelope([undeclared], [late])
}

test_another_shape_of_input_is_indeterminate if {
	some item in policy.deny with input as {"schema_version": 2}
	item.verdict == "indeterminate"
}
