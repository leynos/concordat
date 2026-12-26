# DF-001 to DF-009: dependency relationships the estate has recorded are
# protected by the repository's configuration and evidence.
#
# The Python envelope has already read every governed manifest and lock, decided
# for each declaration which Dependabot entry covers it and which group takes its
# published name first for each update class (document order matters; a Rego
# object keeps none), resolved locked identities, and read the repository's
# documented bounds and derived inputs. This policy only compares those facts.
# It opens nothing, runs no repository code and contacts no registry. A
# relationship applies where the repository declares every member or contracts
# to it in `.concordat`. Missing evidence is indeterminate, never compliant.
package canon.lint_rules.dependency_family_contracts

import rego.v1

finding(rule_id, verdict, path, message) := {
	"rule_id": rule_id,
	"severity": "error",
	"verdict": verdict,
	"path": path,
	"line": 0,
	"msg": message,
}

envelope_ok if {
	input.schema_version == 2
	input.kind == "policy-input/dependency-family-contracts"
	is_array(input.relationships)
	is_array(input.declarations)
	is_array(input.family_contracts)
	is_array(input.monitoring)
	is_array(input.protected_bounds)
	is_array(input.derived_inputs)
}

python_ecosystems := {"pip", "uv"}

# `pip` and `uv` are two updaters for the same Python dependency surface, so a
# catalog member recorded once matches whichever native lock the repository
# actually uses.
ecosystem_matches(declared, wanted) if {
	declared == wanted
}

ecosystem_matches(declared, wanted) if {
	declared in python_ecosystems
	wanted in python_ecosystems
}

declarations_of(pkg, ecosystem) := [d |
	some d in input.declarations
	d["package"] == pkg
	ecosystem_matches(d.ecosystem, ecosystem)
]

member_declarations(rel) := [d |
	some member in rel.members
	some d in declarations_of(member["package"], member.ecosystem)
]

# An exception may name one manifest; it then exempts that manifest's
# declarations only, so a deliberate older baseline in one workspace does not
# hide a split in another.
exempted(rel, d) if {
	some exception in input.exceptions
	exception.relationship == rel.id
	exception.manifest == null
}

exempted(rel, d) if {
	some exception in input.exceptions
	exception.relationship == rel.id
	exception.manifest == d.manifest
}

checked_declarations(rel) := [d |
	some d in member_declarations(rel)
	not exempted(rel, d)
]

# Every declaration a relationship does see is exempt, but a member with no
# declaration at all is still missing evidence: exempting the declarations that
# exist must not silence the member the repository never declared.
all_exempt(rel) if {
	count(member_declarations(rel)) > 0
	count(checked_declarations(rel)) == 0
	count(missing_members(rel)) == 0
}

contracted(rel) if {
	some identifier in input.family_contracts
	identifier == rel.id
}

relationship_exists(identifier) if {
	some rel in input.relationships
	rel.id == identifier
}

missing_members(rel) := [member |
	some member in rel.members
	count(declarations_of(member["package"], member.ecosystem)) == 0
]

applicable contains rel if {
	envelope_ok
	some rel in input.relationships
	count(checked_declarations(rel)) > 0
	every member in rel.members {
		count(declarations_of(member["package"], member.ecosystem)) > 0
	}
	not all_exempt(rel)
}

applicable contains rel if {
	envelope_ok
	some rel in input.relationships
	contracted(rel)
	not all_exempt(rel)
}

first_path(rel) := path if {
	decls := checked_declarations(rel)
	path := sort([d.manifest | some d in decls])[0]
}

uncovered(rel) := [d |
	some d in checked_declarations(rel)
	d.coverage.reason != null
]

unknown_breaking(rel) := [d |
	some d in checked_declarations(rel)
	d.coverage.breaking_update_type == null
]

# The update class a declaration's current line can be broken by. Python and
# Cargo classify a pre-1.0 bump differently, so each declaration carries its
# own answer.
breaking(d) := d.coverage.breaking_update_type

breaking_classes(rel) := {update_type |
	some d in checked_declarations(rel)
	update_type := breaking(d)
	update_type != null
}

# A family is judged in every update class its members can receive, not only
# the class that breaks its current line. A family whose members classify
# updates differently cannot be judged by one group's `update-types`, so it is
# indeterminate rather than guessed.
activation(rel, update_type) if {
	update_type in {"major", "minor", "patch"}
	count(breaking_classes(rel)) == 1
}

