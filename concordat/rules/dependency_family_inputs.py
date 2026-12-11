"""Read the canonical values a repository requires its copies to match.

A derived input records one canonical value — a manifest requirement or an
action pin — and every place that value is copied. Each occurrence is resolved
outside policy evaluation; a value that cannot be established stays a fact with
its reason rather than becoming a match.
"""

from __future__ import annotations

import re
import typing as typ

from .action_pins import FULL_SHA
from .dependency_family_contract import contract_list, required_text, text
from .dependency_family_coverage import mapping, sequence
from .dependency_family_selector_facts import (
    AMBIGUOUS,
    RESOLVED,
    UNRESOLVED,
    Canonical,
    Selector,
    missing_canonical,
)
from .dependency_family_selectors import selector_list
from .dependency_family_workflow import action_canonical

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    from .dependency_family_facts import Declaration

_EXACT_PIN: typ.Final = re.compile(r"^(?:==|=)\s*(?P<version>[^,\s]+)$")


class Reviewed(typ.TypedDict):
    """One reviewed action SHA and where its review is recorded."""

    sha: str
    provenance: str


class DerivedInput(typ.TypedDict):
    """One canonical value and every place that must agree with it."""

    id: str
    comparator: str
    canonical: Canonical
    selectors: list[Selector]
    siblings: list[Selector]
    reviewed: list[Reviewed]
    rationale: str
    review_trigger: str


def _manifest_matches(
    declarations: cabc.Sequence[Declaration], manifest: str, package: str
) -> list[Declaration]:
    """Return the declarations a canonical manifest entry names."""
    return [
        declaration
        for declaration in declarations
        if declaration["manifest"] == manifest and declaration["package"] == package
    ]


def _resolved_canonical(
    manifest: str,
    requirement: str,
    ecosystem: str,
    comparator: str,
) -> Canonical:
    """Return the canonical fact for one known requirement."""
    if comparator == "equal":
        exact = _EXACT_PIN.match(requirement)
        if exact is None:
            return {
                "kind": "manifest",
                "value": None,
                "requirement": requirement,
                "ecosystem": ecosystem,
                "status": UNRESOLVED,
                "location": manifest,
                "reason": "an equal comparison needs an exact canonical pin",
            }
        value = exact.group("version")
    else:
        value = requirement
    return {
        "kind": "manifest",
        "value": value,
        "requirement": requirement,
        "ecosystem": ecosystem,
        "status": RESOLVED,
        "location": manifest,
        "reason": None,
    }


def manifest_canonical(
    entry: dict[str, object],
    declarations: cabc.Sequence[Declaration],
    comparator: str,
) -> Canonical:
    """Return the canonical value a manifest declaration states."""
    manifest = text(entry.get("manifest")) or "pyproject.toml"
    package = text(entry.get("package"))
    if package is None:
        return missing_canonical(
            "manifest",
            "the canonical manifest declaration names no package",
            location=manifest,
        )
    matches = _manifest_matches(declarations, manifest, package)
    if not matches:
        return missing_canonical(
            "manifest", f"{manifest} declares no {package}", location=manifest
        )
    requirements = sorted({declaration["requirement"] for declaration in matches})
    if len(requirements) != 1:
        return {
            "kind": "manifest",
            "value": None,
            "requirement": None,
            "ecosystem": matches[0]["ecosystem"],
            "status": AMBIGUOUS,
            "location": manifest,
            "reason": f"{manifest} declares {package} with several requirements",
        }
    return _resolved_canonical(
        manifest, requirements[0], matches[0]["ecosystem"], comparator
    )


def canonical(
    checkout: pathlib.Path,
    entry: object,
    declarations: cabc.Sequence[Declaration],
    comparator: str,
) -> Canonical:
    """Return the canonical fact of one derived-input declaration."""
    table = mapping(entry) or {}
    action = mapping(table.get("action"))
    if action is not None:
        return action_canonical(checkout, action)
    prefix = text(table.get("action"))
    if prefix is not None:
        return action_canonical(checkout, {"uses": prefix})
    return manifest_canonical(table, declarations, comparator)


def reviewed_pins(table: dict[str, object]) -> list[Reviewed]:
    """Return the reviewed action commits, dropping incomplete entries."""
    reviewed: list[Reviewed] = []
    for entry in sequence(table.get("reviewed")) or []:
        reviewed_entry = mapping(entry) or {}
        sha = text(reviewed_entry.get("sha"))
        provenance = text(reviewed_entry.get("provenance"))
        if sha is None or provenance is None or not FULL_SHA.match(sha):
            continue
        reviewed.append({"sha": sha, "provenance": provenance})
    return reviewed


def _entry_fields(
    raw: object, label: str, problems: list[str]
) -> tuple[dict[str, object], str, tuple[str, ...]] | None:
    """Return one derived-input entry's table, comparator and text fields."""
    table = mapping(raw)
    comparator = text((table or {}).get("comparator")) or "equal"
    fields = required_text(table, ("id", "rationale", "review_trigger"))
    if table is None or fields is None or comparator not in {"equal", "satisfies"}:
        problems.append(
            f"{label} in .concordat needs id, comparator (equal or "
            "satisfies), rationale and review_trigger"
        )
        return None
    return table, comparator, fields


def _selector_problem(
    table: dict[str, object],
    identifier: str,
    selectors: list[Selector],
    label: str,
    problems: list[str],
) -> None:
    """Report the selectors whose kind the audit does not recognise."""
    malformed = len(sequence(table.get("selectors")) or []) - len(selectors)
    if malformed:
        problems.append(
            f"{label} {identifier} has {malformed} selector(s) with an unknown kind"
        )


def derived_inputs(
    checkout: pathlib.Path,
    section: dict[str, object],
    declarations: cabc.Sequence[Declaration],
    problems: list[str],
) -> list[DerivedInput]:
    """Return the consumer's canonical values and every checked occurrence.

    Returns
    -------
    list[DerivedInput]
        The valid declarations, each with resolved selector facts.
    """
    found: list[DerivedInput] = []
    label = "a dependencies.derived_inputs entry"
    for raw in contract_list(section, "derived_inputs", problems):
        parsed = _entry_fields(raw, label, problems)
        if parsed is None:
            continue
        table, comparator, fields = parsed
        identifier, rationale, review_trigger = fields
        canonical_fact = canonical(
            checkout, table.get("canonical"), declarations, comparator
        )
        selectors = selector_list(
            checkout, table.get("selectors"), canonical_fact, comparator
        )
        _selector_problem(table, identifier, selectors, label, problems)
        found.append({
            "id": identifier,
            "comparator": comparator,
            "canonical": canonical_fact,
            "selectors": selectors,
            "siblings": selector_list(
                checkout, table.get("siblings"), canonical_fact, comparator
            ),
            "reviewed": reviewed_pins(table),
            "rationale": rationale,
            "review_trigger": review_trigger,
        })
    return found
