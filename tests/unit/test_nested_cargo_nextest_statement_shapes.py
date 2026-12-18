"""Window closures, loop bindings, helper arguments and guards."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules import nested_cargo_statements as statement_reader
from concordat.rules.nested_cargo_handoffs import command_window
from concordat.rules.nested_cargo_returns import _returning_tail
from concordat.rules.nested_cargo_shadows import (
    _guarded_block,
    file_index,
)
from concordat.rules.nested_cargo_source import brace_pairs
from concordat.rules.nested_cargo_statements import own_statements
from concordat.rules.nested_cargo_window import RustFile, Window
from concordat.rules.rust_source import mask_literals
from tests.unit.nested_cargo_nextest_support import (
    BLOCK_VALUED_LOOP_ITERATOR,
    ids,
    put,
)

if typ.TYPE_CHECKING:
    import pathlib


def _ids_for(tmp_path: pathlib.Path, source: str) -> set[str]:
    """Write a fixture crate holding *source* and return its rule findings."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", source)
    return ids(tmp_path)


WINDOW_STATEMENTS = (
    'let mut command = Command::new(env!("CARGO"));\n'
    'command.arg("--version");\n'
    'command.arg("--help");\n'
    "command.status();\n"
)


def test_the_window_closures_are_scanned_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The spans are computed once per window, not once per statement."""
    source = WINDOW_STATEMENTS
    masked = mask_literals(source)
    calls: list[str] = []
    original = statement_reader.closure_spans

    def counting(text: str) -> list[tuple[int, int]]:
        """Record one scan and delegate to the real scanner."""
        calls.append(text)
        return original(text)

    monkeypatch.setattr(statement_reader, "closure_spans", counting)
    own_statements(masked, masked.index("Command::new"), Window(source, masked))
    assert len(calls) == 1


SHORT_CIRCUIT_IN_ANOTHER_OPERAND = (
    "use std::process::Command;\n"
    "fn build_test_binary(first: bool, second: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    (first || second, command.arg("metadata").status().unwrap());\n'
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_short_circuit_in_another_operand_does_not_skip_the_launch(
    tmp_path: pathlib.Path,
) -> None:
    """The tuple's second element runs either way, so the read ends there."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SHORT_CIRCUIT_IN_ANOTHER_OPERAND)
    assert ids(tmp_path) == set()


PARENTHESISED_RETURN_EXPRESSION = (
    "use std::process::Command;\n"
    "fn probe(command: &mut Command) -> &mut Command {\n"
    '    return (command.arg("--help"));\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    probe(&mut command);\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_parenthesised_return_expression_stays_unconditional(
    tmp_path: pathlib.Path,
) -> None:
    """The helper always adds `--help`, so the caller's launch prints help."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PARENTHESISED_RETURN_EXPRESSION)
    assert ids(tmp_path) == set()


def test_the_window_closures_are_blanked_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each statement takes its share of one mask, not one of its own."""
    source = WINDOW_STATEMENTS
    masked = mask_literals(source)
    calls: list[str] = []
    original = statement_reader._blank_spans

    def counting(text: str, spans: list[tuple[int, int]]) -> str:
        """Record one mask and delegate to the real helper."""
        calls.append(text)
        return original(text, spans)

    monkeypatch.setattr(statement_reader, "_blank_spans", counting)
    own_statements(masked, masked.index("Command::new"), Window(source, masked))
    assert len(calls) == 1


LOOP_BINDING_REBINDS_THE_COMMAND = (
    "use std::process::Command;\n"
    "fn build_test_binary(other: Command) {{\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    for {pattern} in {iterator} {{\n"
    '        command.arg("build").status().unwrap();\n'
    "    }}\n"
    "}}\n"
)


