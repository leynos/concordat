"""Share the declaration fact shapes and the requirement helpers.

Both ecosystem collectors produce the same declaration shape, and both need to
read a requirement's form, a lock file, a resolution placeholder and the
Dependabot coverage of a directory. Keeping that vocabulary here means a Cargo
edge and a Python requirement are described by the same fields and the same
rules, rather than by two interpretations that could drift apart.
"""

from __future__ import annotations

import re
import tomllib
import typing as typ

from .dependency_family_branch_scope import (
    directory_matches,
    entry_branch_unknown,
    entry_directories,
    entry_targets_audited_branch,
)
from .dependency_family_coverage import (
    Coverage,
    CoverageContext,
    mapping,
    sequence,
)
from .dependency_family_versions import (
    lowest_version,
    without_outer_parentheses,
)
from .fs_probe import probe_file

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    from .dependabot_envelope import ConfigFile
    from .dependency_family_resolution import Resolution


class CollectionContext(typ.NamedTuple):
    """The checkout, configuration, audited branch and problem list in force."""

    checkout: pathlib.Path
    config: ConfigFile | None
    branch: str | None
    problems: list[str]


class Declaration(typ.TypedDict):
    """One dependency edge declared in a governed manifest.

    Attributes
    ----------
    section:
        The manifest table the edge sits in.
    target:
        The Cargo target the table applies to, or None.
    feature_context:
        The features the edge is declared under, kept apart from the update
        decision so an optional lane is visible as evidence.
    """

    manifest: str
    ecosystem: str
    section: str
    target: str | None
    optional: bool
    in_default: bool
    # The project feature lanes that activate an optional dependency, and
    # whether the `default` feature is one of them. An optional dependency is
    # not necessarily absent from a default build: `[features] default = [...]`
    # can turn it on, so both facts are recorded rather than inferred.
    activating_features: list[str]
    in_default_feature: bool
    default_features: bool | None
    requested_features: list[str]
    extras: list[str]
    markers: str | None
    workspace_inherited: bool
    declared_name: str
    package: str
    requirement: str
    requirement_kind: str
    upper_bounded: bool
    lowest_known: str | None
    resolved: Resolution
    coverage: Coverage


class Monitoring(typ.TypedDict):
    """Whether an ecosystem's native Dependabot entry covers a project.

    Attributes
    ----------
    native:
        The ecosystem Dependabot should update the project with: ``cargo``,
        ``uv`` when a `uv.lock` is present, otherwise ``pip``.
    covered:
        The ecosystems that have an entry covering the directory.
    duplicate:
        Whether both `pip` and `uv` entries cover the same project.
    reason:
        Why monitoring cannot be judged, or None when the covered set is
        definite. A `target-branch` entry whose branch cannot be compared with
        an unknown audited branch leaves coverage uncertain rather than
        confirming a missing entry.
    """

    manifest: str
    directory: str
    native: str
    covered: list[str]
    duplicate: bool
    reason: str | None


def text(value: object) -> str | None:
    """Return a non-blank scalar as text, or None."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def strings(value: object) -> list[str]:
    """Return a list's non-blank string items, in order."""
    return [
        item.strip()
        for item in sequence(value) or []
        if isinstance(item, str) and item.strip()
    ]


def classify(requirement: str) -> tuple[str, bool]:
    """Return how a requirement constrains its package, and whether it is bounded.

    An exact pin is not an upper bound: it is the very thing a version-update
    pull request replaces. A bound is an explicit `<`, `<=` or tilde clause.

    Returns
    -------
    tuple[str, bool]
        The requirement kind (`exact`, `bounded`, `caret` or `open`) and
        whether it carries an explicit upper bound.
    """
    literal = without_outer_parentheses(requirement)
    if not literal or literal == "*":
        return "open", False
    bounded = any(
        clause.strip().startswith(("<", "~"))
        for clause in literal.split(",")
        if clause.strip()
    )
    if bounded:
        return "bounded", True
    if re.fullmatch(r"(?:==|=)\s*[^*,<>~\s]+", literal):
        return "exact", False
    return "caret", False


def read_lock(lock: pathlib.Path) -> tuple[dict[str, object], str | None]:
    """Return a decoded lock file, or why it could not be read."""
    probe = probe_file(lock)
    if probe.read_error is not None:
        return {}, f"cannot read {lock.name}: {probe.read_error}"
    if not probe.present:
        return {}, f"{lock.name} is absent"
    try:
        return tomllib.loads(lock.read_text(encoding="utf-8")), None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as error:
        return {}, f"cannot parse {lock.name}: {error}"


