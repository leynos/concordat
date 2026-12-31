"""Resolve a Cargo declaration to the exact entry its lock records.

A relationship between crates is a statement about resolved identities. The
declaring package's own lock edge tells the audit which entry it actually
builds when a name appears more than once, but a stale edge never overrides
the declared range, and a single locked version the declaration excludes is
unresolved rather than silently adopted.
"""

from __future__ import annotations

import re
import typing as typ
from urllib.parse import unquote

from .dependency_family_coverage import sequence
from .dependency_family_resolution_facts import (
    Resolution,
    entries,
    entry_name,
    entry_version,
    merge_edges,
    package_id,
    preferred_candidates,
    requirement_holds,
    unresolved,
)
from .dependency_family_versions import satisfies

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_CARGO_EDGE: typ.Final = re.compile(
    r"^(?P<name>\S+)(?:\s+(?P<version>\S+))?(?:\s+\((?P<source>.*)\))?$"
)


class CargoScope(typ.NamedTuple):
    """The manifest identity and relationship members a Cargo lock is read for."""

    manifest_name: str | None
    manifest_version: str | None
    members: cabc.Collection[str]


def _holds(requirement: str | None, entry: dict[str, object]) -> bool | None:
    """Return whether *entry* satisfies *requirement*, or None when unknown."""
    return requirement_holds(requirement, entry_version(entry), "cargo")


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
    if _holds(requirement, entry) is False:
        return None, (
            f"{name} {entry_version(entry)} in the lock does not satisfy {requirement}"
        )
    return entry, None


def _candidates(locked: list[dict[str, object]], name: str) -> list[dict[str, object]]:
    """Return the locked entries carrying *name*."""
    return [entry for entry in locked if entry_name(entry) == name]


def _cargo_admits(requirement: str | None, entry: dict[str, object]) -> bool:
    """Return whether the declaration admits *entry* (an unknown stays admitted)."""
    return _holds(requirement, entry) is not False


def _matching_cargo(
    candidates: list[dict[str, object]], requirement: str
) -> list[dict[str, object]]:
    """Return the candidates whose version satisfies *requirement*."""
    return [
        entry
        for entry in candidates
        if (version := entry_version(entry)) is not None
        and satisfies(requirement, version, "cargo") is True
    ]


_GIT_URL: typ.Final = re.compile(
    r"^git\+(?P<url>[^?#]*)(?:\?(?P<query>[^#]*))?(?:#(?P<commit>.*))?$"
)


def _canonical_git_url(url: str) -> str:
    """Return a git URL in the form Cargo compares it in.

    Cargo strips a trailing slash and a `.git` suffix before recording a git
    source, so a declaration written either way names the same entry.

    Returns
    -------
    str
        The URL without its trailing slash or `.git` suffix.
    """
    stripped = url.rstrip("/")
    return stripped.removesuffix(".git")


def _git_matches(entry_source: object, declared: str) -> bool:
    """Return whether a lock's git source is the one a declaration names.

    Cargo appends the reference it resolved as a query and the exact commit as
    a fragment, so a lock source is `git+URL?branch=main#<sha>` where the
    declaration names `git = "URL"` and `branch = "main"`. A declaration that
    names no reference tracks the default branch, which Cargo records with no
    query at all, so a locked `?branch=next` is a different source even when it
    is the only entry the repository has. The base URLs are compared in Cargo's
    canonical form, and the declared reference must be the recorded one.

    Returns
    -------
    bool
        Whether the entry's source is the declared git source.
    """
    if not isinstance(entry_source, str):
        return False
    wanted = _GIT_URL.match(declared)
    found = _GIT_URL.match(entry_source)
    if wanted is None or found is None:
        return False
    if not _same_repository(wanted.group("url"), found.group("url")):
        return False
    recorded = _query_parts(found.group("query"))
    declared_query = wanted.group("query")
    if declared_query is None:
        return not recorded
    return _query_parts(declared_query) <= recorded


def _same_repository(left: str, right: str) -> bool:
    """Return whether two git URLs name the same repository.

    Returns
    -------
    bool
        Whether the URLs are equal in Cargo's canonical form.
    """
    return _canonical_git_url(left) == _canonical_git_url(right)


def _query_parts(query: str | None) -> set[str]:
    """Return one git source query's decoded `key=value` parts.

    Cargo percent-encodes the reference in the lock, so `branch=feature/x` is
    recorded as `branch=feature%2Fx`. Decoding both sides keeps a reference
    containing `/`, `+`, `#` or `$` matchable.

    Returns
    -------
    set[str]
        The decoded parts, with an absent query giving an empty set.
    """
    return {unquote(part) for part in filter(None, (query or "").split("&"))}


