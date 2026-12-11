"""Resolve a declared package to the exact package identity a lock records.

A relationship between types is a statement about resolved identities, not
about names: two declarations of `fluent-bundle` are compatible only when the
lock gives them one package entry. The same holds for a renamed bridge such as
`serde-pyobject`, whose identity must be the one the PyO3 edge resolves.

This module reads an already-decoded lock document and performs no I/O. It
records the owning package's identity and the identities of its edges to other
catalog members, or the reason it could not. A name with two plausible locked
versions is `ambiguous`, never silently one of them.
"""

from __future__ import annotations

import posixpath
import re
import typing as typ

from .dependency_family_coverage import mapping, normalise, sequence
from .dependency_family_versions import parse_version, satisfies

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_CARGO_EDGE: typ.Final = re.compile(
    r"^(?P<name>\S+)(?:\s+(?P<version>\S+))?(?:\s+\((?P<source>.*)\))?$"
)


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


def _unresolved(reason: str, lock: str | None) -> Resolution:
    """Return a resolution that carries only its failure."""
    return {
        "versions": [],
        "lock": lock,
        "reason": reason,
        "package_id": None,
        "member_edges": {},
    }


def _entries(document: dict[str, object]) -> list[dict[str, object]]:
    """Return the decoded lock's package entries."""
    return [
        entry
        for raw in sequence(document.get("package")) or []
        if (entry := mapping(raw)) is not None
    ]


def _version(entry: dict[str, object]) -> str | None:
    """Return a package entry's version text, when it has one."""
    value = entry.get("version")
    return str(value) if isinstance(value, str) else None


def _name(entry: dict[str, object]) -> str | None:
    """Return a package entry's name, when it has one."""
    value = entry.get("name")
    return str(value) if isinstance(value, str) else None


def _requirement_holds(
    requirement: str | None, entry: dict[str, object], ecosystem: str
) -> bool | None:
    """Return whether *entry* satisfies *requirement*, or None when unknown."""
    version = _version(entry)
    if not requirement or version is None:
        return None
    return satisfies(requirement, version, ecosystem)


def _validated_candidate(
    entry: dict[str, object], name: str, requirement: str | None
) -> tuple[dict[str, object] | None, str | None]:
    """Return *entry* unless the lock's version contradicts the declaration.

    A stale lock can hold one entry that the manifest's requirement excludes.
    Resolving that version would let a later update classification describe a
    package the manifest does not actually build, so the identity is reported
    as unknown instead. A requirement this module cannot evaluate stays
    unknown rather than becoming a rejection.

    Returns
    -------
    tuple[dict[str, object] | None, str | None]
        The entry and None, or None and the reason it was rejected.
    """
    if _requirement_holds(requirement, entry, "cargo") is False:
        return None, (
            f"{name} {_version(entry)} in the lock does not satisfy {requirement}"
        )
    return entry, None


def _unique_entry(
    entries: list[dict[str, object]],
    name: str,
    requirement: str | None,
    preferred: cabc.Sequence[dict[str, object]] = (),
) -> tuple[dict[str, object] | None, str | None]:
    """Return the one entry for *name* that satisfies *requirement*, or why not.

    Parameters
    ----------
    entries:
        The lock's package entries.
    name:
        The declared package name.
    requirement:
        The declared requirement, used to reject a stale singleton as well as
        to narrow several locked versions.
    preferred:
        The entries the declaring package's own lock edges name. When several
        entries share a name, the one the manifest actually depends on wins,
        provided the declaration still admits it; a stale owner edge never
        overrides the declaration.

    Returns
    -------
    tuple[dict[str, object] | None, str | None]
        The entry and None, or None and the reason the identity is unknown.
    """
    candidates = [entry for entry in entries if _name(entry) == name]
    if not candidates:
        return None, f"{name} is not in the lock"
    if len(candidates) == 1:
        return _validated_candidate(candidates[0], name, requirement)
    if preferred:
        identified = [
            entry
            for entry in candidates
            if any(entry is item for item in preferred)
            and _requirement_holds(requirement, entry, "cargo") is not False
        ]
        if len(identified) == 1:
            return identified[0], None
    if requirement:
        matching = [
            entry
            for entry in candidates
            if (version := _version(entry)) is not None
            and satisfies(requirement, version, "cargo") is True
        ]
        if len(matching) == 1:
            return matching[0], None
    return None, f"{name} has more than one locked version"


