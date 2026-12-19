"""Read how Dependabot's configuration treats a published package.

The coverage fact answers four questions for one package in one directory:
which `updates` entry covers the directory, which group takes the package first
for each update class (document order is part of the configuration's meaning,
so a narrow group must precede a catch-all), whether an `ignore` rule protects
it, and which multi-ecosystem group, if any, the entry joins for it. Python
names are compared in their PEP 503 form, as Dependabot does for pip and uv.

`update-types` is evaluated per class because Dependabot files a pre-1.0 Cargo
`0.y` bump as a major update while the same transition is a minor update for a
Python project. A group that takes only minor and patch updates does not take
the bump that can break the family.

Dependabot builds one job per `updates` entry. When several entries cover the
same directory, the facts belong to the first entry that processes the package:
one that joins a multi-ecosystem group runs only that group, over the
dependencies its `patterns` take, and an entry that ignores the package skips
it. Because each job applies its own `ignore` rules, a package is held back
for an update class only when every job that reaches it ignores it for that
class; the fact records that answer per class.
"""

from __future__ import annotations

import fnmatch
import pathlib
import typing as typ

from .dependency_family_branch_scope import (
    directory_matches,
    entry_covers,
    entry_directories,
    has_unknown_branch_entry,
)
from .dependency_family_ignores import IgnoreRule, ignore_rules, is_ignored
from .dependency_family_shapes import mapping, normalise, sequence
from .dependency_family_update_types import (
    UPDATE_TYPES,
    breaking_update_type,
)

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


class Coverage(typ.TypedDict):
    """How Dependabot treats one declaration's published package name."""

    entry: int | None
    group: str | None
    catch_all: bool
    matching: list[str]
    matching_narrow: list[str]
    ignored: bool
    held_back_by_breaking: bool
    held_back_by_update_type: dict[str, bool]
    multi_group: str | None
    reason: str | None
    by_update_type: dict[str, GroupMatch | None]
    matching_narrow_by_update_type: dict[str, list[GroupMatch]]
    breaking_update_type: str | None
    multi_ecosystem_group: GroupMatch | None


def _group_types(value: object) -> list[str] | None:
    """Return the update classes a group names, without the semver prefix."""
    listed = sequence(value)
    if listed is None:
        return None
    return [str(item).removeprefix(_SEMVER_PREFIX) for item in listed]


def _patterns_match(group: dict[str, object], package: str) -> bool:
    """Return whether a group's patterns name *package* and no exclusion does."""
    patterns = sequence(group.get("patterns"))
    if patterns is None:
        return False
    excluded = sequence(group.get("exclude-patterns")) or []
    if any(fnmatch.fnmatchcase(package, str(pattern)) for pattern in excluded):
        return False
    return any(fnmatch.fnmatchcase(package, str(pattern)) for pattern in patterns)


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
    if group.get("applies-to", "version-updates") != "version-updates":
        return False
    if not _patterns_match(group, package):
        return False
    if not _takes_type(group, dependency_type):
        return False
    if update_type is None:
        return True
    classes = _group_types(group.get("update-types"))
    return classes is None or update_type in classes


def directories_of(manifest: str) -> list[str]:
    """Return a manifest's directory and each ancestor, as Dependabot directories.

    A workspace member is updated through its workspace root, so a covering
    entry for an ancestor directory covers the member too. The Cargo caller
    narrows this list to ancestors whose workspace actually lists the member;
    this function supplies the unfiltered chain.

    Returns
    -------
    list[str]
        The `/`-rooted directories from the manifest's own up to the root.
    """
    parent = pathlib.PurePosixPath(manifest).parent
    chain = [parent, *parent.parents]
    return ["/" + str(item).strip("./") if str(item) != "." else "/" for item in chain]


def _empty_types() -> dict[str, GroupMatch | None]:
    """Return a per-update-class map with every class unclaimed."""
    return dict.fromkeys(UPDATE_TYPES)


def _missing_coverage(reason: str, breaking: str | None) -> Coverage:
    """Return the coverage fact for a package no group configuration reaches."""
    return {
        "entry": None,
        "group": None,
        "catch_all": False,
        "matching": [],
        "matching_narrow": [],
        "ignored": False,
        "held_back_by_breaking": False,
        "held_back_by_update_type": dict.fromkeys(UPDATE_TYPES, False),
        "multi_group": None,
        "reason": reason,
        "by_update_type": _empty_types(),
        "matching_narrow_by_update_type": {kind: [] for kind in UPDATE_TYPES},
        "breaking_update_type": breaking,
        "multi_ecosystem_group": None,
    }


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


