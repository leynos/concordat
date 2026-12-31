"""Resolve a Python declaration to the exact entry its `uv.lock` records.

A uv lock is universal: one name may appear at several versions for different
markers or sources. The owning project's own edges select the entry its
declarations actually use, the declared specifier must still admit it, and a
uv source stays part of the identity so two URLs serving one version remain
distinguishable.
"""

from __future__ import annotations

import posixpath
import typing as typ

from .dependency_family_coverage import mapping, normalise, sequence
from .dependency_family_markers import markers_equivalent
from .dependency_family_resolution_facts import (
    Resolution,
    entries,
    entry_name,
    entry_version,
    merge_edges,
    package_id,
    preferred_candidates,
    unresolved,
)
from .dependency_family_versions import satisfies

if typ.TYPE_CHECKING:
    import collections.abc as cabc


def _uv_project_path(value: str) -> str:
    """Return a uv lock project path in the form its entries are compared in.

    A source path is relative to the workspace root, and the root itself may be
    written as `"."`, `""` or with a leading `./`. Normalising first, and
    mapping the root markers to `"."`, keeps the root distinct from a member
    path that merely starts or ends with a dot.

    Returns
    -------
    str
        The normalised relative path, with the root as `"."`.
    """
    normalised = posixpath.normpath(value)
    if normalised in {".", "/"}:
        return "."
    return normalised.strip("/")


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


def _uv_project(entry: dict[str, object]) -> str | None:
    """Return the project path a uv lock entry names, when it is a project."""
    source = mapping(entry.get("source")) or {}
    for kind in ("editable", "virtual"):
        value = source.get(kind)
        if isinstance(value, str):
            return _uv_project_path(value)
    return None


def _uv_root(
    locked: list[dict[str, object]],
) -> tuple[dict[str, object] | None, str | None]:
    """Return the uv lock's root project entry, or why it is absent."""
    for entry in locked:
        if _uv_project(entry) == ".":
            return entry, None
    return None, "uv.lock has no root project entry"