def _owner_targets(
    owner: dict[str, object] | None,
    entries: list[dict[str, object]],
    name: str,
) -> list[dict[str, object]]:
    """Return the entries the lock's own edges from *owner* name for *name*.

    A lock can hold one name and version from two sources. The manifest's edge
    records which source it depends on, so it distinguishes entries the
    version alone cannot.

    Returns
    -------
    list[dict[str, object]]
        The entries those edges name, in dependency order.
    """
    if owner is None:
        return []
    found: list[dict[str, object]] = []
    for text in sequence(owner.get("dependencies")) or []:
        if not isinstance(text, str):
            continue
        entry = _cargo_edge(text, entries)
        if entry is not None and _name(entry) == name and entry not in found:
            found.append(entry)
    return found


def _cargo_edge(
    text: str, entries: list[dict[str, object]]
) -> dict[str, object] | None:
    """Return the package entry one Cargo lock dependency edge names."""
    match = _CARGO_EDGE.match(text.strip())
    if match is None:
        return None
    name = match.group("name")
    wanted_version = match.group("version")
    wanted_source = match.group("source")
    for entry in entries:
        if _name(entry) != name:
            continue
        if wanted_version is not None and _version(entry) != wanted_version:
            continue
        source = entry.get("source")
        if wanted_source is not None and source != wanted_source:
            continue
        return entry
    return None


def _member_edges(
    owner: dict[str, object] | None,
    entries: list[dict[str, object]],
    members: cabc.Collection[str],
) -> dict[str, list[str]]:
    """Return the resolved edges to each catalog member package.

    A member with no edge, or an edge the lock gives no entry for, maps to an
    empty list: the relationship then cannot be established from this lock.

    Returns
    -------
    dict[str, list[str]]
        Each member's locked identities as another package records them.
    """
    edges: dict[str, list[str]] = {member: [] for member in sorted(set(members))}
    if owner is None:
        return edges
    found: dict[str, list[str]] = {member: [] for member in sorted(set(members))}
    for text in sequence(owner.get("dependencies")) or []:
        if not isinstance(text, str):
            continue
        entry = _cargo_edge(text, entries)
        if entry is None:
            continue
        name = _name(entry)
        version = _version(entry)
        if name is None or version is None:
            continue
        for member in members:
            if name == member:
                found[member].append(package_id(name, version, entry.get("source")))
    return {member: sorted(set(ids)) for member, ids in found.items()}


