"""Propose a language declaration from the files a repository tracks.

Only enrolment uses this: it writes the proposal into `.concordat`, shows it,
and from then on the committed file is the declaration.
"""

from __future__ import annotations

import collections
import pathlib
import typing as typ

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_SOURCE_SUFFIXES: typ.Final = {
    ".rs": "rust",
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".sh": "shell",
    ".rego": "rego",
    ".res": "rescript",
    ".resi": "rescript",
    ".tf": "hcl",
    ".tofu": "hcl",
    ".lean": "lean",
}
_MANIFESTS: typ.Final = {
    "Cargo.toml": ("rust",),
    "pyproject.toml": ("python",),
    "setup.py": ("python",),
    "package.json": ("typescript", "javascript"),
    "go.mod": ("go",),
    "rescript.json": ("rescript",),
}
# Compiler output committed beside its source says nothing about authorship.
_COMPILED_SUFFIXES: typ.Final = (".res.js", ".res.mjs", ".res.cjs", ".bs.js")
# Directories whose contents are inputs to the project rather than part of it.
_PAYLOAD_DIRECTORIES: typ.Final = frozenset({
    "__fixtures__",
    "_templates",
    "fixture",
    "fixtures",
    "node_modules",
    "target",
    "template",
    "templates",
    "test-data",
    "test-fixtures",
    "test_data",
    "test_fixtures",
    "testdata",
    "third_party",
    "vendor",
})
# A manifest below one of these drives a test harness, not the project.
_TEST_DIRECTORIES: typ.Final = frozenset({"test", "tests"})
# A language without its own manifest is significant at this share of sources.
_SIGNIFICANT_SHARE: typ.Final = 0.1


def _is_payload(path: pathlib.PurePosixPath) -> bool:
    """Return whether *path* is a test fixture, vendored or a template payload."""
    if any("{{" in part or "{%" in part for part in path.parts):
        return True
    return not _PAYLOAD_DIRECTORIES.isdisjoint(path.parts[:-1])


def _survey(
    paths: cabc.Iterable[str],
) -> tuple[collections.Counter[str], set[str]]:
    """Count the source files by language and collect the manifested ones."""
    sources: collections.Counter[str] = collections.Counter()
    manifested: set[str] = set()
    for path in map(pathlib.PurePosixPath, paths):
        if _is_payload(path) or path.name.endswith(_COMPILED_SUFFIXES):
            continue
        if _TEST_DIRECTORIES.isdisjoint(path.parts[:-1]):
            manifested.update(_MANIFESTS.get(path.name, ()))
        if language := _SOURCE_SUFFIXES.get(path.suffix):
            sources[language] += 1
    # A ReScript project's `package.json` installs its compiler and libraries.
    if "rescript" in manifested:
        manifested -= {"javascript", "typescript"}
    return sources, manifested


def propose_languages(paths: cabc.Iterable[str]) -> tuple[str, ...]:
    """Return the languages the tracked *paths* suggest, the primary one first.

    A language with a manifest ranks above one without; then more source files
    rank higher. A language without a manifest is listed only when it holds at
    least a tenth of the source files.

    Returns
    -------
    tuple[str, ...]
        The proposed languages, or empty when there are no source files.
    """
    sources, manifested = _survey(paths)
    threshold = sources.total() * _SIGNIFICANT_SHARE
    significant = [
        name
        for name, count in sources.items()
        if name in manifested or count >= threshold
    ]
    return tuple(
        sorted(
            significant,
            key=lambda name: (name not in manifested, -sources[name], name),
        )
    )