@pytest.mark.parametrize(
    ("pattern", "iterator"),
    [
        ("(mut command,)", "[(other,)]"),
        ("mut command", "[other]"),
    ],
)
def test_a_loop_binding_shadows_only_in_the_loop_body(
    tmp_path: pathlib.Path, pattern: str, iterator: str
) -> None:
    """The loop launches `other`, so the outer command never compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(
        tmp_path,
        "tests/common/mod.rs",
        LOOP_BINDING_REBINDS_THE_COMMAND.format(
            pattern=pattern,
            iterator=iterator,
        ),
    )
    assert ids(tmp_path) == set()


HELPER_RETURNS_BEFORE_BUILDING = (
    "use std::process::Command;\n"
    "fn add_build(command: &mut Command) {\n"
    "    return;\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_build(&mut command);\n"
    "}\n"
)


def test_a_launch_after_an_unconditional_return_is_unreachable(
    tmp_path: pathlib.Path,
) -> None:
    """The helper returns before its build, so the caller launches nothing."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_RETURNS_BEFORE_BUILDING)
    assert ids(tmp_path) == set()


FIELD_ASSIGNMENT_BEFORE_A_HELPER_BUILD = (
    "use std::process::Command;\n"
    "struct Holder { target: i32 }\n"
    "fn add_build(target: &mut Command, holder: &mut Holder, value: i32) {\n"
    "    holder.target = value;\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let mut holder = Holder { target: 0 };\n"
    "    add_build(&mut command, &mut holder, 1);\n"
    "}\n"
)


def test_a_field_assignment_does_not_end_the_helper_read(
    tmp_path: pathlib.Path,
) -> None:
    """`holder.target` is another value, so the helper's build still counts."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", FIELD_ASSIGNMENT_BEFORE_A_HELPER_BUILD)
    assert ids(tmp_path) == {"NC-004"}


ENCLOSING_SHORT_CIRCUIT_AROUND_A_LAUNCH = (
    "use std::process::Command;\n"
    "fn build_test_binary(a: bool, b: bool, c: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    let _ = (a && (b || c, command.arg("metadata").status().is_ok()).1);\n'
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_an_enclosing_short_circuit_still_skips_the_launch(
    tmp_path: pathlib.Path,
) -> None:
    """A false `a` skips the metadata run, so the later `build` is the first."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ENCLOSING_SHORT_CIRCUIT_AROUND_A_LAUNCH)
    assert ids(tmp_path) == {"NC-004"}


COMMENTED_BINDING_WITH_A_NOOP_HELPER = (
    "use std::process::Command;\n"
    "fn probe_version() {\n"
    '    let mut command = /* fixture */ Command::new("rustc");\n'
    "    noop(&mut command);\n"
    '    command.arg("input.rs").status().unwrap();\n'
    "}\n"
    "fn noop(_command: &mut Command) {}\n"
)


def test_a_comment_bound_command_is_read_even_with_a_noop_helper(
    tmp_path: pathlib.Path,
) -> None:
    """The bindings are read the same way, so the compile is still reported."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", COMMENTED_BINDING_WITH_A_NOOP_HELPER)
    assert ids(tmp_path) == {"NC-004"}


DIVERGING_HELPER_ARGUMENT = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command, done: ()) {\n"
    "    let _ = done;\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command, return);\n"
    "}\n"
)


def test_a_diverging_helper_argument_is_not_evaluated(
    tmp_path: pathlib.Path,
) -> None:
    """`return` diverges before the call, so the helper's build never runs."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", DIVERGING_HELPER_ARGUMENT)
    assert ids(tmp_path) == set()


UNIT_HELPER_ARGUMENT = DIVERGING_HELPER_ARGUMENT.replace(
    "configure(&mut command, return);", "configure(&mut command, ());"
)


def test_a_unit_helper_argument_still_allows_the_handoff(
    tmp_path: pathlib.Path,
) -> None:
    """A normal argument runs the helper, so the caller's command compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNIT_HELPER_ARGUMENT)
    assert ids(tmp_path) == {"NC-004"}


UNSPACED_LOOP_BODY_AFTER_A_BLOCK_ITERATOR = BLOCK_VALUED_LOOP_ITERATOR.replace(
    "] } {", "] }{"
)


def test_an_unspaced_loop_body_after_a_block_iterator(
    tmp_path: pathlib.Path,
) -> None:
    """A body written against the iterator's brace is still the body."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(
        tmp_path,
        "tests/common/mod.rs",
        UNSPACED_LOOP_BODY_AFTER_A_BLOCK_ITERATOR,
    )
    assert ids(tmp_path) == set()


ORDINARY_IF_BEFORE_THE_COMMAND = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn build_test_binary(other: fn(&mut Command), flag: bool) {\n"
    "    configure(other);\n"
    "    if flag {}\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "}\n"
)


