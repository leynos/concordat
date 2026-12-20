"""Specify how uv lock-edge markers select a declaration's locked identity.

uv writes an edge marker simplified against the lock's `requires-python` and
rewrites `python_version` tests over `python_full_version`, so the collector
matches a declaration's marker by meaning within the target package's own
edges and keeps a declaration that spans several forks indeterminate.
"""

from __future__ import annotations

import typing as typ

from concordat.rules.dependency_family_envelope import (
    build_dependency_family_envelope,
)
from tests.unit.test_dependency_family_envelope import _write

if typ.TYPE_CHECKING:
    import pathlib

_DEMO_PROJECT = '[project]\nname = "demo"\nversion = "0.1.0"\n'
_DEP_PACKAGES = (
    '[[package]]\nname = "dep"\nversion = "1.2.0"\n\n'
    '[[package]]\nname = "dep"\nversion = "1.4.0"\n'
)


class _UvLock(typ.NamedTuple):
    """The virtual root lock details for one test project."""

    owner: str
    packages: str = _DEP_PACKAGES
    requires_python: str | None = None


def _write_uv_project(tmp_path: pathlib.Path, pyproject: str, lock: _UvLock) -> None:
    """Write a uv project whose virtual root has *lock*'s owner tables."""
    _write(tmp_path, "pyproject.toml", pyproject)
    header = "version = 1\n"
    if lock.requires_python is not None:
        header += f'requires-python = "{lock.requires_python}"\n'
    _write(
        tmp_path,
        "uv.lock",
        header + '\n[[package]]\nname = "demo"\nversion = "0.1.0"\n'
        'source = { virtual = "." }\n' + lock.owner + "\n" + lock.packages,
    )


def _dep_resolved(tmp_path: pathlib.Path) -> dict[str, object]:
    """Return the single dep declaration's resolved fact."""
    declared = [
        item
        for item in build_dependency_family_envelope(tmp_path)["declarations"]
        if item["package"] == "dep"
    ]
    assert len(declared) == 1
    return typ.cast("dict[str, object]", declared[0]["resolved"])


def test_equivalent_markers_with_different_text_select_their_edge(
    tmp_path: pathlib.Path,
) -> None:
    """A uv lock edge spells the declaration's marker differently."""
    _write_uv_project(
        tmp_path,
        _DEMO_PROJECT + "dependencies = [\n"
        "  \"dep>=1,<2; python_version >= '3.10' and python_version<'3.13'\",\n"
        "  \"dep>=1,<2; python_version >= '3.13'\",\n"
        "]\n",
        _UvLock(
            "dependencies = [\n"
            '  { name = "dep", version = "1.2.0", '
            "marker = \"python_full_version < '3.13'\" },\n"
            '  { name = "dep", version = "1.4.0", '
            "marker = \"python_full_version >= '3.13'\" },\n"
            "]\n",
            requires_python=">=3.10",
        ),
    )

    declared = [
        item
        for item in build_dependency_family_envelope(tmp_path)["declarations"]
        if item["package"] == "dep"
    ]
    by_marker = {item["markers"]: item for item in declared}

    assert (
        by_marker["python_version >= '3.10' and python_version<'3.13'"]["resolved"][
            "package_id"
        ]
        == "dep 1.2.0"
    )
    assert by_marker["python_version >= '3.13'"]["resolved"]["package_id"] == (
        "dep 1.4.0"
    )


def test_an_unrelated_packages_marker_does_not_steer_selection(
    tmp_path: pathlib.Path,
) -> None:
    """Another package's edge with the same marker text is not consulted."""
    _write_uv_project(
        tmp_path,
        _DEMO_PROJECT + "dependencies = [\n"
        "  \"dep>=1,<2; python_version < '3.13'\",\n"
        "]\n",
        _UvLock(
            "dependencies = [\n"
            '  { name = "dep", version = "1.2.0", '
            "marker = \"python_full_version < '3.13'\" },\n"
            '  { name = "dep", version = "1.4.0", '
            "marker = \"python_full_version >= '3.13'\" },\n"
            '  { name = "other", version = "9.0.0", '
            "marker = \"python_version < '3.13'\" },\n"
            "]\n",
            packages=(
                '[[package]]\nname = "dep"\nversion = "1.2.0"\n\n'
                '[[package]]\nname = "dep"\nversion = "1.4.0"\n\n'
                '[[package]]\nname = "other"\nversion = "9.0.0"\n'
            ),
        ),
    )

    resolved = _dep_resolved(tmp_path)

    assert resolved["package_id"] == "dep 1.2.0"
    assert resolved["reason"] is None


def test_a_marker_declaration_spanning_forks_stays_indeterminate(
    tmp_path: pathlib.Path,
) -> None:
    """A declaration split across two lock forks cannot pick one identity."""
    _write_uv_project(
        tmp_path,
        _DEMO_PROJECT + "dependencies = [\n"
        "  \"dep>=1,<2; python_version < '3.13'\",\n"
        "]\n",
        _UvLock(
            "dependencies = [\n"
            '  { name = "dep", version = "1.2.0", '
            "marker = \"python_full_version < '3.12'\" },\n"
            '  { name = "dep", version = "1.4.0", '
            "marker = \"python_full_version == '3.12.*'\" },\n"
            "]\n",
            requires_python=">=3.10",
        ),
    )

    resolved = _dep_resolved(tmp_path)

    assert resolved["package_id"] is None
    assert resolved["reason"] is not None
