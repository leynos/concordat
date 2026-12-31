"""Branches that select the same packages cover them whichever one runs.

`if command -v cargo-nextest; then cargo nextest run --workspace; else cargo
test --workspace; fi` is the estate's usual test target. One run takes one
branch, but both select the whole workspace, so the gate covers it. A command
run against a crate outside the root workspace selects no member at all.
"""

from __future__ import annotations

import typing as typ

import pytest

from tests.unit.gate_scope_support import build, makefile_invocations, workspace_files

if typ.TYPE_CHECKING:
    import pathlib


def _placed(invocations: list[typ.Any]) -> list[bool]:
    """Return, per invocation, whether the policy can place it."""
    return [i["resolved"] and not i["changes_directory"] for i in invocations]


@pytest.mark.parametrize(
    ("then", "otherwise", "is_placed"),
    [
        pytest.param(
            "cargo nextest run --workspace",
            "cargo test --workspace",
            True,
            id="two-runners-the-whole-workspace",
        ),
        pytest.param(
            "cargo nextest run -p app -p b",
            "cargo test -p b -p app",
            True,
            id="the-same-packages-in-another-order",
        ),
        pytest.param(
            "cargo test --workspace",
            "cargo test -p app",
            False,
            id="a-narrower-else",
        ),
        pytest.param(
            "cargo test --workspace",
            "echo skipped",
            False,
            id="an-else-that-runs-no-tests",
        ),
        pytest.param(
            "cargo test --workspace",
            "cargo clippy --workspace",
            False,
            id="an-else-that-runs-another-tool",
        ),
    ],
)
def test_branches_are_placed_only_when_each_selects_the_same(
    tmp_path: pathlib.Path, then: str, otherwise: str, *, is_placed: bool
) -> None:
    """Every branch must run an equivalent command for the others to count."""
    makefile = (
        f"test:\n\tif command -v cargo-nextest >/dev/null; then \\\n\t  {then}; \\\n"
        f"\telse \\\n\t  {otherwise}; \\\n\tfi\n"
    )
    invocations = makefile_invocations(tmp_path, makefile)
    tests = [i for i in invocations if i["tool"] in {"nextest", "test"}]
    assert tests, "the reader must see the test commands"
    assert all(_placed(tests)) is is_placed, f"{then!r} against {otherwise!r}"


def test_an_elif_chain_needs_every_arm_to_agree(tmp_path: pathlib.Path) -> None:
    """A third arm that selects less unplaces the others."""
    makefile = (
        'test:\n\tif [ -n "$A" ]; then \\\n\t  cargo test --workspace; \\\n'
        '\telif [ -n "$B" ]; then \\\n\t  cargo nextest run --workspace; \\\n'
        "\telse \\\n\t  cargo test -p app; \\\n\tfi\n"
    )
    tests = makefile_invocations(tmp_path, makefile)
    assert len(tests) == 3, "the reader must see every arm"
    assert not any(_placed(tests)), "the narrow arm makes every arm unplaced"


FOREIGN_MANIFEST = (
    "test:\n\tcargo test --workspace\n\tcargo test --manifest-path {path}/Cargo.toml\n"
)


@pytest.mark.parametrize(
    ("manifest_path", "is_kept"),
    [
        pytest.param("tools/probe", False, id="an-excluded-crate"),
        pytest.param("crates/b", True, id="a-member"),
        pytest.param("missing/crate", True, id="a-directory-with-no-manifest"),
    ],
)
def test_a_command_in_a_crate_outside_the_workspace_is_set_aside(
    tmp_path: pathlib.Path, manifest_path: str, *, is_kept: bool
) -> None:
    """A foreign crate selects no member; a member or unknown place stays."""
    files = workspace_files(
        makefile=FOREIGN_MANIFEST.format(path=manifest_path),
        extra={
            "Cargo.toml": (
                '[package]\nname = "app"\nversion = "0.1.0"\n\n'
                '[workspace]\nmembers = ["crates/*"]\nexclude = ["tools"]\n'
            ),
            "tools/probe/Cargo.toml": '[package]\nname = "probe"\nversion = "0.1.0"\n',
        },
    )
    invocations = build(tmp_path, files)["invocations"]
    moved = [i for i in invocations if i["changes_directory"]]
    assert bool(moved) is is_kept, f"{manifest_path}: {moved!r}"
    assert all("directory" not in i for i in invocations), (
        "the policy input is unchanged"
    )


def test_a_cd_into_an_excluded_crate_is_set_aside(tmp_path: pathlib.Path) -> None:
    """`cd tools/probe && cargo test` runs the probe crate, not a member."""
    files = workspace_files(
        makefile="test:\n\tcargo test --workspace\n\tcd tools/probe && cargo test\n",
        extra={
            "Cargo.toml": (
                '[package]\nname = "app"\nversion = "0.1.0"\n\n'
                '[workspace]\nmembers = ["crates/*"]\nexclude = ["tools"]\n'
            ),
            "tools/probe/Cargo.toml": '[package]\nname = "probe"\nversion = "0.1.0"\n',
        },
    )
    invocations = build(tmp_path, files)["invocations"]
    assert [i["changes_directory"] for i in invocations] == [False], "only the root run"


@pytest.mark.parametrize(
    ("fallback", "placed"),
    [
        ("test -p b -p app", True),
        ("test -p b", False),
        ("test --doc -p app -p b", False),
    ],
)
def test_runner_probe_selection(
    tmp_path: pathlib.Path, fallback: str, *, placed: bool
) -> None:
    """Probe alternatives must select the same members and gate group."""
    makefile = (
        "TEST_CMD := $(if $(shell cargo nextest --version),"
        f"nextest run -p app -p b,{fallback})\n"
        "test:\n\tcargo $(TEST_CMD)\n"
    )
    found = makefile_invocations(tmp_path, makefile)
    assert found
    assert all(_placed(found)) is placed


def test_a_cd_that_may_not_run_does_not_set_a_command_aside(
    tmp_path: pathlib.Path,
) -> None:
    """A `cd` inside an `if` leaves the later command's directory unknown."""
    files = workspace_files(
        makefile=(
            "test:\n\tif [ -f flag ]; then cd tools/probe; fi; \\\n"
            "\tcargo test --workspace\n"
        ),
        extra={
            "Cargo.toml": (
                '[package]\nname = "app"\nversion = "0.1.0"\n\n'
                '[workspace]\nmembers = ["crates/*"]\nexclude = ["tools"]\n'
            ),
            "tools/probe/Cargo.toml": '[package]\nname = "probe"\nversion = "0.1.0"\n',
        },
    )
    invocations = build(tmp_path, files)["invocations"]
    assert [i["changes_directory"] for i in invocations] == [True], "kept, unplaced"