def test_an_ordinary_if_is_not_a_match_arm(tmp_path: pathlib.Path) -> None:
    """Only a `match` body binds arm patterns, so the handoff still happens."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ORDINARY_IF_BEFORE_THE_COMMAND)
    assert ids(tmp_path) == {"NC-004"}


SPACED_CONSTRUCTOR_IN_AN_ARGUMENT = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    command.arg("build").arg(\n'
    '        Command :: new ("git")'
    '.arg("status").status().unwrap().to_string(),\n'
    "    );\n"
    "}\n"
)


SPACED_CONSTRUCTOR_BEFORE_A_LAUNCH = SPACED_CONSTRUCTOR_IN_AN_ARGUMENT.replace(
    "    );\n}", "    );\n    command.status().unwrap();\n}"
)


def test_a_spaced_constructor_inside_an_argument_keeps_the_outer_launch(
    tmp_path: pathlib.Path,
) -> None:
    """Cargo's own launch after the argument still compiles its build."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(
        tmp_path,
        "tests/common/mod.rs",
        SPACED_CONSTRUCTOR_BEFORE_A_LAUNCH,
    )
    assert ids(tmp_path) == {"NC-004"}


def test_a_spaced_constructor_ends_the_command_window(
    tmp_path: pathlib.Path,
) -> None:
    """Git's launch is not the Cargo command's, so nothing compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPACED_CONSTRUCTOR_IN_AN_ARGUMENT)
    assert ids(tmp_path) == set()


SPACED_CONSTRUCTOR_IN_A_HELPER = (
    "use std::process::Command;\n"
    "fn add_build(command: &mut Command) {\n"
    '    Command :: new ("git").status().unwrap();\n'
    '    command.arg("build");\n'
    "}\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_build(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_spaced_constructor_is_passed_over_in_the_helper(
    tmp_path: pathlib.Path,
) -> None:
    """Git is another command's, but the later argument still reaches Cargo."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPACED_CONSTRUCTOR_IN_A_HELPER)
    assert ids(tmp_path) == {"NC-004"}


CONSTRUCTOR_BESIDE_THE_ARGUMENT = (
    "use std::process::Command;\n"
    "fn add_build(command: &mut Command) {\n"
    '    let _ = (Command::new("echo"), command.arg("build"));\n'
    "}\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_build(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_constructor_beside_the_argument_leaves_it_in_place(
    tmp_path: pathlib.Path,
) -> None:
    """Both tuple operands run, so the helper's argument still reaches Cargo."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONSTRUCTOR_BESIDE_THE_ARGUMENT)
    assert ids(tmp_path) == {"NC-004"}


ARGUMENT_INSIDE_ANOTHER_CONSTRUCTOR = (
    "use std::process::Command;\n"
    "fn add_build(command: &mut Command) {\n"
    '    let _ = (Command::new(command.arg("build").get_program()),);\n'
    "}\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_build(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_an_argument_inside_another_constructor_is_kept(
    tmp_path: pathlib.Path,
) -> None:
    """`command.arg("build")` runs before the other constructor in its argument."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ARGUMENT_INSIDE_ANOTHER_CONSTRUCTOR)
    assert ids(tmp_path) == {"NC-004"}


ARGUMENT_INSIDE_ANOTHER_CONSTRUCTOR_IN_A_TEST = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    let _ = (Command::new(command.arg("build").get_program()),);\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_the_statement_reader_keeps_a_call_inside_another_constructor(
    tmp_path: pathlib.Path,
) -> None:
    """The `build` is added before the other constructor, so the launch builds."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(
        tmp_path,
        "tests/common/mod.rs",
        ARGUMENT_INSIDE_ANOTHER_CONSTRUCTOR_IN_A_TEST,
    )
    assert ids(tmp_path) == {"NC-004"}


def test_another_receivers_launch_does_not_skip_the_tail_guard() -> None:
    """`other.output()` is not the command's launch, so the tail is guarded."""
    pieces = [
        'command.env("X", other.output().unwrap().status.to_string());',
        "if skip() { return; }",
        'command.arg("-V");',
    ]
    masked = [
        'command.env(" ", other.output().unwrap().status.to_string());',
        "if skip() { return; }",
        'command.arg("  ");',
    ]
    text, guarded = _returning_tail(list(pieces), list(masked), "command")
    assert text[-1].startswith("{")
    assert text[-1].endswith("}")
    assert guarded[-1].startswith("{")
    assert guarded[-1].endswith("}")