# Dependabot builds one job per covering `updates` entry. A declaration records
# the grouping facts of every job that can update it, not only one handling
# entry, and grouping is evaluated for every job that reaches a family member
# in the update class. A job that ignores the member for the class cannot
# update it, so it is not relevant to that class.

job_entries(rel, update_type) := {entry |
	some d in checked_declarations(rel)
	some job in d.coverage.jobs
	not job.ignored_by_update_type[update_type]
	entry := job.entry
}

job_matches(rel, update_type, entry) := [m |
	some d in checked_declarations(rel)
	some job in d.coverage.jobs
	job.entry == entry
	not job.ignored_by_update_type[update_type]
	m := job.by_update_type[update_type]
	m != null
]

job_group_keys(rel, update_type, entry) := {[m.entry, m.group] |
	some m in job_matches(rel, update_type, entry)
}

job_shared_narrow(rel, update_type, entry) if {
	count(job_matches(rel, update_type, entry)) == count(checked_declarations(rel))
	count(job_group_keys(rel, update_type, entry)) == 1
	every m in job_matches(rel, update_type, entry) {
		not m.catch_all
		# A multi-ecosystem group selection is not an entry-level narrow group:
		# it says nothing about which job selection wins when the entries' own
		# groups disagree, so it cannot clear the precedence check.
		m.selection == "single"
	}
}

shared_narrow_group(rel, update_type) if {
	entries := job_entries(rel, update_type)
	count(entries) > 0
	every entry in entries {
		job_shared_narrow(rel, update_type, entry)
	}
}

# An `ignore` rule removes one member from every update in the classes it
# lists, so a finding about one class must read only that class. Dependabot
# runs one job per covering entry and each job applies its own rules, so a
# member is held back only when every job that reaches it ignores it for the
# class; the collector records that answer per update class.
ignored_for(d, update_type) if {
	d.coverage.held_back_by_update_type[update_type]
}

# Only the members a rule leaves eligible can move, so a family needs every
# member held back to be safe; holding back some of them splits it just as a
# missing group would.
held_back(rel, update_type) := [d |
	some d in checked_declarations(rel)
	ignored_for(d, update_type)
]

partially_held_back(rel, update_type) if {
	count(held_back(rel, update_type)) > 0
	count(held_back(rel, update_type)) < count(checked_declarations(rel))
}

# Every member is held back for this class, so nothing in the family can move
# in it and no grouping finding applies to it.
fully_held_back(rel, update_type) if {
	count(checked_declarations(rel)) > 0
	count(held_back(rel, update_type)) == count(checked_declarations(rel))
}

held_back_packages(rel, update_type) := sort([d["package"] |
	some d in held_back(rel, update_type)
])

eligible_packages(rel, update_type) := sort([d["package"] |
	some d in checked_declarations(rel)
	not ignored_for(d, update_type)
])

# Every member of the relationship joins one defined multi-ecosystem group
# whose patterns take it. Dependabot then opens a single pull request for the
# group, so one CI run sees the whole relationship. That coordinates delivery;
# it does not select mutually compatible versions and establishes no ABI
# compatibility, so it is recorded as evidence for a family but never as proof
# that an independently versioned tuple is supported.
member_active_jobs(d) := [job |
	some job in d.coverage.jobs
	some update_type in {"major", "minor", "patch"}
	not job.ignored_by_update_type[update_type]
]

declaration_multi_groups(d) := {job.multi_group |
	some job in member_active_jobs(d)
	job.multi_group != null
}

shared_multi_group(rel) if {
	decls := member_declarations(rel)
	count(decls) > 0
	groups := {group |
		some d in decls
		some group in declaration_multi_groups(d)
	}
	count(groups) == 1
	every d in decls {
		count(declaration_multi_groups(d)) > 0
	}
}

# A shared multi-ecosystem group and the entry-level groups can disagree about
# which job handles a member. GitHub does not document which selection wins, so
# a family that relies on the shared group without the narrow group agreeing is
# unverified rather than protected.
unverified_precedence(rel, update_type) if {
	shared_multi_group(rel)
	activation(rel, update_type)
	not shared_narrow_group(rel, update_type)
	# A family every job holds back for this class cannot move, so which
	# selection would win never arises.
	not fully_held_back(rel, update_type)
}

