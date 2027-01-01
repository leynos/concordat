"""Set aside gate commands that run against a crate outside the root workspace.

`cargo test --manifest-path channels-src/telegram/Cargo.toml`, where
`workspace.exclude` lists that crate, builds a different project: it selects no
member of the root workspace, so it neither covers one nor narrows a gate. The
reader records the directory such a command runs in when a literal `cd` or
`--manifest-path` names it; this module decides, from the root workspace's
member set, which of them are foreign. A command in a member, in a directory
the reader cannot place, or in one with no manifest of its own stays, still
unplaced.
"""

from __future__ import annotations

import posixpath
import typing as typ

from .test_environment_members import member_directories
from .test_environment_types import CARGO_MANIFEST

if typ.TYPE_CHECKING:
    import pathlib

    from .gate_scope_commands import Invocation
    from .test_environment_types import Reader

__all__ = ["without_foreign_crates"]


def _owning_crate(checkout: pathlib.Path, directory: str) -> str | None:
    """Return the nearest directory, at or above *directory*, holding a manifest.

    Returns
    -------
    str | None
        The checkout-relative directory, or ``None`` when no manifest is found
        below the root.
    """
    current = directory
    while current not in {"", "."}:
        if (checkout / current / CARGO_MANIFEST).is_file():
            return current
        current = posixpath.dirname(current) or "."
    return None


def _crate_of(checkout: pathlib.Path, place: str) -> str | None:
    """Return the crate a command's directory or named manifest belongs to.

    Returns
    -------
    str | None
        The checkout-relative directory, or ``None`` when there is none, as for
        a named manifest that does not exist.
    """
    if posixpath.basename(place) != CARGO_MANIFEST:
        return _owning_crate(checkout, place)
    if not (checkout / place).is_file():
        return None
    return posixpath.dirname(place) or "."


def without_foreign_crates(
    invocations: list[Invocation], reader: Reader, root_manifest: dict[str, object]
) -> list[Invocation]:
    """Return *invocations* without those that run in a crate the workspace lacks.

    The `directory` key is a working fact of the reader and is dropped from
    what remains, so the policy input keeps its shape.

    Returns
    -------
    list[Invocation]
        The invocations that may select a member of the root workspace.
    """
    members = {
        path.relative_to(reader.checkout).as_posix()
        for path in member_directories(reader, root_manifest)
    }
    kept: list[Invocation] = []
    for invocation in invocations:
        directory = invocation.get("directory")
        crate = (
            _crate_of(reader.checkout, directory)
            if invocation["changes_directory"] and directory
            else None
        )
        # The root manifest is the workspace itself, even with no root package.
        if crate not in {None, "."} and crate not in members:
            continue
        plain = {k: v for k, v in invocation.items() if k != "directory"}
        kept.append(typ.cast("Invocation", plain))
    return kept
