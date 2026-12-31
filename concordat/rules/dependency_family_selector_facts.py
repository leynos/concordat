"""Describe one place a canonical value is copied into.

A selector fact has a fixed shape whether the occurrence sits in a Makefile, a
workflow environment value or an action input. This module owns that shape and
the comparison against the canonical value; the resolvers that read each kind
of file build on it without repeating the vocabulary.
"""

from __future__ import annotations

import re
import typing as typ

from .dependency_family_versions import satisfies

RESOLVED: typ.Final = "resolved"
UNRESOLVED: typ.Final = "unresolved"
AMBIGUOUS: typ.Final = "ambiguous"
MISSING: typ.Final = "missing"

_VERSION_TOKEN: typ.Final = re.compile(
    r"(?<![\w.-])(?P<version>\d+(?:\.\d+)+(?:[-+][^\s,;)]+)?)(?![\w.-])"
)


class Canonical(typ.TypedDict):
    """The value every derived occurrence must still match."""

    kind: str
    value: str | None
    requirement: str | None
    ecosystem: str | None
    status: str
    location: str | None
    reason: str | None


class Selector(typ.TypedDict):
    """One place a derived value is copied into."""

    kind: str
    path: str
    status: str
    raw: str | None
    expanded: str | None
    value: str | None
    location: str | None
    matches: bool | None
    reason: str | None
    override: str | None
    override_rationale: str | None
    override_review_trigger: str | None


def selector_base(kind: str, path: str, *, location: str | None = None) -> Selector:
    """Return an empty selector fact for *kind* and *path*."""
    return {
        "kind": kind,
        "path": path,
        "status": MISSING,
        "raw": None,
        "expanded": None,
        "value": None,
        "location": location,
        "matches": None,
        "reason": None,
        "override": None,
        "override_rationale": None,
        "override_review_trigger": None,
    }


def first_version(text: str) -> str | None:
    """Return the first dotted version in *text*, when there is one."""
    match = _VERSION_TOKEN.search(text)
    return None if match is None else match.group("version")


def single_value(selector: Selector, values: list[tuple[str, str]]) -> Selector:
    """Return *selector* carrying the one distinct value the occurrences give.

    Parameters
    ----------
    selector:
        The selector fact to complete.
    values:
        Each occurrence's value and a location describing where it was read.

    Returns
    -------
    Selector
        The selector with `resolved`, `ambiguous` or `missing` status.
    """
    distinct = sorted({value for value, _ in values})
    if not distinct:
        return {**selector, "status": MISSING, "reason": "no occurrence was found"}
    if len(distinct) > 1:
        return {
            **selector,
            "status": AMBIGUOUS,
            "reason": f"occurrences disagree: {', '.join(distinct)}",
        }
    location = next((where for value, where in values if value == distinct[0]), None)
    return {
        **selector,
        "status": RESOLVED,
        "value": distinct[0],
        "location": location or selector["location"],
    }


def matches(canonical: Canonical, selector: Selector, comparator: str) -> bool | None:
    """Return whether *selector* still agrees with *canonical*."""
    if canonical["status"] != RESOLVED or selector["value"] is None:
        return None
    if comparator == "equal":
        return selector["value"] == canonical["value"]
    return _requirement_matches(canonical, selector["value"])


def _requirement_matches(canonical: Canonical, value: str) -> bool | None:
    """Return whether *value* satisfies the canonical requirement."""
    requirement = canonical["requirement"]
    ecosystem = canonical["ecosystem"]
    if requirement is None or ecosystem is None:
        return None
    return satisfies(requirement, value, ecosystem)


def canonical_from_selector(kind: str, selector: Selector) -> Canonical:
    """Return a canonical fact carrying one resolved selector's value.

    The action readers compare SHAs, which carry no requirement or ecosystem,
    so the fact names only the value, its status and where it was read.

    Returns
    -------
    Canonical
        The fact, carrying the selector's status and location.
    """
    return {
        "kind": kind,
        "value": selector["value"],
        "requirement": None,
        "ecosystem": None,
        "status": selector["status"],
        "location": selector["location"],
        "reason": selector["reason"],
    }


def missing_canonical(
    kind: str, reason: str, *, location: str | None = None
) -> Canonical:
    """Return a canonical fact that could not name its value."""
    return {
        "kind": kind,
        "value": None,
        "requirement": None,
        "ecosystem": None,
        "status": MISSING,
        "location": location,
        "reason": reason,
    }