deny contains finding("DF-006", "indeterminate", first_path(rel), msg) if {
	some rel in applicable
	group_family(rel)
	count(uncovered(rel)) == 0
	some update_type in {"major", "minor", "patch"}
	unverified_precedence(rel, update_type)
	msg := sprintf(
		"%s cannot be judged: its members join one multi-ecosystem group, but their entry-level groups do not all take the family for the %s update class, and Dependabot does not document which selection wins; add a narrow group for the family or record a reviewed exception",
		[rel.id, update_type],
	)
}

# A narrow group names every member for the breaking class, but another group
# takes at least one of them first, so the family still splits. Shadowing is
# judged per job: a clean narrow group in another job does not excuse a job
# that shadows the family.
some_narrow(d, update_type, entry) := [key |
	some job in d.coverage.jobs
	job.entry == entry
	not job.ignored_by_update_type[update_type]
	some m in job.matching_narrow_by_update_type[update_type]
	key := [m.entry, m.group]
]

job_narrow_matches(rel, update_type, entry, key) if {
	every d in checked_declarations(rel) {
		group_key_exists(some_narrow(d, update_type, entry), key)
	}
}

job_has_other_match(rel, update_type, entry, key) if {
	some m in job_matches(rel, update_type, entry)
	[m.entry, m.group] != key
}

narrow_keys(rel, update_type, entry) := {key |
	some d in checked_declarations(rel)
	some key in some_narrow(d, update_type, entry)
}

# A narrow group is common when it matches every member in a job and another
# group takes at least one of them first. Start from matching narrow groups,
# not selected groups: a catch-all taking every member before a narrow family
# group hides the narrow group from the selected matches even though it exists
# and is shadowed. A job whose selected group is already one shared narrow
# group is not shadowing each job separately: one shadowed job must not
# suppress the missing-group finding for another job.
job_common_narrow(rel, update_type, entry) := {key |
	some key in narrow_keys(rel, update_type, entry)
	job_narrow_matches(rel, update_type, entry, key)
	job_has_other_match(rel, update_type, entry, key)
}

common_narrow(rel, update_type) := {key |
	some entry in job_entries(rel, update_type)
	not job_shared_narrow(rel, update_type, entry)
	some key in job_common_narrow(rel, update_type, entry)
}

# A job that neither takes the family through one shared narrow group nor has
# a shadowed narrow group for it needs a narrow group of its own.
some_job_missing_narrow(rel, update_type) if {
	some entry in job_entries(rel, update_type)
	not job_shared_narrow(rel, update_type, entry)
	count(job_common_narrow(rel, update_type, entry)) == 0
}

missing_narrow(rel, update_type) if {
	some_job_missing_narrow(rel, update_type)
}

missing_narrow(rel, update_type) if {
	count(job_entries(rel, update_type)) == 0
}

group_key_exists(keys, wanted) if {
	some key in keys
	key == wanted
}

group_family(rel) if {
	rel.kind in {"family", "type-identity"}
}

group_names(rel, update_type) := sort({m.group |
	some entry in job_entries(rel, update_type)
	some m in job_matches(rel, update_type, entry)
}) if {
	count(job_entries(rel, update_type)) > 0
	some entry in job_entries(rel, update_type)
	some m in job_matches(rel, update_type, entry)
}

group_names(rel, update_type) := ["no group"] if {
	every entry in job_entries(rel, update_type) {
		count(job_matches(rel, update_type, entry)) == 0
	}
}

# A relationship that records no migration must still render its finding. Read
# the field with a default: a direct `rel.migrations` leaves the whole rule
# body undefined for the catalog entries that omit it.
migration_note(rel) := note if {
	refs := object.get(rel, "migrations", [])
	is_array(refs)
	count(refs) > 0
	note := sprintf("; migration evidence: %s", [concat(", ", refs)])
}

migration_note(rel) := "" if {
	refs := object.get(rel, "migrations", [])
	not is_array(refs)
}

migration_note(rel) := "" if {
	refs := object.get(rel, "migrations", [])
	is_array(refs)
	count(refs) == 0
}

member_list(rel) := concat(", ", sort([member["package"] |
	some member in rel.members
]))

# ---------------------------------------------------------------------------
# DF-006: facts that cannot be judged.
# ---------------------------------------------------------------------------

