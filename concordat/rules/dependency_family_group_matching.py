"""Match Dependabot groups and multi-ecosystem groups against a package.

These helpers turn the declarative `groups` and `multi-ecosystem-groups`
tables into the per-update-class matches the dependency-family coverage fact
records. They read only the decoded configuration: document order decides which
group takes a package first, `patterns` and `exclude-patterns` decide
membership, and a multi-ecosystem group applies only when both the entry and
the top-level table name it.
"""

from __future__ import annotations

import fnmatch
import typing as typ

from .dependency_family_branch_scope import directory_matches, entry_directories
from .dependency_family_shapes import mapping, normalise, sequence

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .dependabot_envelope import ConfigFile

_SEMVER_PREFIX: typ.Final = "version-update:semver-"
_SINGLE: typ.Final = "single"
_MULTI: typ.Final = "multi"


class GroupMatch(typ.TypedDict):
    """One group that takes a package for an update class."""

    entry: int
    group: str
    directory: str
    catch_all: bool
    selection: str


def _group_types(value: object) -> list[str] | None:
    """Return the update classes a group names, without the semver prefix."""
    listed = sequence(value)
    if listed is None:
        return None
    return [str(item).removeprefix(_SEMVER_PREFIX) for item in listed]


def _matches_any(patterns: cabc.Sequence[object], package: str) -> bool:
    """Return whether any Dependabot glob in *patterns* takes *package*."""
    return any(fnmatch.fnmatchcase(package, str(pattern)) for pattern in patterns)


def _patterns_match(group: dict[str, object], package: str) -> bool:
    """Return whether a group's patterns name *package* and no exclusion does."""
    patterns = sequence(group.get("patterns"))
    if patterns is None:
        return False
    excluded = sequence(group.get("exclude-patterns")) or []
    return not _matches_any(excluded, package) and _matches_any(patterns, package)


def _is_catch_all(group: dict[str, object]) -> bool:
    """Return whether a group's patterns contain `*` anywhere."""
    return any(str(pattern) == "*" for pattern in sequence(group.get("patterns")) or [])


def _takes_type(group: dict[str, object], dependency_type: str | None) -> bool:
    """Return whether a group's `dependency-type` admits the declaration.

    A group that names no `dependency-type` takes both kinds, and a declaration
    whose kind the audit cannot establish is not excluded by one. Dependabot
    filters only pip groups by `dependency-type`; cargo and uv groups do not
    support the key, so those declarations pass None here.

    Returns
    -------
    bool
        Whether the group's type, if it names one, matches the declaration.
    """
    wanted = group.get("dependency-type")
    if not isinstance(wanted, str) or dependency_type is None:
        return True
    return wanted == dependency_type


def _update_type_takes(group: dict[str, object], update_type: str | None) -> bool:
    """Return whether the group's `update-types` admits *update_type*."""
    if update_type is None:
        return True
    classes = _group_types(group.get("update-types"))
    return classes is None or update_type in classes


def _group_takes(
    group: dict[str, object],
    package: str,
    update_type: str | None = None,
    *,
    dependency_type: str | None = None,
) -> bool:
    """Return whether *group* takes one update of *package*.

    Returns
    -------
    bool
        Whether the group applies and, when an update class is given, lists
        that class (or lists none and so takes every class).
    """
    return (
        group.get("applies-to", "version-updates") == "version-updates"
        and _patterns_match(group, package)
        and _takes_type(group, dependency_type)
        and _update_type_takes(group, update_type)
    )


def _covering_directory(
    entry: dict[str, object], directories: cabc.Sequence[str]
) -> str:
    """Return the first directory of *directories* the entry covers."""
    return next(
        directory
        for directory in directories
        if any(
            directory_matches(pattern, directory)
            for pattern in entry_directories(entry)
        )
    )


def _joined_group(config: ConfigFile, entry: dict[str, object]) -> str | None:
    """Return the defined multi-ecosystem group *entry* names, if any."""
    name = entry.get("multi-ecosystem-group")
    defined = mapping((mapping(config["parsed"]) or {}).get("multi-ecosystem-groups"))
    if defined is None or not isinstance(name, str):
        return None
    return name if name in defined else None


def _entry_patterns_take(
    entry: dict[str, object], package: str, *, python: bool
) -> bool:
    """Return whether the entry's `patterns` take *package* in its ecosystem."""
    wanted = normalise(package) if python else package
    patterns = [
        normalise(str(pattern)) if python else str(pattern)
        for pattern in sequence(entry.get("patterns")) or []
    ]
    return _matches_any(patterns, wanted)


