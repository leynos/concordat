"""Share the lock-entry vocabulary both resolution readers use.

Cargo and uv record identities differently, but both need the same small
operations: list a lock's package entries, read a name and version, reject a
version the declaration excludes, prefer the entries the owner's own edges
name, and union member-edge maps. Keeping them here means the two readers
interpret a declaration the same way.
"""

from __future__ import annotations

import typing as typ

from .dependency_family_coverage import mapping, sequence
from .dependency_family_versions import parse_version, satisfies

if typ.TYPE_CHECKING:
    import collections.abc as cabc


class Resolution(typ.TypedDict):
    """The locked identity of one package, or why it is unknown."""

    versions: list[str]
    lock: str | None
    reason: str | None
    package_id: str | None
    member_edges: dict[str, list[str]]


def package_id(name: str, version: str, source: object = None) -> str:
    """Return a stable identity string for one locked package entry."""
    suffix = f" ({source})" if isinstance(source, str) and source else ""
    return f"{name} {version}{suffix}"


def unresolved(reason: str, lock: str | None) -> Resolution:
    """Return a resolution that carries only its failure."""
    return {
        "versions": [],
        "lock": lock,
        "reason": reason,
        "package_id": None,
        "member_edges": {},
    }


def entries(document: dict[str, object]) -> list[dict[str, object]]:
    """Return the decoded lock's package entries."""
    return [
        entry
        for raw in sequence(document.get("package")) or []
        if (entry := mapping(raw)) is not None
    ]


def entry_version(entry: dict[str, object]) -> str | None:
    """Return a package entry's version text, when it has one."""
    value = entry.get("version")
    return str(value) if isinstance(value, str) else None


def entry_name(entry: dict[str, object]) -> str | None:
    """Return a package entry's name, when it has one."""
    value = entry.get("name")
    return str(value) if isinstance(value, str) else None


def requirement_holds(
    requirement: str | None, version: str | None, ecosystem: str
) -> bool | None:
    """Return whether *version* satisfies *requirement*, or None when unknown."""
    if not requirement or version is None:
        return None
    return satisfies(requirement, version, ecosystem)


def preferred_candidates(
    candidates: list[dict[str, object]],
    preferred: cabc.Sequence[dict[str, object]],
) -> list[dict[str, object]]:
    """Return the candidates the declaring package's own edges name."""
    return [entry for entry in candidates if any(entry is item for item in preferred)]


def merge_edges(
    members: cabc.Collection[str],
    *maps: cabc.Mapping[str, list[str]],
) -> dict[str, list[str]]:
    """Return one identity map with every member key, unioned across *maps*.

    Returns
    -------
    dict[str, list[str]]
        Each member's identities, present even when no map records one.
    """
    keys = set(members) | {key for map_ in maps for key in map_}
    return {
        key: sorted({identity for map_ in maps for identity in map_.get(key, [])})
        for key in sorted(keys)
    }


def parse_cargo_version(version: object) -> str | None:
    """Return a manifest `[package] version` as text, when it is usable."""
    if isinstance(version, str) and parse_version(version) is not None:
        return version
    return None