def _uv_owner(
    locked: list[dict[str, object]], owner: str | None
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
        return _uv_root(locked)
    wanted = _uv_project_path(owner)
    for entry in locked:
        if _uv_project(entry) == wanted:
            return entry, None
    return None, f"uv.lock has no entry for {owner}"


class _UvWanted(typ.NamedTuple):
    """The name, version and source one uv dependency edge asks for."""

    name: str
    version: object
    source: str | None


def _uv_entry_matches(entry: dict[str, object], wanted: _UvWanted) -> bool:
    """Return whether a uv lock entry satisfies one dependency edge."""
    name = entry_name(entry)
    if name is None or normalise(name) != wanted.name:
        return False
    if wanted.version is not None and entry_version(entry) != str(wanted.version):
        return False
    return wanted.source is None or _uv_source(entry.get("source")) == wanted.source


def _uv_edge(
    value: object, locked: list[dict[str, object]]
) -> dict[str, object] | None:
    """Return the package entry a uv lock dependency edge names."""
    edge = mapping(value)
    if edge is None:
        return None
    name = edge.get("name")
    if not isinstance(name, str):
        return None
    wanted = _UvWanted(
        normalise(name), edge.get("version"), _uv_source(edge.get("source"))
    )
    for entry in locked:
        if _uv_entry_matches(entry, wanted):
            return entry
    return None


def _member_spelling(members: cabc.Collection[str], wanted: str) -> str | None:
    """Return the member spelling that normalises to *wanted*."""
    return next(
        (member for member in members if normalise(member) == wanted),
        None,
    )


def _uv_identity(
    value: object,
    locked: list[dict[str, object]],
    members: cabc.Collection[str],
) -> tuple[str, str] | None:
    """Return the member name and identity one uv lock edge records."""
    entry = _uv_edge(value, locked)
    if entry is None:
        return None
    name = entry_name(entry)
    version = entry_version(entry)
    if name is None or version is None:
        return None
    normal = normalise(name)
    member = _member_spelling(members, normal)
    if member is None:
        return None
    return member, package_id(normal, version, _uv_source(entry.get("source")))


def _uv_member_edges(
    owner: dict[str, object] | None,
    locked: list[dict[str, object]],
    members: cabc.Collection[str],
) -> dict[str, list[str]]:
    """Return the owning project's resolved edges to each catalog member."""
    empty = {member: [] for member in sorted(set(members))}
    if owner is None:
        return empty
    found = _collect_uv_edges(owner, locked, members)
    return {member: sorted(set(ids)) for member, ids in found.items()}


def _collect_uv_edges(
    owner: dict[str, object],
    locked: list[dict[str, object]],
    members: cabc.Collection[str],
) -> dict[str, list[str]]:
    """Return each member's identities as the owner's uv edges record them."""
    found: dict[str, list[str]] = {member: [] for member in sorted(set(members))}
    for value in sequence(owner.get("dependencies")) or []:
        identity = _uv_identity(value, locked, members)
        if identity is not None:
            found[identity[0]].append(identity[1])
    return found


def _uv_owner_entry(
    value: object, locked: list[dict[str, object]], wanted: str
) -> dict[str, object] | None:
    """Return the entry one owning project edge names, when it names *wanted*."""
    entry = _uv_edge(value, locked)
    if entry is None:
        return None
    name = entry_name(entry)
    if name is None or normalise(name) != wanted:
        return None
    return entry


class Lane(typ.NamedTuple):
    """The declaration lane whose lock edges own one requirement."""

    section: str | None = None
    name: str | None = None
    marker: str | None = None


_NO_LANE: typ.Final = Lane()


def _lane_edges(owner: dict[str, object], lane: Lane) -> list[object]:
    """Return the owner's edges for the lane the declaration sits in.

    A normal dependency reads `dependencies`; an extra or dependency group
    reads only its own lane, so a normal edge never answers for an extra. The
    marker is applied later, once the edges are narrowed to the package being
    resolved, so an unrelated package's fork cannot steer the selection.

    Returns
    -------
    list[object]
        The owner's dependency edges for that lane.
    """
    match lane.section:
        case "optional-dependencies":
            table = mapping(owner.get("optional-dependencies")) or {}
            return sequence(table.get(lane.name or "")) or []
        case "dependency-groups":
            # uv writes resolved group edges under `dev-dependencies`, and
            # accepts `dependency-groups` as an alias, so both are read.
            return _group_edges(owner, lane.name or "")
        case _:
            return sequence(owner.get("dependencies")) or []


def _group_edges(owner: dict[str, object], name: str) -> list[object]:
    """Return one dependency group's lock edges, under either uv key."""
    found: list[object] = []
    for key in ("dev-dependencies", "dependency-groups"):
        table = mapping(owner.get(key)) or {}
        found.extend(sequence(table.get(name)) or [])
    return found


def _marker(edge: object) -> str | None:
    """Return the marker text a uv lock edge records, when it has one."""
    value = (mapping(edge) or {}).get("marker")
    return value if isinstance(value, str) else None


def _marker_applies(
    declaration: str | None, edge: object, requires_python: str | None
) -> bool:
    """Return whether *edge* applies to the declaration's marker context.

    uv writes a lock edge's marker after simplifying it against the lock's
    `requires-python` and expressing `python_version` tests over
    `python_full_version`, so the two texts are compared by meaning rather
    than spelling.

    Returns
    -------
    bool
        True when the edge's marker and the declaration's marker agree.
    """
    return markers_equivalent(declaration, _marker(edge), requires_python)


class _PythonContext(typ.NamedTuple):
    """The lock entries and owner facts one Python declaration resolves against."""

    locked: list[dict[str, object]]
    owner_entry: dict[str, object] | None
    root_reason: str | None
    members: set[str]
    requirement_names: set[str]
    requires_python: str | None


def _uv_owner_targets(
    context: _PythonContext,
    wanted: str,
    lane: Lane = _NO_LANE,
) -> list[dict[str, object]]:
    """Return the entries the owning project's uv edges name for *wanted*.

    Returns
    -------
    list[dict[str, object]]
        The lock entries those edges name, in dependency order.
    """
    owner = context.owner_entry
    if owner is None:
        return []
    found: list[dict[str, object]] = []
    for value in _lane_edges(owner, lane):
        entry = _uv_owner_entry(value, context.locked, wanted)
        if entry is None:
            continue
        if not _marker_applies(lane.marker, value, context.requires_python):
            continue
        if entry not in found:
            found.append(entry)
    return found


def _validated_python(
    entry: dict[str, object], name: str, requirement: str
) -> tuple[dict[str, object] | None, str | None]:
    """Return *entry* unless the uv lock's version contradicts the declaration."""
    version = entry_version(entry)
    if version is not None and satisfies(requirement, version, "uv") is False:
        return None, f"{name} {version} in uv.lock does not satisfy {requirement}"
    return entry, None


def _python_admits(requirement: str, entry: dict[str, object]) -> bool:
    """Return whether the uv declaration admits *entry* (an unknown stays admitted)."""
    version = entry_version(entry)
    return version is None or satisfies(requirement, version, "uv") is not False


def _matching_python(
    candidates: list[dict[str, object]], requirement: str
) -> list[dict[str, object]]:
    """Return the uv candidates whose version satisfies *requirement*."""
    return [
        entry
        for entry in candidates
        if (version := entry_version(entry)) is not None
        and satisfies(requirement, version, "uv") is True
    ]


class PythonPick(typ.NamedTuple):
    """The declaration facts one uv candidate is selected against."""

    name: str
    requirement: str
    preferred: cabc.Sequence[dict[str, object]]
    root_reason: str | None


def _preferred_python(
    candidates: list[dict[str, object]], pick: PythonPick
) -> dict[str, object] | None:
    """Return the one preferred candidate the declaration admits, if any."""
    identified = [
        entry
        for entry in preferred_candidates(candidates, pick.preferred)
        if _python_admits(pick.requirement, entry)
    ]
    return identified[0] if len(identified) == 1 else None


def _unique_python(
    candidates: list[dict[str, object]],
    pick: PythonPick,
) -> tuple[dict[str, object] | None, str | None]:
    """Return the one uv entry for *name* that the declaration selects.

    Returns
    -------
    tuple[dict[str, object] | None, str | None]
        The entry and None, or None and the reason the identity is unknown.
    """
    if len(candidates) == 1:
        return _validated_python(candidates[0], pick.name, pick.requirement)
    found = _preferred_python(candidates, pick)
    if found is not None:
        return found, None
    matching = _matching_python(candidates, pick.requirement)
    if len(matching) == 1:
        return matching[0], None
    return None, pick.root_reason or f"{pick.name} has more than one locked version"


def _python_candidates(
    locked: list[dict[str, object]], wanted: str
) -> list[dict[str, object]]:
    """Return the lock entries whose normalised name is *wanted*."""
    return [
        entry
        for entry in locked
        if (name := entry_name(entry)) is not None and normalise(name) == wanted
    ]


class PythonLookup(typ.NamedTuple):
    """One requirement's name, specifier, lock path and declaring lane."""

    name: str
    requirement: str
    lock: str
    lane: Lane = _NO_LANE


def _python_resolution(
    context: _PythonContext,
    lookup: PythonLookup,
) -> Resolution:
    """Return one Python requirement's locked identity and member edges."""
    name, requirement = lookup.name, lookup.requirement
    lock = lookup.lock
    wanted = normalise(name)
    candidates = _python_candidates(context.locked, wanted)
    if not candidates:
        return unresolved(f"{name} is not in uv.lock", lock)
    preferred = _uv_owner_targets(context, wanted, lookup.lane)
    entry, reason = _unique_python(
        candidates,
        PythonPick(wanted, requirement, preferred, context.root_reason),
    )
    if entry is None:
        return unresolved(reason or f"{name} has more than one locked version", lock)
    return _python_fact(context, entry, wanted, lock)


def _python_fact(
    context: _PythonContext,
    entry: dict[str, object],
    wanted: str,
    lock: str,
) -> Resolution:
    """Return one resolved Python requirement's identity and member edges."""
    owner_members = {
        member for member in context.members if normalise(member) == wanted
    }
    version = entry_version(entry) or ""
    return {
        "versions": [version],
        "lock": lock,
        "reason": None,
        "package_id": package_id(wanted, version, _uv_source(entry.get("source"))),
        "member_edges": merge_edges(
            context.members | context.requirement_names,
            _uv_member_edges(
                context.owner_entry, context.locked, owner_members | {wanted}
            ),
            _uv_member_edges(
                entry,
                context.locked,
                context.members | context.requirement_names,
            ),
        ),
    }


class PythonScope(typ.NamedTuple):
    """The relationship members, owning project and lane a lock is read for."""

    members: cabc.Collection[str]
    owner: str | None = None
    lane: Lane = _NO_LANE


def resolve_python(
    document: dict[str, object],
    lock: str,
    requirements: cabc.Mapping[str, str],
    scope: PythonScope,
) -> dict[str, Resolution]:
    """Return each Python requirement's locked identity and its owner's edges.

    Parameters
    ----------
    scope:
        The relationship members and the workspace member directory relative
        to the lock's workspace root, or None when the manifest is the lock's
        root project.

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
    locked = entries(document)
    owner_entry, root_reason = _uv_owner(locked, scope.owner)
    requires_value = document.get("requires-python")
    requires_python = requires_value if isinstance(requires_value, str) else None
    context = _PythonContext(
        locked,
        owner_entry,
        root_reason,
        set(scope.members),
        set(requirements),
        requires_python,
    )
    return {
        name: _python_resolution(
            context, PythonLookup(name, requirement, lock, scope.lane)
        )
        for name, requirement in requirements.items()
    }
