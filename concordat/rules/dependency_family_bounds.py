"""Read the compatibility bounds a repository documents in `.concordat`.

A bound records a requirement the repository relies on and must not relax
silently. The comparison itself belongs to the shared version module; this
module reads the declaration, checks that it names a member of a recorded
relationship, and reports the declaration's current requirement beside the
bound's status.
"""

from __future__ import annotations

import typing as typ

from .dependency_family_contract import contract_list, evidence, required_text, text
from .dependency_family_coverage import mapping
from .dependency_family_versions import bound_status, upper_bound

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .dependency_family_facts import Declaration

UNKNOWN_STATUS: typ.Final = "unknown"

_BOUND_FIELDS: typ.Final = (
    "relationship",
    "package",
    "bound",
    "rationale",
    "review_trigger",
)


class ProtectedBound(typ.TypedDict):
    """One documented compatibility bound and how the declaration now reads."""

    relationship: str
    # Spelled out because `bound.package` is a Rego parse error: `package` is a
    # keyword the pinned policy engine rejects after a dot.
    package_name: str
    manifest: str | None
    bound: str
    status: str
    current: str | None
    evidence: list[str]
    rationale: str
    review_trigger: str


def _bound_status(
    table: dict[str, object],
    package: str,
    bound: str,
    declarations: cabc.Sequence[Declaration],
) -> tuple[str | None, str]:
    """Return the declaration's current requirement and the bound's status."""
    manifest = text(table.get("manifest"))
    matches = [
        declaration
        for declaration in declarations
        if declaration["package"] == package
        and (manifest is None or declaration["manifest"] == manifest)
    ]
    requirements = sorted({declaration["requirement"] for declaration in matches})
    # Two declarations of the same package under one relationship leave no
    # single requirement to compare, so the bound is indeterminate.
    if len(requirements) != 1:
        return None, UNKNOWN_STATUS
    current = requirements[0]
    if upper_bound(bound, matches[0]["ecosystem"]) is None:
        return current, UNKNOWN_STATUS
    return current, bound_status(bound, current, matches[0]["ecosystem"])


def _scope_problem(
    relationship: str,
    package: str,
    relationship_ids: cabc.Collection[str],
    member_packages: cabc.Mapping[str, set[str]],
) -> str | None:
    """Return why the bound names no declared scope, or None when it does."""
    if relationship not in relationship_ids:
        return f"names the unknown relationship {relationship}"
    if package not in member_packages.get(relationship, set()):
        return f"names {package}, which is not a member of {relationship}"
    return None


def _protected_bound(
    raw: object,
    declarations: cabc.Sequence[Declaration],
    relationship_ids: cabc.Collection[str],
    member_packages: cabc.Mapping[str, set[str]],
    problems: list[str],
    label: str,
) -> ProtectedBound | None:
    """Return one valid protected bound, or record why it is unusable."""
    table = mapping(raw)
    fields = required_text(table, _BOUND_FIELDS)
    if table is None or fields is None:
        problems.append(
            f"{label} in .concordat needs relationship, package, bound, "
            "rationale and review_trigger"
        )
        return None
    relationship, package, bound, rationale, review_trigger = fields
    problem = _scope_problem(relationship, package, relationship_ids, member_packages)
    if problem is not None:
        problems.append(f"{label} {problem}")
        return None
    current, status = _bound_status(table, package, bound, declarations)
    return {
        "relationship": relationship,
        "package_name": package,
        "manifest": text(table.get("manifest")),
        "bound": bound,
        "status": status,
        "current": current,
        "evidence": evidence(table.get("evidence")),
        "rationale": rationale,
        "review_trigger": review_trigger,
    }


def protected_bounds(
    section: dict[str, object],
    declarations: cabc.Sequence[Declaration],
    relationship_ids: cabc.Collection[str],
    member_packages: cabc.Mapping[str, set[str]],
    problems: list[str],
) -> list[ProtectedBound]:
    """Return the consumer-declared compatibility bounds and their status.

    Returns
    -------
    list[ProtectedBound]
        The valid declarations. A malformed one contributes a problem and no
        fact, so the policy cannot read it as held.
    """
    label = "a dependencies.protected_bounds entry"
    return [
        fact
        for raw in contract_list(section, "protected_bounds", problems)
        if (
            fact := _protected_bound(
                raw,
                declarations,
                relationship_ids,
                member_packages,
                problems,
                label,
            )
        )
        is not None
    ]