RANGE_BEFORE_THE_ARGUMENT = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    let _ = 0..command.arg("build").get_args().len();\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_range_is_not_a_field_separator(tmp_path: pathlib.Path) -> None:
    """`0..command` leaves the command a plain receiver, so the build counts."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", RANGE_BEFORE_THE_ARGUMENT)
    assert ids(tmp_path) == {"NC-004"}


SHORT_CIRCUIT_INSIDE_A_HELPER_ARGUMENT = (
    "use std::process::Command;\n"
    "fn setup(target: &mut Command, flag: bool) -> bool {\n"
    '    target.arg("--version");\n'
    "    flag\n"
    "}\n"
    "fn probe(a: bool, b: bool) {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    let _ready = setup(&mut command, a && b);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_short_circuit_inside_a_helper_argument_does_not_guard_it(
    tmp_path: pathlib.Path,
) -> None:
    """`setup` runs whatever `b` is, so its `--version` is on every path."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SHORT_CIRCUIT_INSIDE_A_HELPER_ARGUMENT)
    assert ids(tmp_path) == set()


SHORT_CIRCUIT_INSIDE_AN_EARLIER_ARGUMENT = (
    "use std::process::Command;\n"
    "fn probe(enabled: bool, ready: bool) {\n"
    '    Command::new("rustc")\n'
    '        .env("FEATURE", (enabled && ready).to_string())\n'
    '        .arg("--version")\n'
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_short_circuit_inside_an_earlier_argument_does_not_guard_a_later_call(
    tmp_path: pathlib.Path,
) -> None:
    """The `&&` in the env value cannot skip the later `--version` call."""
    assert _ids_for(tmp_path, SHORT_CIRCUIT_INSIDE_AN_EARLIER_ARGUMENT) == set()


HELPER_CALL_AS_A_SHORT_CIRCUIT_OPERAND = (
    "use std::process::Command;\n"
    "fn probe(a: bool, b: bool) {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    let _ = a && setup(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
    "fn setup(target: &mut Command) -> bool {\n"
    '    target.arg("--version");\n'
    "    true\n"
    "}\n"
)


def test_a_helper_call_as_a_short_circuit_operand_is_still_guarded(
    tmp_path: pathlib.Path,
) -> None:
    """The call itself is the operand, so its `--version` may be skipped."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_CALL_AS_A_SHORT_CIRCUIT_OPERAND)
    assert ids(tmp_path) == {"NC-004"}


PARENTHESISED_SHORT_CIRCUIT_HELPER_ARGUMENT = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command, query: bool) {\n"
    '    let _ = query && (target.arg("--version").get_args().next().is_some());\n'
    "}\n"
    "fn run(query: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    configure(&mut command, query);\n"
    '    command.arg("input.rs").status().unwrap();\n'
    "}\n"
)


def test_a_parenthesised_short_circuit_operand_guards_a_helper_argument(
    tmp_path: pathlib.Path,
) -> None:
    """A grouping parenthesis after `&&` still makes the flag conditional."""
    assert _ids_for(tmp_path, PARENTHESISED_SHORT_CIRCUIT_HELPER_ARGUMENT) == {"NC-004"}


PARENTHESISED_OR_DIRECT_ARGUMENT = (
    "use std::process::Command;\n"
    "fn run(query: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    '    let _ = query || (command.arg("--version").get_args().next().is_some());\n'
    '    command.arg("input.rs").status().unwrap();\n'
    "}\n"
)


def test_a_parenthesised_or_operand_guards_a_direct_argument_call(
    tmp_path: pathlib.Path,
) -> None:
    """A grouping parenthesis after `||` still makes a direct flag conditional."""
    assert _ids_for(tmp_path, PARENTHESISED_OR_DIRECT_ARGUMENT) == {"NC-004"}


def test_a_two_argument_helper_call_is_spliced_after_the_call() -> None:
    """The helper's statements follow the call, not its first argument."""
    source = (
        "fn configure(command: &mut Command, enabled: bool) {\n"
        '    if enabled { command.arg("build"); }\n'
        "}\n"
        "fn run() {\n"
        '    let mut command = Command::new("cargo");\n'
        "    configure(&mut command, true);\n"
        "    command.status().unwrap();\n"
        "}\n"
    )
    masked = mask_literals(source)
    start = masked.index("Command::new")
    window = command_window(
        RustFile(source, masked, dict(brace_pairs(masked)), file_index(masked)), start
    )
    call = "configure(&mut command, true);"
    assert call in window.text
    inserted = window.text.index('command.arg("build")')
    assert inserted > window.text.index(call)


IF_LET_BLOCK_INITIALIZER = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn hook() -> Option<fn(&mut Command)> { None }\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if let Some(configure) = { hook() } {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "}\n"
)


def test_a_block_initializer_still_opens_the_guard(tmp_path: pathlib.Path) -> None:
    """The arm binds `configure`, so the call reaches the callback, not a helper."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", IF_LET_BLOCK_INITIALIZER)
    assert ids(tmp_path) == set()


GUARD_BODY_BEFORE_A_SEPARATE_BLOCK = (
    "if let Some(configure) = hook { configure(&mut command); } { noop(); }"
)


BLOCK_INITIALIZER_GUARD = (
    "if let Some(configure) = { hook() } { configure(&mut command); }"
)


def test_a_guard_body_before_a_separate_block_is_not_an_initializer() -> None:
    """The binding lives in the guard body, so the separate block is not its value."""
    masked = mask_literals(GUARD_BODY_BEFORE_A_SEPARATE_BLOCK)
    binder = masked.index("Some(configure) =") + len("Some(configure) =")
    call_at = masked.index("configure(&mut")
    guard = _guarded_block(masked, binder, 0, call_at)
    assert guard is not None
    assert masked[guard] == "{"
    assert masked.index("configure(&mut") > guard


def test_a_block_initializer_is_still_an_initializer() -> None:
    """`= { hook() }` puts the block before the guard, so it is skipped."""
    masked = mask_literals(BLOCK_INITIALIZER_GUARD)
    binder = masked.index("Some(configure) =") + len("Some(configure) =")
    call_at = masked.index("configure(&mut")
    guard = _guarded_block(masked, binder, 0, call_at)
    assert guard is not None
    assert masked[guard] == "{"
    assert masked[guard + 1 :].lstrip().startswith("configure(&mut")


IF_LET_CALL_IN_THE_INITIALIZER = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if let Some(configure) = {\n"
    "        configure(&mut command);\n"
    "        None::<fn(&mut Command)>\n"
    "    } {\n"
    "        drop(configure);\n"
    "    }\n"
    "}\n"
)


def test_a_call_in_the_initializer_is_still_the_free_function(
    tmp_path: pathlib.Path,
) -> None:
    """The initializer runs before the binding, so the helper's build counts."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", IF_LET_CALL_IN_THE_INITIALIZER)
    assert ids(tmp_path) == {"NC-004"}


MATCH_BLOCK_SCRUTINEE = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn other(_: &mut Command) {}\n"
    "fn hook() -> fn(&mut Command) { other }\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let _ = match { hook() } {\n"
    "        configure => configure(&mut command),\n"
    "    };\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_block_scrutinee_still_opens_the_arm_list(tmp_path: pathlib.Path) -> None:
    """The arm binds `configure`, so its call is the callback's, not a helper's."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", MATCH_BLOCK_SCRUTINEE)
    assert ids(tmp_path) == set()


STRUCT_LITERAL_IN_THE_ARM = (
    "use std::process::Command;\n"
    "struct Value { n: usize }\n"
    "fn configure(command: &mut Command) -> usize {\n"
    '    command.arg("build").status().unwrap();\n'
    "    0\n"
    "}\n"
    "fn build_test_binary(callback: fn(&mut Command) -> usize) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let _ = match callback {\n"
    "        configure => Value { n: 0 }.n + configure(&mut command),\n"
    "    };\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_struct_literal_does_not_end_the_arm(tmp_path: pathlib.Path) -> None:
    """The arm binding holds past `Value { .. }`, so the call is the callback's."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", STRUCT_LITERAL_IN_THE_ARM)
    assert ids(tmp_path) == set()
