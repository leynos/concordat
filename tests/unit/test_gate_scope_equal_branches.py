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
    assert all(placed is is_placed for placed in _placed(tests)), (
        f"{then!r} against {otherwise!r}"
    )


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
        pytest.param("tools/probe/missing", True, id="a-manifest-that-does-not-exist"),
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


@pytest.mark.parametrize(
    ("command", "moved"),
    [
        pytest.param(
            "\tcargo test --workspace\n\tcd tools/probe && cargo test\n",
            [False],
            id="set-aside",
        ),
        pytest.param(
            "\tif [ -f flag ]; then cd tools/probe; fi; \\\n\tcargo test --workspace\n",
            [True],
            id="a-cd-that-may-not-run",
        ),
    ],
)
def test_a_cd_into_an_excluded_crate(
    tmp_path: pathlib.Path, command: str, moved: list[bool]
) -> None:
    """Only a `cd` certain to run sets the probe crate's command aside."""
    files = workspace_files(
        makefile=f"test:\n{command}",
        extra={
            "Cargo.toml": (
                '[package]\nname = "app"\nversion = "0.1.0"\n\n'
                '[workspace]\nmembers = ["crates/*"]\nexclude = ["tools"]\n'
            ),
            "tools/probe/Cargo.toml": '[package]\nname = "probe"\nversion = "0.1.0"\n',
        },
    )
    invocations = build(tmp_path, files)["invocations"]
    assert [i["changes_directory"] for i in invocations] == moved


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
    assert all(value is placed for value in _placed(found))


@pytest.mark.parametrize(
    ("tail", "placed"),
    [("", False), ("\telse \\\n\t  cargo test --workspace; \\\n", True)],
)
def test_an_elif_chain_may_run_no_branch(
    tmp_path: pathlib.Path, tail: str, *, placed: bool
) -> None:
    """Without an `else`, every condition can fail and no test runs."""
    makefile = (
        'test:\n\tif [ -n "$A" ]; then \\\n\t  cargo test --workspace; \\\n'
        '\telif [ -n "$B" ]; then \\\n\t  cargo test --workspace; \\\n'
        f"{tail}\tfi\n"
    )
    tests = makefile_invocations(tmp_path, makefile)
    assert tests
    assert all(value is placed for value in _placed(tests))


def test_the_root_manifest_of_a_virtual_workspace_is_kept(
    tmp_path: pathlib.Path,
) -> None:
    """A spelled-out path to the root manifest is not a foreign crate."""
    files = workspace_files(
        makefile=(
            "test:\n\tcargo test --workspace --manifest-path crates/../Cargo.toml\n"
        ),
        extra={"Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n'},
    )
    assert build(tmp_path, files)["invocations"]


def test_a_branch_in_an_excluded_crate_unplaces_the_other(
    tmp_path: pathlib.Path,
) -> None:
    """The set-aside arm selects no member, so the other arm may not run."""
    files = workspace_files(
        makefile=(
            "test:\n\tif [ -f flag ]; then \\\n"
            "\t  cargo test --manifest-path tools/probe/Cargo.toml; \\\n"
            "\telse \\\n\t  cargo test --workspace; \\\n\tfi\n"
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
    assert [i["resolved"] for i in invocations] == [False]