_PRODUCTION_GROUPS: typ.Final = frozenset({
    "default",
    "install_requires",
    "dependencies",
})


class Target(typ.NamedTuple):
    """The published package one declaration is matched as.

    `version` is the resolved or declared representative release, which
    identifies the update class that can break the current line, and `kind` is
    the dependency type Dependabot reads for the declaration, which a group's
    `dependency-type` filters on. Either may be unknown.
    """

    package: str
    version: str | None = None
    kind: str | None = None


class CoverageContext(typ.NamedTuple):
    """The Dependabot configuration and audited branch one lookup reads.

    Configuration and branch travel together through every coverage fact, so
    they are held as one value rather than passed beside each other.
    """

    config: ConfigFile | None
    branch: str | None = None


def declaration_type(ecosystem: str, section: str) -> str | None:
    """Return the dependency type Dependabot reads for one declaration.

    Dependabot decides a pip dependency's type from the group its parser
    recorded, and its production check names only `default`, `install_requires`
    and `dependencies`. A PEP 621 runtime dependency is therefore production,
    while a dependency-group entry, whose group is its own name, is
    development. `build-system.requires` is not a production group either.

    An optional dependency is read as Dependabot's implementation reads it:
    `optional-dependencies` members are recorded under their extra's name, and
    the pip production check treats `default`, `install_requires` and
    `dependencies` as production groups, so an extra named any of those is
    production and every other extra is development. The documentation calls
    all optional dependencies production, and that disagreement is an open bug
    (dependabot-core#10606); until it is fixed, the implementation is what the
    service does. Cargo and uv groups do not support `dependency-type`
    grouping, so those declarations match any group.

    Returns
    -------
    str | None
        ``production``, ``development``, or None for an ecosystem whose groups
        do not filter by type.
    """
    if ecosystem != "pip":
        return None
    name = section.split(":", 1)[0]
    extra = section.split(":", 1)[1] if ":" in section else None
    if name == "dependencies" or extra in _PRODUCTION_GROUPS:
        return "production"
    return "development"


def coverage(
    context: CoverageContext,
    ecosystem: str,
    directories: cabc.Sequence[str],
    target: Target,
) -> Coverage:
    """Return how Dependabot's configuration treats one published package.

    Parameters
    ----------
    context:
        The decoded Dependabot configuration or None, and the branch under
        audit used to compare each entry's `target-branch` (None when the
        checkout's branch cannot be established).
    ecosystem:
        The declaration's ecosystem, which selects the entry.
    directories:
        The directories that may cover the manifest, nearest first.
    target:
        The published package name Dependabot matches, the resolved or
        declared representative version, and the dependency type it reads for
        the declaration.

    Returns
    -------
    Coverage
        The covering entry, the group that takes the package for each update
        class, whether the first group is a catch-all, ignore-rule protection,
        and the reason when none could be established.
    """
    config, branch = context
    breaking = breaking_update_type(ecosystem, target.version)
    if config is None or config["error"] is not None:
        return _missing_coverage("no decodable Dependabot configuration", breaking)
    updates = sequence((mapping(config["parsed"]) or {}).get("updates"))
    if updates is None:
        return _missing_coverage(
            "the Dependabot configuration has no updates", breaking
        )
    python = ecosystem in {"pip", "uv"}
    if has_unknown_branch_entry(updates, ecosystem, directories, branch):
        return _missing_coverage(
            f"the audited branch is unknown, so a target-branch {ecosystem} "
            f"entry covering {directories[0]} cannot be compared",
            breaking,
        )
    covering = _covering_entries(updates, ecosystem, directories, branch)
    if not covering:
        return _missing_coverage(
            f"no {ecosystem} entry covers {directories[0]}", breaking
        )
    index, table = _handling_entry(config, covering, target.package, python=python)
    held_back = _held_back_by_update_type(
        config, covering, target.package, python=python
    )
    return {
        **_entry_coverage(
            config,
            index,
            table,
            _EntryQuery(ecosystem, directories, target, breaking, None),
        ),
        "ignored": _is_held_back(config, covering, target.package, python=python),
        "held_back_by_breaking": (breaking is not None and held_back[breaking]),
        "held_back_by_update_type": held_back,
        "multi_group": _multi_group(config, table, target.package, python=python),
    }