def _source_candidates(
    candidates: list[dict[str, object]], source: str | None
) -> list[dict[str, object]]:
    """Return the candidates a declared source selects, when it can select.

    A `git+URL` declaration names the exact source its lock entry records, so
    the entries from any other source are not candidates. A named registry
    declaration gives only a registry name; the lock records the registry's
    URL, which comes from the Cargo configuration this audit does not read, so
    the name cannot narrow the entries and they are left as they are.

    Returns
    -------
    list[dict[str, object]]
        The candidates the declaration could resolve to.
    """
    if source is None:
        return candidates
    if source.startswith("git+"):
        return [
            entry for entry in candidates if _git_matches(entry.get("source"), source)
        ]
    return candidates


class Wanted(typ.NamedTuple):
    """One declaration the lock is asked to resolve.

    `source` is the alternative source the declaration names, as `git+URL` or
    `registry:name`; it keeps two aliases of one package apart.
    """

    name: str
    requirement: str | None
    source: str | None = None


def _unique_entry(
    locked: list[dict[str, object]],
    wanted: Wanted,
    preferred: cabc.Sequence[dict[str, object]] = (),
) -> tuple[dict[str, object] | None, str | None]:
    """Return the one entry for *name* that satisfies *requirement*, or why not.

    Parameters
    ----------
    locked:
        The lock's package entries.
    wanted:
        The declared package, its requirement and its declared source.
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
    named = _candidates(locked, wanted.name)
    candidates = _source_candidates(named, wanted.source)
    if not candidates:
        if named:
            return None, f"{wanted.name} is not in the lock from {wanted.source}"
        return None, f"{wanted.name} is not in the lock"
    if len(candidates) == 1:
        return _validated_candidate(candidates[0], wanted.name, wanted.requirement)
    found = _preferred_entry(candidates, preferred, wanted.requirement)
    if found is not None:
        return found, None
    found = _specifier_entry(candidates, wanted.requirement)
    if found is not None:
        return found, None
    return None, f"{wanted.name} has more than one locked version"


def _preferred_entry(
    candidates: list[dict[str, object]],
    preferred: cabc.Sequence[dict[str, object]],
    requirement: str | None,
) -> dict[str, object] | None:
    """Return the one preferred candidate the declaration admits, if any."""
    identified = [
        entry
        for entry in preferred_candidates(candidates, preferred)
        if _cargo_admits(requirement, entry)
    ]
    return identified[0] if len(identified) == 1 else None


def _specifier_entry(
    candidates: list[dict[str, object]], requirement: str | None
) -> dict[str, object] | None:
    """Return the one candidate the requirement selects, if it can."""
    if not requirement:
        return None
    matching = _matching_cargo(candidates, requirement)
    return matching[0] if len(matching) == 1 else None


def _owner_targets(
    owner: dict[str, object] | None,
    locked: list[dict[str, object]],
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
    return _owner_entries(owner, locked, name)


def _owner_entries(
    owner: dict[str, object], locked: list[dict[str, object]], name: str
) -> list[dict[str, object]]:
    """Return the distinct entries the owner's edges name for *name*."""
    found: list[dict[str, object]] = []
    for text in sequence(owner.get("dependencies")) or []:
        entry = _owner_entry(text, locked, name)
        if entry is not None and entry not in found:
            found.append(entry)
    return found


def _owner_entry(
    text: object, locked: list[dict[str, object]], name: str
) -> dict[str, object] | None:
    """Return the entry one owner edge names, when it names *name*."""
    if not isinstance(text, str):
        return None
    entry = _cargo_edge(text, locked)
    if entry is None or entry_name(entry) != name:
        return None
    return entry


def _cargo_edge_matches(
    entry: dict[str, object], name: str, version: str | None, source: str | None
) -> bool:
    """Return whether a Cargo lock entry satisfies one dependency edge."""
    if entry_name(entry) != name:
        return False
    if version is not None and entry_version(entry) != version:
        return False
    if source is not None:
        # Cargo writes an edge's source without the resolved `#commit` fragment
        # the package row carries, so the two are compared up to the fragment.
        # Without this, two git rows of one name and version both fail to match
        # their edge and the owner link is lost.
        return _without_fragment(entry.get("source")) == _without_fragment(source)
    return True


def _without_fragment(source: object) -> object:
    """Return a Cargo source without its `#<commit>` fragment."""
    return source.split("#", 1)[0] if isinstance(source, str) else source


def _cargo_edge(text: str, locked: list[dict[str, object]]) -> dict[str, object] | None:
    """Return the package entry one Cargo lock dependency edge names.

    A source-less edge can name a crate the lock records twice, once from a
    local path and once from a registry at the same name and version. Cargo
    selects the unique local entry, so the edge never depends on which table
    row happens to come first: a unique match is taken, otherwise the single
    source-less entry, and only genuine ambiguity resolves to nothing.

    Returns
    -------
    dict[str, object] | None
        The entry the edge names, or None when it is genuinely ambiguous.
    """
    match = _CARGO_EDGE.match(text.strip())
    if match is None:
        return None
    wanted = (match.group("name"), match.group("version"), match.group("source"))
    matches = [entry for entry in locked if _cargo_edge_matches(entry, *wanted)]
    if len(matches) == 1:
        return matches[0]
    if wanted[2] is not None:
        return None
    return _unique_local(matches)


