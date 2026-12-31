"""Discover shell files for the transient scope survey without following links."""

from __future__ import annotations

import typing as typ
from pathlib import Path

from .nested_cargo_spawn import MAX_BYTES, SKIPPED_DIRECTORIES
from .scope_commands import Scope, shell_scopes

if typ.TYPE_CHECKING:
    import collections.abc as cabc


def _scripts(checkout: Path, unreadable: list[str]) -> cabc.Iterator[Path]:
    """Skip build outputs, hidden caches and symlinks during script discovery."""

    def record(error: OSError) -> None:
        """Keep a subtree that cannot be listed visible to policy."""
        unreadable.append(Path(error.filename).relative_to(checkout).as_posix())

    for directory, children, files in checkout.walk(on_error=record):
        children[:] = [name for name in children if _visit_directory(name)]
        for name in files:
            path = directory / name
            if _is_script(path):
                yield path


def _visit_directory(name: str) -> bool:
    """Allow repository tooling under .github while skipping hidden caches."""
    if name in SKIPPED_DIRECTORIES:
        return False
    return name == ".github" or not name.startswith(".")


def _is_script(path: Path) -> bool:
    """Reject links before inspecting a possible shell file."""
    if path.suffix not in {".bash", ".sh"}:
        return False
    return not path.is_symlink() and path.is_file()


def script_scopes(checkout: Path, unreadable: list[str]) -> cabc.Iterator[Scope]:
    """Keep unreadable and oversized shell files visible to policy."""
    for path in _scripts(checkout, unreadable):
        relative = path.relative_to(checkout).as_posix()
        try:
            if path.stat().st_size > MAX_BYTES:
                unreadable.append(relative)
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            unreadable.append(relative)
            continue
        if "systemd-run" in text:
            yield from shell_scopes(text, relative, 1, script=True)