deny contains finding("DF-006", "indeterminate", ".", msg) if {
	not envelope_ok
	msg := "policy input is not a policy-input/dependency-family-contracts envelope at schema version 2"
}

deny contains finding("DF-006", "indeterminate", ".", msg) if {
	envelope_ok
	some problem in input.problems
	msg := sprintf("dependency facts could not be established: %s", [problem])
}

deny contains finding("DF-006", "indeterminate", ".", msg) if {
	envelope_ok
	some identifier in input.family_contracts
	not relationship_exists(identifier)
	msg := sprintf(
		"dependencies.family_contracts names %s, which the relationship data does not define",
		[identifier],
	)
}

deny contains finding("DF-006", "indeterminate", ".", msg) if {
	some rel in applicable
	locked := missing_members(rel)
	count(locked) > 0
	msg := sprintf(
		"%s is contracted but no declaration was found for %s; declare the manifest surface in .concordat or remove the contract",
		[rel.id, concat(", ", sort([member["package"] | some member in locked]))],
	)
}

deny contains finding("DF-006", "indeterminate", first_path(rel), msg) if {
	some rel in applicable
	count(uncovered(rel)) > 0
	reasons := {d.coverage.reason | some d in uncovered(rel)}
	msg := sprintf("%s cannot be judged: %s", [rel.id, concat("; ", sort(reasons))])
}

# A declaration whose own lock entry the lock cannot produce leaves the family
# indeterminate. Its requirement may still yield an update class, but a family
# judged from a requirement is not evidence that the lock resolves it.
deny contains finding("DF-006", "indeterminate", first_path(rel), msg) if {
	some rel in applicable
	broken := unresolved_identity(rel)
	count(broken) > 0
	paths := sort({d.manifest | some d in broken})
	reasons := {d.resolved.reason | some d in broken}
	msg := sprintf(
		"%s cannot be judged: the lock does not resolve %s (%s)",
		[rel.id, concat(", ", paths), concat("; ", sort(reasons))],
	)
}

deny contains finding("DF-006", "indeterminate", first_path(rel), msg) if {
	some rel in applicable
	broken := unknown_breaking(rel)
	count(broken) > 0
	paths := {d.manifest | some d in broken}
	msg := sprintf(
		"%s cannot be judged: the update class that can break the current line is unknown for %s",
		[rel.id, concat(", ", sort(paths))],
	)
}

deny contains finding("DF-006", "indeterminate", first_path(rel), msg) if {
	some rel in applicable
	group_family(rel)
	count(breaking_classes(rel)) > 1
	msg := sprintf(
		"%s: its members classify a pre-1.0 bump differently, so no single `update-types` group can protect them; split the contract by ecosystem or record a reviewed exception",
		[rel.id],
	)
}

# ---------------------------------------------------------------------------
# DF-001 / DF-003: release-family coordination per update class.
# ---------------------------------------------------------------------------

deny contains finding("DF-001", "noncompliant", first_path(rel), msg) if {
	some rel in applicable
	group_family(rel)
	count(uncovered(rel)) == 0
	count(unknown_breaking(rel)) == 0
	not shared_multi_group(rel)
	some update_type in {"major", "minor", "patch"}
	activation(rel, update_type)
	not shared_narrow_group(rel, update_type)
	not partially_held_back(rel, update_type)
	not fully_held_back(rel, update_type)
	missing_narrow(rel, update_type)
	msg := sprintf(
		"%s: the %s update class of %s is not taken together by one narrow Dependabot group ahead of the catch-all (taken by: %s); add a group for the family, or record a reviewed exception%s",
		[
			rel.id,
			update_type,
			member_list(rel),
			concat(", ", group_names(rel, update_type)),
			migration_note(rel),
		],
	)
}

# A family whose members an `ignore` rule holds back unevenly: the eligible
# ones can still advance while the held-back ones stay behind. When every
# member is held back nothing can move, so that case is not a finding.
deny contains finding("DF-001", "noncompliant", first_path(rel), msg) if {
	some rel in applicable
	group_family(rel)
	count(uncovered(rel)) == 0
	count(unknown_breaking(rel)) == 0
	some update_type in {"major", "minor", "patch"}
	activation(rel, update_type)
	partially_held_back(rel, update_type)
	msg := sprintf(
		"%s: %s is held back by a breaking-class ignore rule for the %s update class while %s can still update; hold the whole family back together or let every member move%s",
		[
			rel.id,
			concat(", ", held_back_packages(rel, update_type)),
			update_type,
			concat(", ", eligible_packages(rel, update_type)),
			migration_note(rel),
		],
	)
}

