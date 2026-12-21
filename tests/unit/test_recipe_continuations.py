"""Exercise recipe and variable continuations through the pinned Make parser."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules import runner

if typ.TYPE_CHECKING:
    import pathlib


@pytest.mark.parametrize(("digit", "passes"), [("4", True), ("3", False)])
def test_python_request_split_in_a_recipe(
    tmp_path: pathlib.Path, digit: str, *, passes: bool
) -> None:
    """A shell continuation inside the version does not add a space."""
    (tmp_path / "Makefile").write_text(
        f"spelling:\n\tuvx --python=3.1\\\n\t{digit} --from "
        "'git+https://github.com/leynos/typos-config-builder.git@v0.1.3' "
        "typos-config-builder gate --repository .\n",
        encoding="utf-8",
    )
    result = runner.run_rule("spelling-config-baseline", tmp_path)
    assert all(f.rule_id != "PD-014" for f in result.findings) is passes


@pytest.mark.parametrize(("revision", "pinned"), [("a" * 40, True), ("main", False)])
def test_continued_from_spec(
    tmp_path: pathlib.Path, revision: str, *, pinned: bool
) -> None:
    """Make folds a variable continuation and its indentation into a space."""
    (tmp_path / "uv.lock").touch()
    (tmp_path / "Makefile").write_text(
        "UV_GATE = python3 scripts/uv_gate.py\n"
        "SKYLOS = $(UV_GATE) tool --python 3.14 --from \\\n"
        f"  'df12-python-lints[skylos] @ git+https://example.org/lints@{revision}' \\\n"
        "  -- df12-skylos\nlint:\n\t$(SKYLOS)\n",
        encoding="utf-8",
    )
    result = runner.run_rule("uv-gate-baseline", tmp_path)
    assert all(f.rule_id != "UV-006" for f in result.findings) is pinned
