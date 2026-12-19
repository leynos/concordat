"""Spawn-reader edge cases for patterns, constructions and helper bodies."""

from __future__ import annotations

import typing as typ

from concordat.rules.nested_cargo_match import match_arm_binds
from concordat.rules.rust_source import mask_literals
from tests.unit.nested_cargo_nextest_support import ids_for

if typ.TYPE_CHECKING:
    import pathlib


MATCH_OR_PATTERN_PIPE = (
    "use std::process::Command;\n"
    "fn run(flag: bool) {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    match flag {\n"
    '        | true | false => { cmd.arg("build").status().unwrap(); }\n'
    "    }\n"
    "}\n"
)


def test_a_match_or_pattern_pipe_is_not_a_closure(tmp_path: pathlib.Path) -> None:
    """The pattern's leading pipe does not defer the arm's launch as a closure."""
    assert ids_for(tmp_path, MATCH_OR_PATTERN_PIPE) == {"NC-004"}


MATCH_PIPE_BEFORE_A_LATER_CLOSURE = (
    "use std::process::Command;\n"
    "fn run(flag: bool) {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    match flag { | true => {} _ => {} }\n"
    '    let deferred = || cmd.arg("build").status().unwrap();\n'
    "    drop(deferred);\n"
    "}\n"
)


def test_a_match_pattern_pipe_does_not_hide_a_later_closure(
    tmp_path: pathlib.Path,
) -> None:
    """The later `||` is still a closure, so its launch is deferred."""
    assert ids_for(tmp_path, MATCH_PIPE_BEFORE_A_LATER_CLOSURE) == set()


SHORT_CIRCUIT_IN_AN_EARLIER_ARGUMENT = (
    "use std::process::Command;\n"
    "fn ready() -> bool { true }\n"
    'fn select<T>(_: bool, _: T) -> &\'static str { "echo" }\n'
    "fn run(flag: bool) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    drop(Command::new(select(\n"
    '        flag && ready(), cmd.arg("--version").get_program()\n'
    "    )));\n"
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_a_short_circuit_in_an_earlier_argument_does_not_guard_the_probe(
    tmp_path: pathlib.Path,
) -> None:
    """`--version` runs before the constructor, so the probe covers the launch."""
    assert ids_for(tmp_path, SHORT_CIRCUIT_IN_AN_EARLIER_ARGUMENT) == set()


SHORT_CIRCUIT_IN_AN_EARLIER_ARGUMENT_HELPER = (
    "use std::process::Command;\n"
    "fn flag() -> bool { true }\n"
    "fn ready() -> bool { true }\n"
    'fn select<T>(_: bool, _: T) -> &\'static str { "echo" }\n'
    "fn configure(target: &mut Command) {\n"
    "    drop(Command::new(select(\n"
    '        flag() && ready(), target.arg("--version").get_program()\n'
    "    )));\n"
    "}\n"
    "fn run() {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    configure(&mut cmd);\n"
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_a_helper_short_circuit_in_an_earlier_argument_keeps_the_probe(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's earlier `&&` does not guard `target`'s `--version` probe."""
    assert ids_for(tmp_path, SHORT_CIRCUIT_IN_AN_EARLIER_ARGUMENT_HELPER) == set()


RANGE_CALL_IN_A_CONSTRUCTOR = (
    "use std::process::Command;\n"
    'fn select<T>(_: T) -> &\'static str { "echo" }\n'
    "fn configure(target: &mut Command) {\n"
    "    let _ = Command::new(select(\n"
    '        0..target.arg("build").get_args().count()\n'
    "    ));\n"
    "}\n"
    "fn run() {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_range_receiver_after_a_constructor_keeps_the_build_call(
    tmp_path: pathlib.Path,
) -> None:
    """The `..` leaves `target` a plain receiver, so its `build` still counts."""
    assert ids_for(tmp_path, RANGE_CALL_IN_A_CONSTRUCTOR) == {"NC-004"}


OTHER_TARGET_ASSIGNMENT = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    "    let mut other_target = 0;\n"
    "    other_target = 1;\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "}\n"
)


def test_an_assignment_to_another_target_does_not_rebind_the_parameter(
    tmp_path: pathlib.Path,
) -> None:
    """`other_target` is a whole name, so the helper's later launch still counts."""
    assert ids_for(tmp_path, OTHER_TARGET_ASSIGNMENT) == {"NC-004"}


SHADOWING_LET_INITIALIZER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    let target = target.arg("build").status().unwrap();\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "}\n"
)


def test_a_shadowing_let_keeps_its_initializer_launch(
    tmp_path: pathlib.Path,
) -> None:
    """The initializer runs on the old receiver before the new name is bound."""
    assert ids_for(tmp_path, SHADOWING_LET_INITIALIZER) == {"NC-004"}


CONSTRUCTOR_GAP_JOIN = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    Command::new(if target.arg("build").get_args().len() > 0 {\n'
    '        "echo"\n'
    "    } else {\n"
    '        "git"\n'
    "    })\n"
    "    .status()\n"
    "    .unwrap();\n"
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_removed_constructor_text_leaves_adjacent_tokens_separate(
    tmp_path: pathlib.Path,
) -> None:
    """Blanked gaps keep `if` apart from `target`, so the build call survives."""
    assert ids_for(tmp_path, CONSTRUCTOR_GAP_JOIN) == {"NC-004"}


GENERIC_COMMA_IN_A_MATCH_ARM = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    let mut other = Command::new("git");\n'
    "    match Some(&mut other) {\n"
    '        Some(target) => inspect::<Vec<u8>, u16>(target.arg("build")),\n'
    "        None => {}\n"
    "    }\n"
    "}\n"
    "fn inspect<A, B>(_x: &mut Command) {}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_generic_argument_comma_keeps_the_match_binding(
    tmp_path: pathlib.Path,
) -> None:
    """`target` stays shadowed after `inspect::<Vec<u8>, u16>`.

    Its `build` is therefore not attributed to the caller's command.
    """
    assert ids_for(tmp_path, GENERIC_COMMA_IN_A_MATCH_ARM) == set()


def test_a_comma_after_a_generic_call_ends_the_match_arm() -> None:
    """The outer comma still closes the arm after its generic call."""
    source = (
        "match Some(target) { Some(target) => inspect::<Vec<u8>, u16>("
        'target.arg("metadata")), None => target.arg("build") }'
    )
    masked = mask_literals(source)
    first = masked.index("target.arg(")
    second = masked.index("target.arg(", first + 1)
    assert match_arm_binds(masked, "target", 0, first)
    assert not match_arm_binds(masked, "target", 0, second)
