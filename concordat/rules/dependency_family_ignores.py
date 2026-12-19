"""Read Dependabot's `ignore` rules for one package.

An ignore rule removes a package from the update classes it lists, and the
classes it does not list still update. The facts here therefore record each
rule's scope rather than a single "ignored" answer: a patch-only rule empties
one class and protects nothing, while a rule covering the breaking class keeps
the package where it is. Dependabot reads `dependency-name` as a pattern and
compares Python names in their PEP 503 form.

The facts are values, not policy: each rule records the update classes it
covers and whether a `versions` list makes it partial evidence. The collector
combines the rules of every job that reaches a package into its per-class
holdback fact, and the Rego policy reads that fact.
"""

from __future__ import annotations

import fnmatch
import typing as typ

from .dependency_family_shapes import mapping, normalise, sequence


class IgnoreRule(typ.TypedDict):
    """One `ignore` rule that names the package."""

    rule: int
    dependency_name: str
    update_types: list[str]
    versions: str | None
    partial: bool


_SEMVER_PREFIX: typ.Final = "version-update:semver-"


def _update_types(value: object) -> list[str] | None:
    """Return the update classes an ignore rule names, if any."""
    listed = sequence(value)
    if listed is None:
        return None
    return [str(item).removeprefix(_SEMVER_PREFIX) for item in listed]


def _name_matches(name: str, package: str, *, python: bool) -> bool:
    """Return whether one `dependency-name` pattern names *package*."""
    return fnmatch.fnmatchcase(package, normalise(name) if python else name)


def _ignore_names(entry: dict[str, object]) -> list[str]:
    """Return the `dependency-name` values of an entry's `ignore` rules."""
    names = (
        (mapping(rule) or {}).get("dependency-name")
        for rule in sequence(entry.get("ignore")) or []
    )
    return [name for name in names if isinstance(name, str)]


def is_ignored(entry: dict[str, object], package: str, *, python: bool) -> bool:
    """Return whether an `ignore` rule of *entry* names *package*.

    Dependabot reads `dependency-name` as a pattern in which `*` spans any
    characters, and compares Python names in their normalised form.

    Returns
    -------
    bool
        Whether a rule's name or pattern covers the package.
    """
    return any(
        _name_matches(name, package, python=python) for name in _ignore_names(entry)
    )


def _ignore_fact(index: int, name: str, rule: dict[str, object]) -> IgnoreRule:
    """Return one ignore rule's fact: the classes it covers and its limits."""
    classes = _update_types(rule.get("update-types")) or []
    versions = rule.get("versions")
    return {
        "rule": index,
        "dependency_name": name,
        "update_types": classes,
        "versions": str(versions) if versions is not None else None,
        "partial": versions is not None,
    }


def _matching_ignore(
    raw: object, package: str, *, python: bool
) -> tuple[str, dict[str, object]] | None:
    """Return an ignore rule's name and table when it names *package*."""
    rule = mapping(raw) or {}
    name = rule.get("dependency-name")
    if not isinstance(name, str) or not _name_matches(name, package, python=python):
        return None
    return name, rule


def ignore_rules(
    entry: dict[str, object],
    package: str,
    *,
    python: bool,
) -> list[IgnoreRule]:
    """Return the ignore rules naming *package*, with their class scope.

    A rule with `versions` ignores only the versions it lists, which this
    audit does not interpret, so it is recorded as partial evidence rather than
    as a hold-back for the whole class. A rule without `update-types` covers
    every class.

    Returns
    -------
    list[IgnoreRule]
        The matching rules, in document order.
    """
    found: list[IgnoreRule] = []
    for index, raw in enumerate(sequence(entry.get("ignore")) or []):
        matched = _matching_ignore(raw, package, python=python)
        if matched is None:
            continue
        found.append(_ignore_fact(index, *matched))
    return found