deny contains finding("DF-003", "noncompliant", first_path(rel), msg) if {
	some rel in applicable
	group_family(rel)
	count(uncovered(rel)) == 0
	count(unknown_breaking(rel)) == 0
	not shared_multi_group(rel)
	some update_type in {"major", "minor", "patch"}
	activation(rel, update_type)
	not shared_narrow_group(rel, update_type)
	not partially_held_back(rel, update_type)
	not fully_held_back(rel, update_type)
	count(common_narrow(rel, update_type)) > 0
	msg := sprintf(
		"%s: group %s matches every member for the %s update class, but another group takes one of them first (taken by: %s); move it ahead of the shadowing group%s",
		[
			rel.id,
			concat(", ", sort({key[1] | some key in common_narrow(rel, update_type)})),
			update_type,
			concat(", ", group_names(rel, update_type)),
			migration_note(rel),
		],
	)
}

# ---------------------------------------------------------------------------
# DF-007: resolved type and trait identity.
# ---------------------------------------------------------------------------

identity_edges(rel, name) := {identity |
	some d in checked_declarations(rel)
	some identity in d.resolved.member_edges[name]
}

# An exempted declaration is evidence the repository has reviewed out of this
# relationship, so its identity must not be compared with the linked one: the
# exception would otherwise fire the very finding it records.
direct_identities(rel, name) := {identity |
	some member in rel.members
	member["package"] == name
	some d in checked_declarations(rel)
	d["package"] == name
	ecosystem_matches(d.ecosystem, member.ecosystem)
	d.resolved.package_id != null
	identity := d.resolved.package_id
}

# An owner's edge to its own declared package only shows that the consuming
# project depends on both members. The boundary is evidenced when one member's
# declaration records an edge to another member, so coexistence alone is not
# a link.
linkable(rel) if {
	some d in checked_declarations(rel)
	some member in rel.members
	d["package"] != member["package"]
	count(d.resolved.member_edges[member["package"]]) > 0
}

# A member whose own declaration cannot be resolved at all leaves the type
# boundary unknown: one member's edge to another does not establish the
# identity of a declaration the lock contradicts or cannot disambiguate.
# A pip project has no lock by design, so its declaration records that fact
# rather than a failure. Any other reason means a lock the declaration needs
# could not produce the identity.
unresolved_identity(rel) := [d |
	some d in checked_declarations(rel)
	d.resolved.reason != null
	d.resolved.reason != "no supported lock"
]

deny contains finding("DF-006", "indeterminate", first_path(rel), msg) if {
	some rel in applicable
	rel.kind == "type-identity"
	count(uncovered(rel)) == 0
	count(unknown_breaking(rel)) == 0
	not linkable(rel)
	msg := sprintf(
		"%s needs the resolved package identities, but the lock records no edge between %s",
		[rel.id, member_list(rel)],
	)
}

# Without a link the identities are not a statement about one exchanged type:
# two standalone manifests that merely depend on the same crate can hold
# different versions of it. That case is DF-006's indeterminate finding, so
# the identity comparison applies only where a link exists.
deny contains finding("DF-007", "noncompliant", first_path(rel), msg) if {
	some rel in applicable
	rel.kind == "type-identity"
	count(uncovered(rel)) == 0
	linkable(rel)
	some member in rel.members
	identities := identity_edges(rel, member["package"])
	count(identities) > 1
	msg := sprintf(
		"%s: %s is resolved at more than one identity (%s), so the exchanged type has no single identity; align the declarations or record a reviewed exception%s",
		[
			rel.id,
			member["package"],
			concat(", ", sort(identities)),
			migration_note(rel),
		],
	)
}

deny contains finding("DF-007", "noncompliant", first_path(rel), msg) if {
	some rel in applicable
	rel.kind == "type-identity"
	count(uncovered(rel)) == 0
	linkable(rel)
	some member in rel.members
	identities := identity_edges(rel, member["package"])
	count(identities) > 0
	some direct in direct_identities(rel, member["package"])
	not identities[direct]
	msg := sprintf(
		"%s: the declaration of %s resolves to %s, but the lock links it as %s; align the requirement with the version the other members were built against%s",
		[
			rel.id,
			member["package"],
			direct,
			concat(", ", sort(identities)),
			migration_note(rel),
		],
	)
}