def _unique_local(matches: list[dict[str, object]]) -> dict[str, object] | None:
    """Return the one source-less entry, as Cargo's path rule reads it."""
    local = [entry for entry in matches if entry.get("source") is None]
    return local[0] if len(local) == 1 else None


def _edge_identity(
    text: object, locked: list[dict[str, object]], members: set[str]
) -> tuple[str, str] | None:
    """Return the member name and identity one Cargo lock edge records."""
    if not isinstance(text, str):
        return None
    entry = _cargo_edge(text, locked)
    if entry is None:
        return None
    name = entry_name(entry)
    version = entry_version(entry)
    if name is None or version is None:
        return None
    if name not in members:
        return None
    return name, package_id(name, version, entry.get("source"))


def _member_edges(
    owner: dict[str, object] | None,
    locked: list[dict[str, object]],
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
    if owner is None:
        return {member: [] for member in sorted(set(members))}
    found = _collect_edges(owner, locked, set(members))
    return {member: sorted(set(ids)) for member, ids in found.items()}


def _collect_edges(
    owner: dict[str, object], locked: list[dict[str, object]], members: set[str]
) -> dict[str, list[str]]:
    """Return each member's identities as the owner's edges record them."""
    found: dict[str, list[str]] = {member: [] for member in sorted(members)}
    for text in sequence(owner.get("dependencies")) or []:
        identity = _edge_identity(text, locked, members)
        if identity is not None:
            found[identity[0]].append(identity[1])
    return found


def _owner_matches(entry: dict[str, object], name: str, version: str | None) -> bool:
    """Return whether a lock entry is the manifest's own package."""
    if entry_name(entry) != name:
        return False
    return version is None or entry_version(entry) == version


def _owner_source(entry: dict[str, object]) -> object:
    """Return a lock entry's source, which Cargo omits for a local package."""
    return entry.get("source")


def _owner(
    locked: list[dict[str, object]],
    manifest_name: str | None,
    manifest_version: str | None,
) -> tuple[dict[str, object] | None, str | None]:
    """Return the lock entry for the manifest's own package, or why not.

    Cargo omits `source` for a local path package, so a source-less entry is the
    manifest's own package even when a registry crate shares its name and
    version. Registry entries are considered only when no local one exists.

    Returns
    -------
    tuple[dict[str, object] | None, str | None]
        The owning entry, or None and the reason it is unknown.
    """
    if manifest_name is None:
        return None, "the manifest does not name a package"
    matches = [
        entry
        for entry in locked
        if _owner_matches(entry, manifest_name, manifest_version)
    ]
    local = [entry for entry in matches if _owner_source(entry) is None]
    if len(local) == 1:
        return local[0], None
    if len(local) > 1:
        return None, f"{manifest_name} has more than one locked version"
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, f"{manifest_name} has more than one locked version"
    return None, f"{manifest_name} is not in the lock"


def resolve_cargo(
    document: dict[str, object],
    lock: str,
    requirements: cabc.Mapping[tuple[str, str | None], str],
    scope: CargoScope,
) -> dict[tuple[str, str | None], Resolution]:
    """Return each declared package's locked identity and the owner's edges.

    Parameters
    ----------
    document:
        The decoded `Cargo.lock`.
    lock:
        The lock path relative to the checkout, recorded as evidence.
    requirements:
        Declared package and source to requirement, used to disambiguate a
        package the lock records at more than one version or from more than
        one source.
    scope:
        The reading manifest's package identity and the members whose edges
        are recorded.

    Returns
    -------
    dict[tuple[str, str | None], Resolution]
        One resolution per declared package and source. `member_edges` records
        the edge from the declaring package to the package being resolved, plus the
        resolved entry's own edges to the other members. Edges to unrelated
        siblings are not repeated: two members that merely coexist in one
        manifest do not show that either links the other.
    """
    locked = entries(document)
    owner, _ = _owner(locked, scope.manifest_name, scope.manifest_version)
    results: dict[tuple[str, str | None], Resolution] = {}
    for (name, source), requirement in requirements.items():
        preferred = _owner_targets(owner, locked, name)
        entry, reason = _unique_entry(
            locked, Wanted(name, requirement, source), preferred
        )
        key = (name, source)
        if entry is None:
            results[key] = {
                **unresolved(reason or f"{name} is not in the lock", lock),
                "member_edges": merge_edges(scope.members),
            }
            continue
        version = entry_version(entry) or ""
        results[key] = {
            "versions": [version],
            "lock": lock,
            "reason": None,
            "package_id": package_id(name, version, entry.get("source")),
            "member_edges": merge_edges(
                scope.members,
                _member_edges(owner, locked, {name}),
                _member_edges(entry, locked, scope.members),
            ),
        }
    return results
