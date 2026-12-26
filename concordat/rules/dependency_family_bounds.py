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

_BOUND_LABEL: typ.Final = "a dependencies.protected_bounds entry"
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


def _matching_declarations(
    declarations: cabc.Sequence[Declaration], package: str, manifest: str | None
) -> list[Declaration]:
    """Return the declarations of *package* the bound covers."""
    return [
        declaration
        for declaration in declarations
        if declaration["package"] == package
        and (manifest is None or declaration["manifest"] == manifest)
    ]


def _single_requirement(matches: cabc.Sequence[Declaration]) -> str | None:
    """Return the one requirement the matches state, or None when they differ.

    Two declarations of the same package under one relationship leave no single
    requirement to compare, so the bound is indeterminate.

    Returns
    -------
    str | None
        The requirement, or None when the matches disagree.
    """
    requirements = sorted({declaration["requirement"] for declaration in matches})
    return requirements[0] if len(requirements) == 1 else None


def _bound_status(
    table: dict[str, object],
    package: str,
    bound: str,
    declarations: cabc.Sequence[Declaration],
) -> tuple[str | None, str]:
    """Return the declaration's current requirement and the bound's status."""
    matches = _matching_declarations(declarations, package, text(table.get("manifest")))
    current = _single_requirement(matches)
    if current is None:
        return None, UNKNOWN_STATUS
    ecosystem = matches[0]["ecosystem"]
    if upper_bound(bound, ecosystem) is None:
        return current, UNKNOWN_STATUS
    return current, bound_status(bound, current, ecosystem)


def _scope_problem(
    relationship: str,
    package: str,
    member_packages: cabc.Mapping[str, set[str]],
) -> str | None:
    """Return why the bound names no declared scope, or None when it does."""
    if relationship not in member_packages:
        return f"names the unknown relationship {relationship}"
    if package not in member_packages[relationship]:
        return f"names {package}, which is not a member of {relationship}"
    return None


def _protected_bound(
    raw: object,
    declarations: cabc.Sequence[Declaration],
    member_packages: cabc.Mapping[str, set[str]],
    problems: list[str],
) -> ProtectedBound | None:
    """Return one valid protected bound, or record why it is unusable."""
    table = mapping(raw)
    fields = required_text(table, _BOUND_FIELDS)
    if table is None or fields is None:
        problems.append(
            f"{_BOUND_LABEL} in .concordat needs relationship, package, bound, "
            "rationale and review_trigger"
        )
        return None
    relationship, package, bound, rationale, review_trigger = fields
    problem = _scope_problem(relationship, package, member_packages)
    if problem is not None:
        problems.append(f"{_BOUND_LABEL} {problem}")
        return None
    if "manifest" in table and text(table.get("manifest")) is None:
        # A present but unusable manifest must not widen the bound to every
        # manifest, which would let an unrelated declaration make it read held.
        problems.append(f"{_BOUND_LABEL} has a manifest that is not text")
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
    return [
        fact
        for raw in contract_list(section, "protected_bounds", problems)
        if (
            fact := _protected_bound(
                raw,
                declarations,
                member_packages,
                problems,
            )
        )
        is not None
    ]
