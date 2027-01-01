"""Find the library crates of a checkout that hold compiled doctests.

Only `///` and `//!` line comments are read, not block comments.
"""

from __future__ import annotations

import os
import pathlib
import re
import tomllib
import typing as typ

from .documentation_rust import RUST_SOURCE_PRUNED_DIRECTORIES

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_FENCE: typ.Final = re.compile(r"^\s*(?://[/!])\s?(`{3,}|~{3,})\s*([^`\s]*)")
_DOC_COMMENT: typ.Final = ("///", "//!")
_COMPILED: typ.Final = re.compile(
    r"^(?:|rust|should_panic|no_run|compile_fail|test_harness|edition\d{4}|E\d{4})$"
)


class Doctests(typ.TypedDict):
    """The first doctest of a library whose doctests nothing runs."""

    manifest: str
    path: str
    line: int


def _compiled_fence(language: str) -> bool:
    """Return whether rustdoc compiles a fence with this info string."""
    return all(_COMPILED.match(part) for part in language.split(","))


def _opening_fences(text: str) -> cabc.Iterator[tuple[int, str]]:
    """Yield the line and info string of each fence a doc comment opens."""
    open_fence = ""
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.lstrip().startswith(_DOC_COMMENT):
            open_fence = ""
        elif match := _FENCE.match(line):
            marker, language = match.groups()
            if not open_fence:
                open_fence = marker
                yield number, language
            elif _closes(open_fence, marker, language):
                open_fence = ""


def _closes(open_fence: str, marker: str, language: str) -> bool:
    """Return whether a fence line ends the open fence."""
    return marker.startswith(open_fence) and not language


def first_doctest(text: str) -> int:
    """Return the line of a source file's first compiled doctest, or zero.

    Returns
    -------
    int
        The one-based line of the opening fence.
    """
    return next(
        (
            number
            for number, language in _opening_fences(text)
            if _compiled_fence(language)
        ),
        0,
    )


def _raise(error: OSError) -> None:
    """Refuse a directory that cannot be listed rather than skip it."""
    raise error


def _is_owned(name: str) -> bool:
    """Return whether a directory of this name belongs to the checkout."""
    return name not in RUST_SOURCE_PRUNED_DIRECTORIES and not name.startswith(".")


def _owned_files(top: pathlib.Path) -> cabc.Iterator[pathlib.Path]:
    """Yield the files the repository owns, without following links.

    Hidden, vendored and build trees are not entered, so a nested worktree under
    `.claude/` is not read as part of the checkout.

    Yields
    ------
    pathlib.Path
        Each file, directory by directory.
    """
    for current, directories, files in os.walk(top, onerror=_raise):
        directories[:] = sorted(filter(_is_owned, directories))
        yield from (pathlib.Path(current) / name for name in sorted(files))


def _library_table(manifest: pathlib.Path) -> dict[str, object] | None:
    """Return a package manifest's `[lib]` table, empty when it has none."""
    try:
        table = tomllib.loads(manifest.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    if "package" not in table:
        return None
    lib = table.get("lib")
    return lib if isinstance(lib, dict) else {}


def _library_source(manifest: pathlib.Path) -> pathlib.Path | None:
    """Return the directory of a manifest's library whose doctests are on."""
    lib = _library_table(manifest)
    if lib is None or lib.get("doctest") is False:
        return None
    declared = lib.get("path")
    relative = declared if isinstance(declared, str) else "src/lib.rs"
    root = manifest.parent / relative
    return root.parent if root.is_file() else None


def _is_library_source(source: pathlib.Path, path: pathlib.Path) -> bool:
    """Return whether a file below a source directory is part of the library."""
    if path.suffix != ".rs" or path.name == "main.rs":
        return False
    return "bin" not in path.relative_to(source).parts and not path.is_symlink()


def _crate_doctest(source: pathlib.Path) -> tuple[pathlib.Path, int] | None:
    """Return the first compiled doctest below a library's source directory."""
    for path in _owned_files(source):
        if not _is_library_source(source, path):
            continue
        if line := first_doctest(path.read_text("utf-8", errors="replace")):
            return path, line
    return None


def _manifest_doctest(
    checkout: pathlib.Path, manifest: pathlib.Path
) -> Doctests | None:
    """Return one manifest's first doctest, or ``None`` if it has none."""
    source = _library_source(manifest)
    doctest = None if source is None else _crate_doctest(source)
    if doctest is None:
        return None
    path, line = doctest
    return Doctests(
        manifest=manifest.relative_to(checkout).as_posix(),
        path=path.relative_to(checkout).as_posix(),
        line=line,
    )


def library_doctests(checkout: pathlib.Path) -> list[Doctests]:
    """Return the first compiled doctest of each library crate that has one.

    Returns
    -------
    list[Doctests]
        One entry per library crate with a doctest, in path order.
    """
    manifests = (p for p in _owned_files(checkout) if p.name == "Cargo.toml")
    found = (_manifest_doctest(checkout, manifest) for manifest in manifests)
    return [doctest for doctest in found if doctest is not None]