# ---------------------------------------------------------------------------
# DF-002: independently versioned tuples. A group cannot select mutually
# compatible latest versions, so a member needs an upper bound, a
# breaking-class `ignore` rule, or a recorded `fixed_from` release the
# declaration is known to be at or above. An exact pin is the thing a version
# update replaces. A shared multi-ecosystem group is not protection here: it
# coordinates delivery but selects no compatible versions and proves no ABI
# compatibility, so a grouped tuple without other evidence is reported.
# ---------------------------------------------------------------------------

# An ignore rule protects a member only when every job that reaches it carries
# the rule. The collector's `held_back_by_breaking` is that answer; the
# handling entry's own rules are not, because another covering entry may still
# take the package.
protecting_ignore(d) if {
	d.coverage.held_back_by_breaking
}

# A member is protected when each of its declarations is protected, however it
# is protected. One manifest may carry a documented ceiling beside another held
# back by a breaking-class ignore rule; requiring every declaration to use the
# same mechanism would report the pair as unprotected even though neither can
# drift alone.
declaration_protected(d) if {
	d.upper_bounded
}

declaration_protected(d) if {
	protecting_ignore(d)
}

# A patch-only or version-limited rule empties `ignored` without covering the
# class that can break the line, and the collector's fact therefore stays
# false, so it protects nothing.

# Only the declarations the relationship still judges count. An exempted
# declaration is evidence the repository has reviewed out of it, so reading it
# here would let an exemption on one manifest protect or unprotect the tuple on
# another member's behalf.
checked_of(rel, name, ecosystem) := [d |
	some d in checked_declarations(rel)
	d["package"] == name
	ecosystem_matches(d.ecosystem, ecosystem)
]

member_protected(rel, name, ecosystem) if {
	decls := checked_of(rel, name, ecosystem)
	count(decls) > 0
	every d in decls {
		declaration_protected(d)
	}
}

protected_tuple(rel) if {
	some member in rel.members
	member_protected(rel, member["package"], member.ecosystem)
}

# The relationship records the release after which its incompatibility is gone;
# every declaration of that member is known to be at or above it, by floor or by
# lock, so no ceiling is needed. An unknown bound is never enough.
protected_tuple(rel) if {
	fixed := rel.fixed_from
	some member in rel.members
	member["package"] == fixed["package"]
	decls := checked_of(rel, member["package"], member.ecosystem)
	count(decls) > 0
	every d in decls {
		d.lowest_known != null
		semver.compare(pad_version(d.lowest_known), pad_version(fixed.version)) >= 0
	}
}

# `semver.compare` wants three release segments.
pad_version(version) := concat(".", array.slice(array.concat(split(version, "."), ["0", "0"]), 0, 3))

deny contains finding("DF-002", "noncompliant", first_path(rel), msg) if {
	some rel in applicable
	rel.kind == "tuple"
	count(uncovered(rel)) == 0
	# An ignore rule protects a member for its breaking class, so a member
	# whose class is unknown cannot be judged protected or unprotected.
	count(unknown_breaking(rel)) == 0
	not protected_tuple(rel)
	msg := sprintf(
		"%s: %s are independently versioned and no member is protected in every declaration by an upper bound, an ignore rule, or a breaking-class ignore rule; add a documented bound or record a reviewed exception (a shared multi-ecosystem group coordinates delivery but does not establish compatibility)%s",
		[rel.id, member_list(rel), migration_note(rel)],
	)
}

# ---------------------------------------------------------------------------
# DF-005: a documented compatibility bound must not be relaxed silently.
# ---------------------------------------------------------------------------

bound_path(bound) := bound.manifest if {
	bound.manifest != null
}

bound_path(bound) := "." if {
	bound.manifest == null
}

deny contains finding("DF-005", "noncompliant", bound_path(bound), msg) if {
	envelope_ok
	some bound in input.protected_bounds
	bound.status in {"relaxed", "open"}
	msg := sprintf(
		"%s: the documented compatibility bound for %s (%s) is no longer held by the declaration (%s); restore the bound or record the migration evidence and update the bound",
		[bound.relationship, bound.package_name, bound.bound, bound.current],
	)
}

