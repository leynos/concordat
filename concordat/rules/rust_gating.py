"""Decide whether a Make or CI gate builds a Cargo manifest below the root.

A repository with no declared Rust surface and no root `Cargo.toml` has no
governed Rust build, unless something builds a manifest further down. Stray
`.rs` files in fixtures or test data do not make a repository Rust; a gated
`rust_extension/Cargo.toml` does, so the onboarding finding stays for that one.
"""

from __future__ import annotations

import pathlib
import re
import typing as typ

if typ.TYPE_CHECKING:
    import collections.abc as cabc

from .dependency_family_discovery import walk_files

MANIFEST_NAME = "Cargo.toml"
# Trees that hold samples of a build, not the build. A manifest below one of
# these is a fixture whatever the gates say.
SAMPLE_DIRECTORIES = frozenset({
    "fixtures",
    "fixture",
    "templates",
    "template",
    "evidence",
    "samples",
    "sample",
    "testdata",
    "test-data",
    "test_data",
})
GATE_NAMES = frozenset({"Makefile", "GNUmakefile", "makefile"})
WORKFLOW_GLOBS = (".github/workflows/*.yml", ".github/workflows/*.yaml")
BUILD_TOOL = re.compile(r"\b(?:cargo|maturin|rustc)\b")
# `./native` names the directory `native`; the prefix is dropped before matching.
DOT_PREFIX = re.compile(r"(?<![\w.-])\./")


def _sample_free_manifests(checkout: pathlib.Path) -> list[pathlib.PurePosixPath]:
    """List non-root manifests outside sample trees, relative to *checkout*.

    Returns
    -------
    list[pathlib.PurePosixPath]
        The directories that hold a candidate `Cargo.toml`.
    """
    problems: list[str] = []
    found: list[pathlib.PurePosixPath] = []
    for path in walk_files(checkout, problems):
        relative = path.relative_to(checkout)
        if path.name != MANIFEST_NAME or len(relative.parts) == 1:
            continue
        if SAMPLE_DIRECTORIES.intersection(relative.parts[:-1]):
            continue
        found.append(pathlib.PurePosixPath(*relative.parts[:-1]))
    return found


def _gate_files(checkout: pathlib.Path) -> list[pathlib.Path]:
    """List the Make files and workflows that could build a manifest.

    Make fragments an included Makefile pulls in live anywhere, so every
    `Makefile` and `*.mk` below the root counts, not only the root one.

    Returns
    -------
    list[pathlib.Path]
        The Make files, then the workflows.
    """
    problems: list[str] = []
    make_files = [
        path
        for path in walk_files(checkout, problems)
        if path.name in GATE_NAMES or path.suffix == ".mk"
    ]
    workflows = [
        p for pattern in WORKFLOW_GLOBS for p in sorted(checkout.glob(pattern))
    ]
    return [*make_files, *workflows]


def _gate_texts(checkout: pathlib.Path) -> list[str]:
    """Read the gate files that mention a Rust build tool.

    An unreadable file is skipped: the caller treats absence of proof as
    "not gated", and the rules that read the same files report the problem.

    Returns
    -------
    list[str]
        The text of each gate file that mentions a Rust build tool, with
        `./` prefixes dropped.
    """
    texts: list[str] = []
    for path in _gate_files(checkout):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if BUILD_TOOL.search(text):
            texts.append(DOT_PREFIX.sub("", text))
    return texts


def _is_named_in(directory: pathlib.PurePosixPath, text: str) -> bool:
    """Return whether *text* names *directory* as a path of its own."""
    pattern = rf"(?<![\w./-]){re.escape(directory.as_posix())}(?![\w-])"
    return re.search(pattern, text) is not None


def has_gated_cargo_manifest(checkout: pathlib.Path) -> bool:
    """Return whether a gate builds a `Cargo.toml` below the root.

    A manifest counts when a Makefile or workflow that runs `cargo`, `maturin`
    or `rustc` names its directory (`--manifest-path dir/Cargo.toml`, `cd dir`,
    `working-directory: dir`). Manifests under fixture, template, evidence and
    sample trees never count. The match is deliberately generous: reading a
    repository as Rust when it may not be only keeps an indeterminate cell,
    never hides a finding.

    Returns
    -------
    bool
        True when some gate file names the directory of a candidate manifest.
    """
    candidates = _sample_free_manifests(checkout)
    if not candidates:
        return False
    texts = _gate_texts(checkout)
    return any(_is_named_in(d, text) for d in candidates for text in texts)


def has_governed_surface(
    checkout: pathlib.Path, envelope: cabc.Mapping[str, typ.Any]
) -> bool:
    """Say whether *checkout* has a Rust build the Rust build rules can judge.

    Rust sources are necessary but not enough: with no declared surface and no
    root `Cargo.toml`, stray `.rs` fixtures do not make a repository Rust. Only
    a manifest that a Make or CI gate builds keeps it in scope.

    Returns
    -------
    bool
        False when the repository reads as not applicable.
    """
    if (
        envelope["cargo"]["surfaces"]
        or envelope["applicability"]["rust_surfaces_declared"]
    ):
        return True
    return has_gated_cargo_manifest(checkout)
