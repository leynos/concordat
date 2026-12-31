# FC-001: a publicly distributed Rust library says so where a consumer check can
# read it.
#
# The Python envelope reads each package manifest; this policy decides. Every
# finding is a warning while the family is piloted.
package canon.lint_rules.rust_consumer_compatibility

import rego.v1

finding(id, verdict, path, msg) := {
	"rule_id": id,
	"severity": "warning",
	"verdict": verdict,
	"path": path,
	"line": 0,
	"msg": msg,
}

envelope_ok if {
	input.schema_version == 1
	input.kind == "policy-input/rust-consumer-compatibility"
	is_array(input.crates)
	is_array(input.exceptions)
	is_array(input.unreadable)
}

exception_clauses := data.parameters.exception_clauses

public(crate) if {
	crate.is_library
	crate.publish == "registry"
}

public(crate) if {
	crate.is_library
	crate.publish == "unset"
	crate.has_table
}

# An exception holds only when every field is filled in. `review_by` is
# `YYYY-MM-DD` or empty, so dates compare as strings.
defect contains [index, "it names no package"] if {
	some index, e in input.exceptions
	e["package"] == ""
}

defect contains [index, msg] if {
	some index, e in input.exceptions
	not e.clause in exception_clauses
	msg := sprintf("%q is not a clause of this rule", [e.clause])
}

defect contains [index, "it gives no reason"] if {
	some index, e in input.exceptions
	e.reason == ""
}

defect contains [index, "it links no issue"] if {
	some index, e in input.exceptions
	not startswith(e.issue, "https://")
}

defect contains [index, "it has no review date (YYYY-MM-DD)"] if {
	some index, e in input.exceptions
	e.review_by == ""
}

defect contains [index, msg] if {
	some index, e in input.exceptions
	e["package"] != ""
	not e["package"] in {crate.name | some crate in input.crates}
	msg := sprintf("the repository has no package %q", [e["package"]])
}

defect contains [index, msg] if {
	some index, e in input.exceptions
	e.review_by != ""
	e.review_by < input.evaluated_on
	msg := sprintf("its review date %s has passed", [e.review_by])
}

defective contains index if {
	some entry in defect
	index := entry[0]
}

waived(name) if {
	some index, e in input.exceptions
	e["package"] == name
	e.clause == "FC-001"
	not index in defective
}

# Crates the clause still applies to.
judged contains crate if {
	envelope_ok
	some crate in input.crates
	not waived(crate.name)
}

deny contains finding("EN-001", "indeterminate", "", msg) if {
	not envelope_ok
	msg := "policy input is not a policy-input/rust-consumer-compatibility envelope at schema version 1"
}

deny contains finding("EN-001", "indeterminate", path, msg) if {
	envelope_ok
	some path in input.unreadable
	msg := sprintf("%s could not be read, so its package was not judged", [path])
}

deny contains finding("FC-001", "noncompliant", ".concordat", msg) if {
	envelope_ok
	some entry in defect
	msg := sprintf(
		"consumer exception %d is not in force: %s",
		[entry[0] + 1, entry[1]],
	)
}

deny contains finding("FC-001", "noncompliant", crate.path, msg) if {
	some crate in judged
	public(crate)
	not crate.has_table
	msg := sprintf(
		"%s is published to a named registry but has no [package.metadata.df12.consumer] table. Declare one",
		[crate.name],
	)
}

deny contains finding("FC-001", "noncompliant", crate.path, msg) if {
	some crate in judged
	crate.is_library
	crate.publish == "unset"
	not crate.has_table
	msg := sprintf(
		"%s is a library that leaves publish unset. Say which it is: publish = false, or a [package.metadata.df12.consumer] table",
		[crate.name],
	)
}

deny contains finding("FC-001", "noncompliant", crate.path, msg) if {
	some crate in judged
	public(crate)
	crate.rust_version == null
	msg := sprintf("%s is a public library with no rust-version", [crate.name])
}

deny contains finding("FC-001", "noncompliant", crate.path, msg) if {
	some crate in judged
	crate.publish == "never"
	crate.has_table
	msg := sprintf(
		"%s sets publish = false and also has a consumer table. Remove one",
		[crate.name],
	)
}

# The rest judge what a consumer table says about features.
deny contains finding("FC-001", "noncompliant", crate.path, msg) if {
	some crate in judged
	some exclusion in crate.features.exclusions
	exclusion.reason == ""
	msg := sprintf("%s leaves out internal feature %q without a reason", [crate.name, exclusion.feature])
}

named_features(crate) := {name | some name in crate.features.set_features} | {e.feature | some e in crate.features.exclusions}

deny contains finding("FC-001", "noncompliant", crate.path, msg) if {
	some crate in judged
	some name in named_features(crate)
	not name in {feature | some feature in crate.features.features}
	msg := sprintf("%s names a feature it does not have: %q", [crate.name, name])
}

deny contains finding("FC-001", "noncompliant", crate.path, msg) if {
	some crate in judged
	some exclusion in crate.features.exclusions
	exclusion.feature in {name | some name in crate.features.set_features}
	msg := sprintf("%s lists feature %q both as internal and in a feature set", [crate.name, exclusion.feature])
}

deny contains finding("FC-001", "noncompliant", crate.path, msg) if {
	some crate in judged
	some name in crate.features.uncovered
	msg := sprintf(
		"%s feature %q enables an optional dependency and is neither built nor internal. Add it to a feature set or to internal-features",
		[crate.name, name],
	)
}

deny contains finding("FC-001", "noncompliant", crate.path, msg) if {
	some crate in judged
	some key in crate.features.unknown_keys
	msg := sprintf("%s has an unknown consumer table key: %q", [crate.name, key])
}