deny contains finding("DF-006", "indeterminate", bound_path(bound), msg) if {
	envelope_ok
	some bound in input.protected_bounds
	bound.status == "unknown"
	msg := sprintf(
		"%s: the documented compatibility bound for %s (%s) cannot be compared with the declaration; record a parseable bound or an exception",
		[bound.relationship, bound.package_name, bound.bound],
	)
}

# ---------------------------------------------------------------------------
# DF-004 / DF-009: derived inputs and reviewed action pins.
# ---------------------------------------------------------------------------

selector_location(selector) := selector.location if {
	selector.location != null
}

selector_location(selector) := selector.path if {
	selector.location == null
}

bad_selector(selector) if {
	selector.status != "resolved"
}

mismatched(selector) if {
	selector.matches == false
	selector.override == null
}

unreviewed_override(selector) if {
	selector.override != null
	selector.override_rationale == null
}

unreviewed_override(selector) if {
	selector.override != null
	selector.override_review_trigger == null
}

deny contains finding("DF-004", "noncompliant", path, msg) if {
	envelope_ok
	some derived in input.derived_inputs
	derived.canonical.status == "resolved"
	some selector in derived.selectors
	mismatched(selector)
	path := selector_location(selector)
	msg := sprintf(
		"%s: %s no longer matches the canonical value %s (read %s); update the occurrence, or record an override with a rationale and review trigger",
		[
			derived.id,
			selector.kind,
			derived.canonical.value,
			selector.value,
		],
	)
}

deny contains finding("DF-006", "indeterminate", path, msg) if {
	envelope_ok
	some derived in input.derived_inputs
	derived.canonical.status != "resolved"
	path := derived.canonical.location
	msg := sprintf(
		"%s: the canonical value cannot be established (%s); declare it or record an exception",
		[derived.id, derived.canonical.reason],
	)
}

deny contains finding("DF-006", "indeterminate", path, msg) if {
	envelope_ok
	some derived in input.derived_inputs
	some selector in derived.selectors
	bad_selector(selector)
	path := selector_location(selector)
	msg := sprintf(
		"%s: %s cannot be judged (%s); make the value literal or record an override",
		[derived.id, selector.kind, selector.reason],
	)
}

deny contains finding("DF-006", "indeterminate", path, msg) if {
	envelope_ok
	some derived in input.derived_inputs
	some selector in derived.selectors
	unreviewed_override(selector)
	path := selector_location(selector)
	msg := sprintf(
		"%s: the override on %s needs both a rationale and a review trigger",
		[derived.id, selector.kind],
	)
}

deny contains finding("DF-009", "noncompliant", path, msg) if {
	envelope_ok
	some derived in input.derived_inputs
	derived.canonical.kind == "action"
	derived.canonical.status == "resolved"
	not reviewed_sha(derived)
	path := derived.canonical.location
	msg := sprintf(
		"%s: action pin %s is not in the reviewed SHAs; record the review that approved this pin",
		[derived.id, derived.canonical.value],
	)
}

reviewed_sha(derived) if {
	some reviewed in derived.reviewed
	reviewed.sha == derived.canonical.value
}

# ---------------------------------------------------------------------------
# DF-008: native ecosystem monitoring and duplicate pip/uv coverage.
# ---------------------------------------------------------------------------

config_readable if {
	envelope_ok
	input.config != null
	input.config.error == null
}

deny contains finding("DF-006", "indeterminate", fact.manifest, msg) if {
	config_readable
	some fact in input.monitoring
	fact.reason != null
	msg := sprintf("%s cannot be judged: %s", [fact.manifest, fact.reason])
}

deny contains finding("DF-008", "noncompliant", fact.manifest, msg) if {
	config_readable
	some fact in input.monitoring
	fact.reason == null
	fact.duplicate
	msg := sprintf(
		"%s is covered by both pip and uv entries; keep one native entry so the same requirements are not updated twice",
		[fact.manifest],
	)
}

deny contains finding("DF-008", "noncompliant", fact.manifest, msg) if {
	config_readable
	some fact in input.monitoring
	fact.reason == null
	not fact.native in fact.covered
	msg := sprintf(
		"%s is not monitored by its native %s ecosystem (covered by: %s); add a native %s entry",
		[
			fact.manifest,
			fact.native,
			concat(", ", sort(fact.covered)),
			fact.native,
		],
	)
}