def _ignores_class(rules: list[IgnoreRule], update_type: str) -> bool:
    """Return whether a job's matching `ignore` rules hold back *update_type*.

    A rule with no `update-types` covers every class. A rule that also lists
    `versions` is partial evidence: it ignores only the versions it names, so
    it does not establish that the whole class is held back.

    Returns
    -------
    bool
        Whether one non-partial rule names the package and covers the class.
    """
    return any(
        rule["partial"] is False
        and (not rule["update_types"] or update_type in rule["update_types"])
        for rule in rules
    )


def _held_back_by_update_type(
    config: ConfigFile,
    covering: list[tuple[int, dict[str, object]]],
    package: str,
    *,
    python: bool,
) -> dict[str, bool]:
    """Return whether every job that reaches *package* ignores it per class.

    Dependabot builds one job per covering entry and each job applies its own
    `ignore` rules. A member is therefore held back for a class only when
    every job that can update it ignores it for that class: one ignoring
    entry beside another that still takes the package leaves the member free
    to move.

    Returns
    -------
    dict[str, bool]
        One answer per update class, false when no job reaches the package.
    """
    scoping = [
        ignore_rules(entry, package, python=python)
        for _, entry in covering
        if _scopes(config, entry, package, python=python)
    ]
    if not scoping:
        return dict.fromkeys(UPDATE_TYPES, False)
    return {
        update_type: all(_ignores_class(rules, update_type) for rules in scoping)
        for update_type in UPDATE_TYPES
    }


def _scopes(
    config: ConfigFile, entry: dict[str, object], package: str, *, python: bool
) -> bool:
    """Return whether *entry*'s job can update *package* at all.

    A plain entry covers every dependency in its directories. An entry that
    joins a multi-ecosystem group runs only that group, so it reaches the
    package only when its `patterns` take it.

    Returns
    -------
    bool
        Whether the entry's job would consider the package before its
        `ignore` rules are applied.
    """
    if entry.get("multi-ecosystem-group") is None:
        return True
    return _multi_group(config, entry, package, python=python) is not None


def _is_held_back(
    config: ConfigFile,
    covering: list[tuple[int, dict[str, object]]],
    package: str,
    *,
    python: bool,
) -> bool:
    """Return whether an `ignore` rule keeps every covering entry off *package*.

    A package one entry ignores and another processes is still updated, so an
    `ignore` rule protects it only when no covering entry handles it.

    Returns
    -------
    bool
        Whether the package is held back by an `ignore` rule.
    """
    if any(_processes(config, entry, package, python=python) for _, entry in covering):
        return False
    return any(is_ignored(entry, package, python=python) for _, entry in covering)


def _covering_entries(
    updates: list[object],
    ecosystem: str,
    directories: cabc.Sequence[str],
    branch: str | None = None,
) -> list[tuple[int, dict[str, object]]]:
    """Return every entry covering any applicable directory, without duplicates.

    A workspace member can be reached by a job for the member directory and a
    job for its workspace root, both of which may update the same dependency;
    the nearest job must not hide the other from holdback checks. Iterating
    the entries once also keeps a single entry whose globs match several
    directories from being counted twice.

    Returns
    -------
    list[tuple[int, dict[str, object]]]
        Index and entry, in document order; empty when none covers a directory.
    """
    return [
        (index, typ.cast("dict[str, object]", entry))
        for index, entry in enumerate(updates)
        if any(
            entry_covers(entry, ecosystem, directory, branch)
            for directory in directories
        )
    ]


def _handling_entry(
    config: ConfigFile,
    covering: list[tuple[int, dict[str, object]]],
    package: str,
    *,
    python: bool,
) -> tuple[int, dict[str, object]]:
    """Return the first covering entry that processes *package*.

    Dependabot builds one job per entry. An entry that joins a multi-ecosystem
    group runs only that group, over the dependencies its `patterns` take, and
    an entry that ignores a package skips it, so the facts belong to the first
    entry that does neither. When none processes the package the first covering
    entry answers, and its facts show the package is not taken by any group.

    Returns
    -------
    tuple[int, dict[str, object]]
        The entry's index and mapping.
    """
    for index, entry in covering:
        if _processes(config, entry, package, python=python):
            return index, entry
    return covering[0]


def _processes(
    config: ConfigFile, entry: dict[str, object], package: str, *, python: bool
) -> bool:
    """Return whether *entry*'s job considers *package* for a version update."""
    if entry.get("multi-ecosystem-group") is not None:
        return _multi_group(config, entry, package, python=python) is not None
    return not is_ignored(entry, package, python=python)