def _multi_group(
    config: ConfigFile, entry: dict[str, object], package: str, *, python: bool
) -> str | None:
    """Return the multi-ecosystem group *entry* joins for *package*, if any.

    Dependabot folds the updates of every entry that names one group into a
    single pull request, so the name is a fact only when the whole chain holds:
    the entry names a group the file defines at the top level, and the entry's
    `patterns` take the package. A named but undefined group, or patterns that
    miss the package, leave it outside the group.

    Returns
    -------
    str | None
        The group name, or None when the package is not in a defined group.
    """
    name = _joined_group(config, entry)
    if name is None or not _entry_patterns_take(entry, package, python=python):
        return None
    return name


def _matching_body(
    groups: dict[str, object] | None,
    name: str,
    package: str,
    dependency_type: str | None,
) -> dict[str, object] | None:
    """Return the body of *name* when its group takes *package*, else None."""
    group = mapping((groups or {}).get(name))
    if group is None or not _group_takes(
        group, package, dependency_type=dependency_type
    ):
        return None
    return group


def _matching_groups(
    groups: dict[str, object] | None,
    order: list[str] | None,
    package: str,
    dependency_type: str | None,
) -> tuple[list[str], list[str], dict[str, dict[str, object]]]:
    """Return groups that take *package*, the narrow ones, and their bodies."""
    matching: list[str] = []
    narrow: list[str] = []
    bodies: dict[str, dict[str, object]] = {}
    for name in order or []:
        group = _matching_body(groups, name, package, dependency_type)
        if group is None:
            continue
        bodies[name] = group
        matching.append(name)
        if not _is_catch_all(group):
            narrow.append(name)
    return matching, narrow, bodies


def _narrow_takes(
    bodies: dict[str, dict[str, object]],
    name: str,
    query: _MatchQuery,
) -> bool:
    """Return whether the group *name* takes the package for its update class."""
    group = bodies.get(name)
    if group is None or _is_catch_all(group):
        return False
    return _group_takes(
        group, query.package, query.update_type, dependency_type=query.kind
    )


class _MatchQuery(typ.NamedTuple):
    """The groups and update class one declaration is matched against."""

    order: list[str] | None
    bodies: dict[str, dict[str, object]]
    package: str
    update_type: str
    index: int
    directory: str
    kind: str | None


def _narrow_names(query: _MatchQuery) -> list[str]:
    """Return the ordered group names that take the package's update class."""
    return [
        name for name in query.order or [] if _narrow_takes(query.bodies, name, query)
    ]


def _narrow_for_type(query: _MatchQuery, multi: GroupMatch | None) -> list[GroupMatch]:
    """Return the narrow groups that take the package for one update class."""
    found = [
        _group_match(query.index, name, query.directory, query.bodies[name])
        for name in _narrow_names(query)
    ]
    if multi is not None and not multi["catch_all"]:
        found.append(multi)
    return found


def _group_match(
    index: int, name: str, directory: str, group: dict[str, object]
) -> GroupMatch:
    """Return the coverage match of one single-ecosystem group."""
    return {
        "entry": index,
        "group": name,
        "directory": directory,
        "catch_all": _is_catch_all(group),
        "selection": _SINGLE,
    }


def _first_group(query: _MatchQuery) -> GroupMatch | None:
    """Return the first group in document order that takes one update class."""
    name = next(
        (
            candidate
            for candidate in query.order or []
            if (group := query.bodies.get(candidate)) is not None
            and _group_takes(
                group,
                query.package,
                query.update_type,
                dependency_type=query.kind,
            )
        ),
        None,
    )
    if name is None:
        return None
    group = query.bodies[name]
    return _group_match(query.index, name, query.directory, group)


class _MultiTarget(typ.NamedTuple):
    """The directory, package and language family a multi-group match reads."""

    directory: str
    package: str
    python: bool


def _multi_ecosystem_match(
    config: ConfigFile,
    index: int,
    entry: dict[str, object],
    target: _MultiTarget,
) -> GroupMatch | None:
    """Return the multi-ecosystem group *entry* joins for *package*, if any.

    A multi-ecosystem group has no `update-types`: Dependabot selects the
    entry's dependencies by `patterns` and consolidates every ecosystem that
    names the group into one pull request. Membership therefore covers every
    update class, and the match is a fact the policy may treat as a group that
    takes the package.

    Returns
    -------
    GroupMatch | None
        The match, or None when the entry joins no defined group for the
        package.
    """
    name = _multi_group(config, entry, target.package, python=target.python)
    if name is None:
        return None
    return {
        "entry": index,
        "group": name,
        "directory": target.directory,
        "catch_all": _is_catch_all({"patterns": entry.get("patterns")}),
        "selection": _MULTI,
    }
