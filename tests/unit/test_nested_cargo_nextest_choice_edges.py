"""Choice-path edge cases for nested options, live decisions and overflow."""

from __future__ import annotations

import typing as typ

from concordat.rules.nested_cargo_path_walk import (
    _OPTIONAL,
    _last_positions,
    _Pick,
    _Unit,
    _walk,
)
from tests.unit.nested_cargo_nextest_support import ids_for

if typ.TYPE_CHECKING:
    import pathlib


NESTED_OPTION_IN_ONE_ARM = (
    "use std::process::Command;\n"
    "fn run(choice: bool, color: bool) {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    if choice {\n"
    '        if color { cmd.arg("--color"); }\n'
    '        cmd.args(["always", "metadata"]);\n'
    "    } else {\n"
    '        cmd.args(["always", "build"]);\n'
    "    }\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_nested_option_is_offered_only_in_its_own_arm(
    tmp_path: pathlib.Path,
) -> None:
    """`--color` in the then-arm cannot consume `always` in the else-arm."""
    assert ids_for(tmp_path, NESTED_OPTION_IN_ONE_ARM) == set()


def test_finishing_a_singleton_unit_keeps_other_live_decisions() -> None:
    """A taken `B` does not split the two words of the still-live unit `A`."""
    first = _Unit(0, (1,))
    middle = _Unit(1, (2,))
    picks = [
        _Pick(_OPTIONAL, first, "--color"),
        _Pick(_OPTIONAL, middle, "-q"),
        _Pick(_OPTIONAL, first, "always"),
    ]
    paths = _walk(picks, _last_positions(picks))
    assert paths is not None
    assert all(("--color" in path) == ("always" in path) for path in paths)


def _nested_option_blocks(level: int, total: int) -> str:
    """Return *total* nested optional blocks with words before and after a child.

    Returns
    -------
    str
        Rust source for the blocks from *level* to *total*.
    """
    if level > total:
        return ""
    inner = _nested_option_blocks(level + 1, total)
    return (
        f"    if b{level} {{\n"
        '        cmd.arg("--color");\n'
        f"{inner}"
        '        cmd.arg("--color");\n'
        "    }\n"
    )


def _overflowing_choice_source() -> str:
    """Return a help-only paired choice wrapped in thirteen nested options.

    Returns
    -------
    str
        Rust source whose path frontier exceeds the walker's bound.
    """
    params = [f"b{index}: bool" for index in range(1, 14)]
    signature = ",\n    ".join(["choice: bool", *params])
    blocks = _nested_option_blocks(1, 13)
    return (
        "use std::process::Command;\n"
        f"fn run(\n    {signature}\n) {{\n"
        '    let mut cmd = Command::new("cargo");\n'
        '    cmd.arg("build");\n'
        "    if choice {\n"
        '        cmd.arg("-h");\n'
        "    } else {\n"
        '        cmd.arg("--help");\n'
        "    }\n"
        f"{blocks}"
        "    cmd.status().unwrap();\n"
        "}\n"
    )


def test_a_frontier_overflow_declines_to_report_compiler_work(
    tmp_path: pathlib.Path,
) -> None:
    """The bound is kept, and overflow does not fall back to the plain build."""
    assert ids_for(tmp_path, _overflowing_choice_source()) == set()


NESTED_CALL_WITH_HELP_AND_VALUE = (
    "use std::process::Command;\n"
    "fn run(outer: bool, inner: bool, choice: bool) {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    if outer {\n"
    "        if inner {\n"
    '            cmd.args(["--help", "--color"]);\n'
    "        }\n"
    "    }\n"
    '    cmd.arg("always");\n'
    "    if choice {\n"
    '        cmd.arg("build");\n'
    "    } else {\n"
    '        cmd.arg("metadata");\n'
    "    }\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_nested_call_keeps_every_word_in_its_optional_unit(
    tmp_path: pathlib.Path,
) -> None:
    """`--help` travels with `--color`, so no path skips help and compiles."""
    assert ids_for(tmp_path, NESTED_CALL_WITH_HELP_AND_VALUE) == set()


NESTED_CALL_WITH_VALUE_ONLY = (
    "use std::process::Command;\n"
    "fn run(outer: bool, inner: bool, choice: bool) {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    if outer {\n"
    "        if inner {\n"
    '            cmd.arg("--color");\n'
    "        }\n"
    "    }\n"
    '    cmd.arg("always");\n'
    "    if choice {\n"
    '        cmd.arg("build");\n'
    "    } else {\n"
    '        cmd.arg("metadata");\n'
    "    }\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_nested_call_with_only_a_value_option_is_still_offered(
    tmp_path: pathlib.Path,
) -> None:
    """The nested `--color` can consume `always` and leave `build` first."""
    assert ids_for(tmp_path, NESTED_CALL_WITH_VALUE_ONLY) == {"NC-004"}


ANCESTOR_PREREQUISITE_FOR_NESTED_OPTION = (
    "use std::process::Command;\n"
    "fn run(outer: bool, inner: bool, choice: bool) {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    if outer {\n"
    '        cmd.arg("--help");\n'
    "        if inner {\n"
    '            cmd.arg("--color");\n'
    "        }\n"
    "    }\n"
    '    cmd.arg("always");\n'
    "    if choice {\n"
    '        cmd.arg("build");\n'
    "    } else {\n"
    '        cmd.arg("metadata");\n'
    "    }\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_nested_option_keeps_its_ancestors_help_prerequisite(
    tmp_path: pathlib.Path,
) -> None:
    """`--color` only runs when the outer `--help` also runs."""
    assert ids_for(tmp_path, ANCESTOR_PREREQUISITE_FOR_NESTED_OPTION) == set()