def _joined_group(config: ConfigFile, entry: dict[str, object]) -> str | None:
    """Return the defined multi-ecosystem group *entry* names, if any."""
    name = entry.get("multi-ecosystem-group")
    defined = mapping((mapping(config["parsed"]) or {}).get("multi-ecosystem-groups"))
    if defined is None or not isinstance(name, str):
        return None
    return name if name in defined else None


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
    if name is None:
        return None
    wanted = normalise(package) if python else package
    patterns = [str(pattern) for pattern in sequence(entry.get("patterns")) or []]
    comparable = [normalise(pattern) if python else pattern for pattern in patterns]
    taken = any(fnmatch.fnmatchcase(wanted, pattern) for pattern in comparable)
    return name if taken else None


def _matching_groups(
    groups: dict[str, object] | None, order: list[str] | None, target: Target
) -> tuple[list[str], list[str], dict[str, dict[str, object]]]:
    """Return groups that take the target package, the narrow ones, and bodies."""
    matching: list[str] = []
    narrow: list[str] = []
    bodies: dict[str, dict[str, object]] = {}
    for name in order or []:
        group = mapping((groups or {}).get(name))
        if group is None or not _group_takes(
            group, target.package, dependency_type=target.kind
        ):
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


def _narrow_for_type(query: _MatchQuery, multi: GroupMatch | None) -> list[GroupMatch]:
    """Return the narrow groups that take the package for one update class."""
    found = [
        _group_match(query.index, name, query.directory, query.bodies[name])
        for name in query.order or []
        if _narrow_takes(query.bodies, name, query)
    ]
    if multi is not None and not multi["catch_all"]:
        found.append(multi)
    return found


class _EntryQuery(typ.NamedTuple):
    """The declaration facts one covering entry is judged against."""

    ecosystem: str
    directories: cabc.Sequence[str]
    target: Target
    breaking: str | None
    multi: GroupMatch | None


def _type_maps(
    config: ConfigFile,
    index: int,
    entry: dict[str, object],
    query: _EntryQuery,
) -> tuple[dict[str, GroupMatch | None], dict[str, list[GroupMatch]]]:
    """Return the group that takes each update class and the narrow matches."""
    order = config["group_order"][index] if index < len(config["group_order"]) else None
    directory = _covering_directory(entry, query.directories)
    bodies = {
        name: table
        for name, raw in (mapping(entry.get("groups")) or {}).items()
        if (table := mapping(raw)) is not None
    }
    by_type: dict[str, GroupMatch | None] = {}
    narrow_by_type: dict[str, list[GroupMatch]] = {}
    for update_type in UPDATE_TYPES:
        match = _MatchQuery(
            order,
            bodies,
            query.target.package,
            update_type,
            index,
            directory,
            query.target.kind,
        )
        by_type[update_type] = _first_group(match) or query.multi
        narrow_by_type[update_type] = _narrow_for_type(match, query.multi)
    return by_type, narrow_by_type


def _entry_coverage(
    config: ConfigFile,
    index: int,
    entry: dict[str, object],
    query: _EntryQuery,
) -> Coverage:
    """Return the group coverage of a package in one covering entry.

    Returns
    -------
    Coverage
        The coverage fields for the entry, without the cross-entry `ignored`
        fact.
    """
    order = config["group_order"][index] if index < len(config["group_order"]) else None
    matching, narrow, _ = _matching_groups(
        mapping(entry.get("groups")), order, query.target
    )
    directory = _covering_directory(entry, query.directories)
    multi = _multi_ecosystem_match(
        config,
        index,
        entry,
        _MultiTarget(
            directory,
            query.target.package,
            query.ecosystem in {"pip", "uv"},
        ),
    )
    query = query._replace(multi=multi)
    by_type, narrow_by_type = _type_maps(config, index, entry, query)
    first = matching[0] if matching else None
    return {
        "entry": index,
        "group": first,
        "catch_all": first is not None and first not in narrow,
        "matching": matching,
        "matching_narrow": narrow,
        "ignored": False,
        "held_back_by_breaking": False,
        "held_back_by_update_type": dict.fromkeys(UPDATE_TYPES, False),
        "multi_group": None,
        "reason": None,
        "by_update_type": by_type,
        "matching_narrow_by_update_type": narrow_by_type,
        "breaking_update_type": query.breaking,
        "multi_ecosystem_group": multi,
    }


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
    for name in query.order or []:
        group = query.bodies.get(name)
        if group is not None and _group_takes(
            group,
            query.package,
            query.update_type,
            dependency_type=query.kind,
        ):
            return _group_match(query.index, name, query.directory, group)
    return None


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
