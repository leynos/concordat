"""Compare Dependabot entry scope with the branch the checkout is reading.

An `updates` entry without `target-branch` updates the default branch, which
is the branch the audit reads. An entry naming a target branch applies only
when that branch is the audited one. When the checkout is detached its branch
is unknown, and an entry naming a target branch cannot be confirmed as covering
or excluded, so the affected facts stay uncertain instead of reporting missing
coverage.
"""

from __future__ import annotations

import re
import typing as typ

from .dependency_family_shapes import mapping, sequence

if typ.TYPE_CHECKING:
    import collections.abc as cabc


def directory_matches(pattern: str, directory: str) -> bool:
    """Return whether a Dependabot directory glob covers *directory*.

    `*` stays within one path segment and `**` spans segments, as Dependabot
    reads them; a leading or trailing slash is optional in the configuration.

    Returns
    -------
    bool
        Whether the glob covers the directory.
    """
    wanted = "/" + directory.strip("/")
    glob = "/" + pattern.strip("/")
    tokens = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    regex = "".join(
        tokens.get(part, re.escape(part)) for part in re.split(r"(\*\*/|\*\*|\*)", glob)
    )
    return re.fullmatch(regex, wanted) is not None


def entry_directories(entry: dict[str, object]) -> list[str]:
    """Return the directories one `updates` entry lists.

    Returns
    -------
    list[str]
        The entry's directory globs, in configuration order.
    """
    listed = sequence(entry.get("directories"))
    if listed is not None:
        return [str(item) for item in listed]
    single = entry.get("directory")
    return [str(single)] if single is not None else []


def entry_targets_audited_branch(table: dict[str, object], branch: str | None) -> bool:
    """Return whether one `updates` entry applies to the branch under audit.

    An entry without `target-branch` updates the default branch, which is the
    branch the audit reads. An entry naming a target branch applies only when
    that branch is the audited one; a branch that cannot be determined leaves
    the entry unconfirmed rather than counted.

    Returns
    -------
    bool
        Whether the entry's branch scope includes the audited branch.
    """
    target = table.get("target-branch")
    if target is None:
        return True
    return branch is not None and target == branch


def entry_branch_unknown(table: dict[str, object], branch: str | None) -> bool:
    """Return whether an entry's target branch cannot be compared.

    Returns
    -------
    bool
        Whether the entry names a target branch and the audited branch is
        unknown.
    """
    return branch is None and table.get("target-branch") is not None


def entry_scope_matches(
    table: dict[str, object], ecosystem: str, directory: str
) -> bool:
    """Return whether one entry names *ecosystem* and reaches *directory*.

    Returns
    -------
    bool
        Whether the entry's ecosystem and directory globs match, ignoring its
        target branch.
    """
    return table.get("package-ecosystem") == ecosystem and any(
        directory_matches(pattern, directory) for pattern in entry_directories(table)
    )


def entry_covers(
    entry: object, ecosystem: str, directory: str, branch: str | None = None
) -> bool:
    """Return whether an `updates` entry updates *ecosystem* in *directory*.

    An entry with a `target-branch` updates the manifests on that branch, not
    the default branch's. The audit reads the checked-out branch, so an entry
    targeting another branch neither covers the manifest nor protects it with
    an ignore rule: a release-branch job that ignores a member says nothing
    about the job that can still update it on the audited branch. An entry
    whose configured branch cannot be compared with an unknown audited branch
    does not count as covering either.

    Returns
    -------
    bool
        Whether the entry's job applies to this checkout's manifests.
    """
    table = mapping(entry)
    return (
        table is not None
        and entry_targets_audited_branch(table, branch)
        and entry_scope_matches(table, ecosystem, directory)
    )


def has_unknown_branch_entry(
    updates: list[object],
    ecosystem: str,
    directories: cabc.Sequence[str],
    branch: str | None,
) -> bool:
    """Return whether a target-branch entry could cover but cannot be compared.

    Returns
    -------
    bool
        Whether any ecosystem-matching entry names a target branch while the
        audited branch is unknown.
    """
    if branch is not None:
        return False
    return any(
        (table := mapping(entry)) is not None
        and entry_branch_unknown(table, branch)
        and any(
            entry_scope_matches(table, ecosystem, directory)
            for directory in directories
        )
        for entry in updates
    )