def _merge_edges(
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


def _owner(
    entries: list[dict[str, object]],
    manifest_name: str | None,
    manifest_version: str | None,
) -> tuple[dict[str, object] | None, str | None]:
    """Return the lock entry for the manifest's own package, or why not."""
    if manifest_name is None:
        return None, "the manifest does not name a package"
    matches = [
        entry
        for entry in entries
        if _name(entry) == manifest_name
        and (manifest_version is None or _version(entry) == manifest_version)
    ]
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, f"{manifest_name} has more than one locked version"
    return None, f"{manifest_name} is not in the lock"


def resolve_cargo(
    document: dict[str, object],
    lock: str,
    requirements: cabc.Mapping[str, str],
    *,
    manifest_name: str | None,
    manifest_version: str | None,
    members: cabc.Collection[str],
) -> dict[str, Resolution]:
    """Return each declared package's locked identity and the owner's edges.

    Parameters
    ----------
    document:
        The decoded `Cargo.lock`.
    lock:
        The lock path relative to the checkout, recorded as evidence.
    requirements:
        Declared package name to requirement, used to disambiguate a package
        the lock records at more than one version.
    manifest_name:
        The `[package] name` of the manifest being read, if it has one.
    manifest_version:
        The `[package] version` of the manifest being read, if it has one.
    members:
        Every package some relationship names, whose edges are recorded.

    Returns
    -------
    dict[str, Resolution]
        One resolution per declared package. `member_edges` records the edge
        from the declaring package to the package being resolved, plus the
        resolved entry's own edges to the other members. Edges to unrelated
        siblings are not repeated: two members that merely coexist in one
        manifest do not show that either links the other.
    """
    entries = _entries(document)
    owner, _ = _owner(entries, manifest_name, manifest_version)
    results: dict[str, Resolution] = {}
    for name, requirement in requirements.items():
        preferred = _owner_targets(owner, entries, name)
        entry, reason = _unique_entry(entries, name, requirement, preferred)
        if entry is None:
            results[name] = {
                **_unresolved(reason or f"{name} is not in the lock", lock),
                "member_edges": _merge_edges(members),
            }
            continue
        version = _version(entry) or ""
        results[name] = {
            "versions": [version],
            "lock": lock,
            "reason": None,
            "package_id": package_id(name, version, entry.get("source")),
            "member_edges": _merge_edges(
                members,
                _member_edges(owner, entries, {name}),
                _member_edges(entry, entries, members),
            ),
        }
    return results


def _uv_project_path(value: str) -> str:
    """Return a uv lock project path in the form its entries are compared in.

    A source path is relative to the workspace root, and the root itself may be
    written as `"."`, `""` or with a leading `./`. Normalising first, and
    mapping the root markers to the empty string, keeps the root distinct from
    a member path that merely starts or ends with a dot.

    Returns
    -------
    str
        The normalised relative path, with the root as the empty string.
    """
    normalised = posixpath.normpath(value)
    if normalised in {".", "/"}:
        return ""
    return normalised.strip("/")


def _uv_root(
    entries: list[dict[str, object]],
) -> tuple[dict[str, object] | None, str | None]:
    """Return the uv lock's root project entry, or why it is absent."""
    for entry in entries:
        source = mapping(entry.get("source")) or {}
        for kind in ("editable", "virtual"):
            value = source.get(kind)
            if isinstance(value, str) and not _uv_project_path(value):
                return entry, None
    return None, "uv.lock has no root project entry"


def _uv_owner(
    entries: list[dict[str, object]], owner: str | None
) -> tuple[dict[str, object] | None, str | None]:
    """Return the lock entry for the project owning one declaration.

    A workspace member's `uv.lock` entry names the member directory relative to
    the workspace root, so that path identifies the entry whose outgoing edges
    the member's declarations carry. Without an owner the manifest is the
    lock's root project.

    Returns
    -------
    tuple[dict[str, object] | None, str | None]
        The owning entry, or None with the reason it is absent.
    """
    if owner is None:
        return _uv_root(entries)
    wanted = _uv_project_path(owner)
    for entry in entries:
        source = mapping(entry.get("source")) or {}
        for kind in ("editable", "virtual"):
            value = source.get(kind)
            if isinstance(value, str) and _uv_project_path(value) == wanted:
                return entry, None
    return None, f"uv.lock has no entry for {owner}"


def _uv_source(value: object) -> str | None:
    """Return a uv lock source table as one comparable identity suffix.

    uv records where a package came from as a small table such as
    ``{registry = "https://pypi.org/simple"}``. Two entries can hold one name
    and version from different sources, so the identity keeps the source and a
    dependency edge that names one must match it.

    Returns
    -------
    str | None
        The source's text form, or None when the entry has no usable source.
    """
    source = mapping(value)
    if not source:
        return None
    parts = [
        f"{key}={value}"
        for key, value in sorted(source.items())
        if isinstance(value, str)
    ]
    return " ".join(parts) or None


def _uv_edge(
    value: object, entries: list[dict[str, object]]
) -> dict[str, object] | None:
    """Return the package entry a uv lock dependency edge names."""
    edge = mapping(value)
    if edge is None:
        return None
    name = edge.get("name")
    if not isinstance(name, str):
        return None
    wanted = normalise(name)
    wanted_version = edge.get("version")
    wanted_source = _uv_source(edge.get("source"))
    for entry in entries:
        entry_name = _name(entry)
        if entry_name is None or normalise(entry_name) != wanted:
            continue
        if wanted_version is not None and _version(entry) != str(wanted_version):
            continue
        if (
            wanted_source is not None
            and _uv_source(entry.get("source")) != wanted_source
        ):
            continue
        return entry
    return None


def _uv_member_edges(
    owner: dict[str, object] | None,
    entries: list[dict[str, object]],
    members: cabc.Collection[str],
) -> dict[str, list[str]]:
    """Return the owning project's resolved edges to each catalog member."""
    found: dict[str, list[str]] = {member: [] for member in sorted(set(members))}
    if owner is None:
        return found
    for value in sequence(owner.get("dependencies")) or []:
        entry = _uv_edge(value, entries)
        if entry is None:
            continue
        name = _name(entry)
        version = _version(entry)
        if name is None or version is None:
            continue
        for member in members:
            if normalise(name) == normalise(member):
                found[member].append(
                    package_id(
                        normalise(name), version, _uv_source(entry.get("source"))
                    )
                )
    return {member: sorted(set(ids)) for member, ids in found.items()}


def _uv_owner_targets(
    owner: dict[str, object] | None,
    entries: list[dict[str, object]],
    wanted: str,
) -> list[dict[str, object]]:
    """Return the entries the owning project's uv edges name for *wanted*.

    Returns
    -------
    list[dict[str, object]]
        The lock entries those edges name, in dependency order.
    """
    if owner is None:
        return []
    found: list[dict[str, object]] = []
    for value in sequence(owner.get("dependencies")) or []:
        entry = _uv_edge(value, entries)
        name = _name(entry) if entry is not None else None
        if (
            entry is not None
            and name is not None
            and normalise(name) == wanted
            and entry not in found
        ):
            found.append(entry)
    return found


def _unique_python(
    candidates: list[dict[str, object]],
    name: str,
    requirement: str,
    preferred: cabc.Sequence[dict[str, object]],
    root_reason: str | None,
) -> tuple[dict[str, object] | None, str | None]:
    """Return the one uv entry for *name* that the declaration selects.

    Returns
    -------
    tuple[dict[str, object] | None, str | None]
        The entry and None, or None and the reason the identity is unknown.
    """
    if len(candidates) == 1:
        entry = candidates[0]
        version = _version(entry)
        if version is not None and satisfies(requirement, version, "uv") is False:
            return None, (f"{name} {version} in uv.lock does not satisfy {requirement}")
        return entry, None
    if preferred:
        identified = [
            entry for entry in candidates if any(entry is item for item in preferred)
        ]
        if len(identified) == 1:
            version = _version(identified[0])
            if (
                version is not None
                and satisfies(requirement, version, "uv") is not False
            ):
                return identified[0], None
    matching = [
        entry
        for entry in candidates
        if (version := _version(entry)) is not None
        and satisfies(requirement, version, "uv") is True
    ]
    if len(matching) == 1:
        return matching[0], None
    return None, root_reason or f"{name} has more than one locked version"


def resolve_python(
    document: dict[str, object],
    lock: str,
    requirements: cabc.Mapping[str, str],
    *,
    members: cabc.Collection[str],
    owner: str | None = None,
) -> dict[str, Resolution]:
    """Return each Python requirement's locked identity and its owner's edges.

    Parameters
    ----------
    owner:
        The workspace member directory relative to the lock's workspace root,
        or None when the manifest is the lock's root project.

    Returns
    -------
    dict[str, Resolution]
        One resolution per requirement. A requirement with several locked
        versions that its specifier cannot disambiguate is `ambiguous`, and one
        the lock's single entry contradicts is unresolved rather than stale.
        `member_edges` records the owning project's edge to the package being
        resolved plus that entry's own edges to the members, not an unrelated
        sibling edge from the same owner.
    """
    entries = _entries(document)
    owner_entry, root_reason = _uv_owner(entries, owner)
    member_set = set(members)
    results: dict[str, Resolution] = {}
    for name, requirement in requirements.items():
        wanted = normalise(name)
        candidates = [
            entry
            for entry in entries
            if (entry_name := _name(entry)) is not None
            and normalise(entry_name) == wanted
        ]
        if not candidates:
            results[name] = _unresolved(f"{name} is not in uv.lock", lock)
            continue
        owner_members = {member for member in member_set if normalise(member) == wanted}
        preferred = _uv_owner_targets(owner_entry, entries, wanted)
        entry, reason = _unique_python(
            candidates, wanted, requirement, preferred, root_reason
        )
        if entry is None:
            results[name] = _unresolved(
                reason or f"{name} has more than one locked version", lock
            )
            continue
        version = _version(entry) or ""
        results[name] = {
            "versions": [version],
            "lock": lock,
            "reason": None,
            "package_id": package_id(wanted, version, _uv_source(entry.get("source"))),
            "member_edges": _merge_edges(
                member_set | set(requirements),
                _uv_member_edges(owner_entry, entries, owner_members | {wanted}),
                _uv_member_edges(entry, entries, member_set | set(requirements)),
            ),
        }
    return results


def parse_cargo_version(version: object) -> str | None:
    """Return a manifest `[package] version` as text, when it is usable."""
    if isinstance(version, str) and parse_version(version) is not None:
        return version
    return None