def no_resolution(reason: str, lock: str | None) -> Resolution:
    """Return a resolution carrying only the reason it could not be made."""
    return {
        "versions": [],
        "lock": lock,
        "reason": reason,
        "package_id": None,
        "member_edges": {},
    }


def representative(requirement: str, resolved: Resolution) -> str | None:
    """Return the version whose update class can break the declared line."""
    if resolved["versions"]:
        return resolved["versions"][0]
    return lowest_version(requirement)


def monitoring_coverage(
    context: CoverageContext,
    directories: cabc.Sequence[str],
    *,
    native: str,
) -> tuple[list[str], str | None]:
    """Return the ecosystems covering a project and any uncertainty reason.

    A workspace member is updated through its workspace root, so the caller
    passes the member's own directory and the ancestor workspace directories
    that actually list it. Dependabot then needs only one native entry anywhere
    on that chain. An entry whose `target-branch` cannot be compared with an
    unknown audited branch leaves native coverage uncertain rather than
    reporting a missing entry.

    Returns
    -------
    tuple[list[str], str | None]
        The distinct ecosystems covering the declared surface, and why that
        set is uncertain when a relevant target-branch entry was excluded.
    """
    config, branch = context
    if config is None or config["error"] is not None:
        return [], None
    tables = _update_tables(config)
    covered = _covered_ecosystems(tables, directories, branch)
    reason = _unknown_branch_reason(tables, directories, native=native, branch=branch)
    return covered, reason


def _update_tables(config: ConfigFile) -> list[dict[str, object]]:
    """Return the configuration's `updates` entries that are mappings."""
    updates = sequence((mapping(config["parsed"]) or {}).get("updates")) or []
    return [table for entry in updates if (table := mapping(entry)) is not None]


def _covered_ecosystems(
    tables: list[dict[str, object]],
    directories: cabc.Sequence[str],
    branch: str | None,
) -> list[str]:
    """Return the sorted ecosystems with an entry covering *directories*."""
    return sorted({
        str(table["package-ecosystem"])
        for table in tables
        if isinstance(table.get("package-ecosystem"), str)
        and _monitors(table, directories, branch)
    })


def _unknown_branch_reason(
    tables: list[dict[str, object]],
    directories: cabc.Sequence[str],
    *,
    native: str,
    branch: str | None,
) -> str | None:
    """Return why native coverage is uncertain, or None when it is definite."""
    if not _relevant_branch_unknown(tables, directories, native=native, branch=branch):
        return None
    return (
        "the audited branch is unknown, so a target-branch entry covering "
        f"{directories[0]} cannot be compared"
    )


def _relevant_ecosystems(native: str) -> frozenset[str]:
    """Return the ecosystems whose coverage can change one project's fact."""
    if native in {"pip", "uv"}:
        return frozenset({"pip", "uv"})
    return frozenset({native})


def _relevant_branch_unknown(
    tables: list[dict[str, object]],
    directories: cabc.Sequence[str],
    *,
    native: str,
    branch: str | None,
) -> bool:
    """Return whether a relevant target-branch entry cannot be compared."""
    if branch is not None:
        return False
    relevant = _relevant_ecosystems(native)
    return any(
        table.get("package-ecosystem") in relevant
        and entry_branch_unknown(table, branch)
        and _entry_covers(table, directories)
        for table in tables
    )


def _monitors(
    table: dict[str, object], directories: cabc.Sequence[str], branch: str | None
) -> bool:
    """Return whether one `updates` entry monitors this checkout's manifests.

    A `target-branch` entry aimed at another branch updates that branch's
    manifests, so it covers neither those manifests nor their dependency
    families.

    Returns
    -------
    bool
        Whether the entry applies to the manifests under *directories*.
    """
    return entry_targets_audited_branch(table, branch) and _entry_covers(
        table, directories
    )


def _entry_covers(table: dict[str, object], directories: cabc.Sequence[str]) -> bool:
    """Return whether one `updates` entry's directories reach any *directories*.

    Returns
    -------
    bool
        Whether an entry directory pattern matches one of the given paths.
    """
    return any(
        directory_matches(pattern, directory)
        for pattern in entry_directories(table)
        for directory in directories
    )
