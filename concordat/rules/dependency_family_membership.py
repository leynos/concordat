"""Resolve which Cargo workspace owns a manifest, and where it is updated.

Cargo does not only use `members` globs: an in-tree path dependency of a
member becomes a member itself, transitively, unless an `exclude` removes it.
Dependabot updates a member through its workspace root, so both the lock a
manifest resolves against and the entry that covers it follow this one
ownership answer. Reading it through Cargo's own rules avoids the two
disagreeing about what a workspace contains.
"""

from __future__ import annotations

import pathlib
import typing as typ

from .dependency_family_coverage import directories_of, mapping
from .dependency_family_discovery import (
    passes_through_link,
    workspace_info,
    workspace_member_manifests,
)
from .nested_cargo import rooted_member_directories

if typ.TYPE_CHECKING:
    import collections.abc as cabc


def membership_by_root(
    checkout: pathlib.Path,
    documents: dict[pathlib.PurePosixPath, dict[str, object]],
) -> dict[pathlib.PurePosixPath, set[pathlib.Path]]:
    """Return each workspace root's member directories, resolved.

    Each root is resolved once so a declaration does not repeat the
    estate-wide walk.

    Returns
    -------
    dict[pathlib.PurePosixPath, set[pathlib.Path]]
        Each root manifest's directory, keyed by the root's relative
        directory, mapped to the directories it owns.
    """
    manifests = {checkout / path: document for path, document in documents.items()}
    found: dict[pathlib.PurePosixPath, set[pathlib.Path]] = {}
    for path, document in documents.items():
        if workspace_info(document) is None:
            continue
        root = checkout / path.parent
        found[path.parent] = rooted_member_directories(checkout, root, manifests)
    return found


def cargo_directories(
    checkout: pathlib.Path,
    manifest: str,
    membership: dict[pathlib.PurePosixPath, set[pathlib.Path]],
) -> list[str]:
    """Return the directories Dependabot may update a Cargo manifest through.

    The manifest's own directory always covers it. An ancestor covers it only
    when that ancestor defines a workspace that owns the manifest as a member,
    explicitly or implicitly, and does not exclude it.

    Returns
    -------
    list[str]
        The covering directories, nearest first, without duplicates.
    """
    path = pathlib.PurePosixPath(manifest)
    directory = (checkout / path).parent.resolve()
    owners = {root for root, owned in membership.items() if directory in owned}
    # Cargo lets a workspace list a member outside its own tree, such as
    # `../tools`; that owner is not an ancestor, so the ordering below is by
    # proximity rather than by `path.parents` alone.
    ordered = [root for root in path.parents if root in owners]
    ordered.extend(sorted(owners.difference(ordered)))
    covered = [_rooted(root) for root in ordered]
    return list(dict.fromkeys([directories_of(manifest)[0], *covered]))


def _rooted(root: pathlib.PurePosixPath) -> str:
    """Return a workspace root as the `/`-rooted directory Dependabot matches.

    Only a leading `./` is removed. Stripping the characters `.` and `/` would
    turn a directory such as `.workspace` into `/workspace`, which names a
    different directory and would select the wrong lock and coverage entry.

    Returns
    -------
    str
        The rooted directory, `/` for the checkout root.
    """
    text = root.as_posix()
    return "/" if text == "." else "/" + text.removeprefix("./")


def all_member_manifests(
    checkout: pathlib.Path,
    surfaces: cabc.Sequence[dict[str, object]],
    documents: dict[pathlib.PurePosixPath, dict[str, object]],
) -> list[pathlib.Path]:
    """Return the listed and implicit member manifests of governed workspaces.

    Cargo makes an in-tree path dependency of a member a member even when no
    `members` glob names it, so the same membership the lock and coverage use
    also decides which members are read. A member outside the checkout, one
    reached through a symbolic link, and one an `exclude` removes stay out.

    Returns
    -------
    list[pathlib.Path]
        The member manifests, sorted, that are not themselves governed.
    """
    listed = workspace_member_manifests(checkout, list(surfaces))
    manifests = {checkout / path: document for path, document in documents.items()}
    implicit = {
        directory / "Cargo.toml"
        for root in _workspace_roots(checkout, surfaces, manifests)
        for directory in rooted_member_directories(checkout, root, manifests)
        if (directory / "Cargo.toml").is_file()
    }
    governed = {str(surface["path"]) for surface in surfaces}
    extra = [
        manifest
        for manifest in sorted(implicit)
        if manifest not in listed
        and manifest.relative_to(checkout).as_posix() not in governed
        and not _linked(checkout, manifest)
    ]
    return sorted({*listed, *extra})


def _workspace_roots(
    checkout: pathlib.Path,
    surfaces: cabc.Sequence[dict[str, object]],
    manifests: dict[pathlib.Path, dict[str, object]],
) -> list[pathlib.Path]:
    """Return the directories of governed surfaces that define a workspace."""
    roots: list[pathlib.Path] = []
    for surface in surfaces:
        root = checkout / pathlib.PurePosixPath(str(surface["path"])).parent
        if mapping(manifests.get(root / "Cargo.toml")) is not None:
            roots.append(root)
    return roots


def _linked(checkout: pathlib.Path, manifest: pathlib.Path) -> bool:
    """Return whether a manifest is reached through a symbolic link."""
    directory = manifest.parent.relative_to(checkout).as_posix()
    return passes_through_link(checkout, pathlib.PurePosixPath(directory))
