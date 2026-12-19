"""Spaced lookups, closures, option values and postfix calls."""

from __future__ import annotations

import typing as typ

from concordat.rules.nested_cargo_closures import closure_spans
from concordat.rules.nested_cargo_shadows import _guarded_block
from concordat.rules.rust_source import mask_literals
from tests.unit.nested_cargo_nextest_support import (
    ids,
    put,
)

if typ.TYPE_CHECKING:
    import pathlib

SPACED_CARGO_LOOKUP = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(std::env :: var_os("CARGO").unwrap());\n'
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_spaced_cargo_lookup_is_still_the_constructor_argument(
    tmp_path: pathlib.Path,
) -> None:
    """Rust allows whitespace around `::`, so the wrapped lookup still spawns."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPACED_CARGO_LOOKUP)
    assert ids(tmp_path) == {"NC-004"}


ARRAY_REPEAT_BEFORE_THE_ARGUMENT = (
    "use std::process::Command;\n"
    "fn build_test_binary(n: usize) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    command.args(vec!["-q"; n]).arg("build").status().unwrap();\n'
    "}\n"
)


def test_an_array_repeat_semicolon_does_not_split_the_chain(
    tmp_path: pathlib.Path,
) -> None:
    """`[value; count]` is one expression, so the launch after it is the command's."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ARRAY_REPEAT_BEFORE_THE_ARGUMENT)
    assert ids(tmp_path) == {"NC-004"}


GUARDED_ARGS_CALL = (
    "use std::process::Command;\n"
    "fn build_test_binary(show: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    let _ = show\n"
    '        && command.args(["help", "build"]).get_args().next().is_some();\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_guarded_args_call_gives_all_of_its_words(tmp_path: pathlib.Path) -> None:
    """`help` and `build` arrive together, so the run never compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GUARDED_ARGS_CALL)
    assert ids(tmp_path) == set()


SEPARATOR_IN_A_PAIRED_ARM = (
    "use std::process::Command;\n"
    "fn build_test_binary(which: bool, verbose: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if which {\n"
    '        command.arg("test");\n'
    "    } else {\n"
    '        command.args(["help", "--"]);\n'
    "    }\n"
    "    if verbose {\n"
    '        command.arg("-v");\n'
    "    }\n"
    '    command.arg("--help").status().unwrap();\n'
    "}\n"
)


def test_a_separator_stays_in_its_own_paired_arm(tmp_path: pathlib.Path) -> None:
    """The `--` is the else arm's; the test arm still gets `--help`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SEPARATOR_IN_A_PAIRED_ARM)
    assert ids(tmp_path) == set()


TRY_OPERAND_BEFORE_A_BLOCK = (
    "use std::process::Command;\n"
    "fn ready() -> Result<bool, Box<dyn std::error::Error>> { Ok(false) }\n"
    "fn build_test_binary() -> Result<(), Box<dyn std::error::Error>> {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    let _ = ready()? || { command.arg("build").status()?.success() };\n'
    "    Ok(())\n"
    "}\n"
)


def test_a_try_operand_before_a_boolean_operator_is_not_a_closure(
    tmp_path: pathlib.Path,
) -> None:
    """`?` ends the operand, so the block's launch is not deferred."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", TRY_OPERAND_BEFORE_A_BLOCK)
    assert ids(tmp_path) == {"NC-004"}


OR_PATTERN_IN_A_CLOSURE_HEADER = (
    "use std::process::Command;\n"
    "enum Slot { Left(i32), Right(i32) }\n"
    "fn build_test_binary(slot: Slot) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let run = |(Slot::Left(x) | Slot::Right(x)): Slot| {\n"
    '        command.arg("build").status().unwrap();\n'
    "        x\n"
    "    };\n"
    "    drop(run);\n"
    "}\n"
)


def test_a_grouped_or_pattern_closes_at_the_header_pipe() -> None:
    """An alternative inside a grouped parameter is not the header's end."""
    source = (
        "let run = |(Slot::Left(x) | Slot::Right(x)): Slot| {\n"
        '    command.arg("build").status().unwrap();\n'
        "    x\n"
        "};\n"
    )
    launch = source.index("command.arg")
    assert any(start < launch < stop for start, stop in closure_spans(source))


def test_a_grouped_or_pattern_closure_defers_its_launch(
    tmp_path: pathlib.Path,
) -> None:
    """The deferred body holds the launch, so the caller's command is unused."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", OR_PATTERN_IN_A_CLOSURE_HEADER)
    assert ids(tmp_path) == set()


POSTFIX_CALL_ON_A_CLOSURE_BLOCK = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let deferred = || { 0_i32 }.max("
    '{ command.arg("build").status().unwrap(); 0 });\n'
    "    drop(deferred);\n"
    "}\n"
)


def test_an_untyped_closure_body_continues_through_a_postfix_call() -> None:
    """`.max(..)` is part of the deferred expression, so its block defers too."""
    source = (
        "let deferred = || { 0_i32 }.max("
        '{ command.arg("build").status().unwrap(); 0 });'
    )
    launch = source.index("command.arg")
    assert any(start < launch < stop for start, stop in closure_spans(source))


def test_a_postfix_call_on_a_closure_block_defers_its_launch(
    tmp_path: pathlib.Path,
) -> None:
    """The whole expression body is deferred, so the command is never run."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", POSTFIX_CALL_ON_A_CLOSURE_BLOCK)
    assert ids(tmp_path) == set()


def test_a_typed_closure_body_still_ends_at_its_block() -> None:
    """A declared return type takes only a block body, not a later call."""
    source = 'let deferred = || -> i32 { 0 };\ncommand.arg("build").status().unwrap();'
    launch = source.index("command.arg")
    assert not any(start < launch < stop for start, stop in closure_spans(source))


WORD_AFTER_A_CONDITIONAL_SEPARATOR = (
    "use std::process::Command;\n"
    "fn run(enabled: bool, topic: &str) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if enabled {\n"
    '        command.args([topic, "--", "build"]);\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_compiling_word_after_a_conditional_separator_is_not_a_subcommand(
    tmp_path: pathlib.Path,
) -> None:
    """`--` sends `build` to the program, so the conditional path runs cargo bare."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", WORD_AFTER_A_CONDITIONAL_SEPARATOR)
    assert ids(tmp_path) == set()


WORD_BEFORE_A_CONDITIONAL_SEPARATOR = (
    "use std::process::Command;\n"
    "fn run(enabled: bool, flag: &str) -> bool {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if enabled {\n"
    '        command.args([flag, "build", "--", "x"]);\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "    enabled\n"
    "}\n"
)


def test_a_compiling_word_before_a_conditional_separator_still_counts(
    tmp_path: pathlib.Path,
) -> None:
    """An unreadable word before `build` leaves `build` as the subcommand."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", WORD_BEFORE_A_CONDITIONAL_SEPARATOR)
    assert ids(tmp_path) == {"NC-004"}


QUALIFIED_FIELD_RECEIVER_IN_A_STATEMENT = (
    "use std::process::Command;\n"
    "struct Holder { cmd: Command }\n"
    "fn run() {\n"
    '    let mut holder = Holder { cmd: Command::new("cargo") };\n'
    '    let mut cmd = Command::new("cargo");\n'
    '    let _ = Command::new(holder . cmd.arg("build").get_program());\n'
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_qualified_field_receiver_in_a_constructor_is_not_the_binding(
    tmp_path: pathlib.Path,
) -> None:
    """`holder . cmd` is a field, not the tracked `cmd`, so its `build` is ignored."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", QUALIFIED_FIELD_RECEIVER_IN_A_STATEMENT)
    assert ids(tmp_path) == set()


QUALIFIED_FIELD_RECEIVER_IN_A_HELPER = (
    "use std::process::Command;\n"
    "struct Holder { target: Command }\n"
    "fn add(mut holder: Holder, target: &mut Command) {\n"
    '    let _ = Command::new(holder . target.arg("build").get_program());\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    '    let holder = Holder { target: Command::new("cargo") };\n'
    "    add(holder, &mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_qualified_field_receiver_in_a_helper_is_not_the_parameter(
    tmp_path: pathlib.Path,
) -> None:
    """`holder . target` is a field, so the helper does not add `build`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", QUALIFIED_FIELD_RECEIVER_IN_A_HELPER)
    assert ids(tmp_path) == set()


RAW_IDENTIFIER_GROUPING = (
    "use std::process::Command;\n"
    "fn r#return(command: Command) -> Command { command }\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("build");\n'
    "    r#return(command).status().unwrap();\n"
    "}\n"
)


def test_a_raw_identifier_call_is_not_a_grouping_parenthesis(
    tmp_path: pathlib.Path,
) -> None:
    """`r#return(..)` is a call, so it does not launch the tracked command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", RAW_IDENTIFIER_GROUPING)
    assert ids(tmp_path) == set()


RAW_IDENTIFIER_AROUND_CONSTRUCTOR = (
    "use std::process::Command;\n"
    "fn r#return(command: &mut Command) -> &mut Command { command }\n"
    "fn run() {\n"
    '    r#return(Command::new("cargo").arg("build")).status().unwrap();\n'
    "}\n"
)


def test_a_raw_identifier_call_around_a_constructor_does_not_launch_it(
    tmp_path: pathlib.Path,
) -> None:
    """An enclosing `r#return(..)` call still declines the constructor chain."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", RAW_IDENTIFIER_AROUND_CONSTRUCTOR)
    assert ids(tmp_path) == set()


SPACED_METHOD_CALL_IN_A_CONSTRUCTOR = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    let _ = (Command::new(command . arg("build").get_program()),);\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_spaced_method_call_in_a_constructor_keeps_its_receiver(
    tmp_path: pathlib.Path,
) -> None:
    """`command . arg("build")` runs before the other constructor and counts."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPACED_METHOD_CALL_IN_A_CONSTRUCTOR)
    assert ids(tmp_path) == {"NC-004"}


HELPER_CALL_AFTER_A_CALL_OPERAND = (
    "use std::process::Command;\n"
    "fn ready() -> bool { true }\n"
    "fn setup(target: &mut Command) -> bool {\n"
    '    target.arg("--version");\n'
    "    true\n"
    "}\n"
    "fn probe() {\n"
    '    let mut cmd = Command::new(env!("RUSTC"));\n'
    "    ready() && setup(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_helper_call_after_a_call_operand_is_still_short_circuited(
    tmp_path: pathlib.Path,
) -> None:
    """`ready()`'s `(` is not the helper's, so `&&` still guards the helper."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_CALL_AFTER_A_CALL_OPERAND)
    assert ids(tmp_path) == {"NC-004"}


SEMICOLON_INSIDE_A_HELPER_ARGUMENT = (
    "use std::process::Command;\n"
    "fn ready() -> bool { true }\n"
    "fn setup(target: &mut Command, enabled: bool) -> bool {\n"
    '    target.arg("--version");\n'
    "    enabled\n"
    "}\n"
    "fn probe(a: bool) {\n"
    '    let mut cmd = Command::new(env!("RUSTC"));\n'
    "    ready() && setup(&mut cmd, { let x = a; x });\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_semicolon_inside_a_helper_argument_does_not_hide_the_operator(
    tmp_path: pathlib.Path,
) -> None:
    """The block's `;` is not the statement's, so `&&` still guards the helper."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SEMICOLON_INSIDE_A_HELPER_ARGUMENT)
    assert ids(tmp_path) == {"NC-004"}


UNGUARDED_BLOCK_ARGUMENT_HELPER_CALL = SEMICOLON_INSIDE_A_HELPER_ARGUMENT.replace(
    "ready() && setup(", "setup("
)


def test_an_unguarded_block_argument_helper_call_always_adds_its_flag(
    tmp_path: pathlib.Path,
) -> None:
    """Without `&&` the helper's `--version` runs on every path, so it is a probe."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNGUARDED_BLOCK_ARGUMENT_HELPER_CALL)
    assert ids(tmp_path) == set()


HELPER_CALL_IN_AN_IF_BODY = (
    "use std::process::Command;\n"
    "fn setup(target: &mut Command) {\n"
    '    target.arg("--version");\n'
    "}\n"
    "fn probe(a: bool, b: bool) {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    if a && b {\n"
    "        setup(&mut command);\n"
    '        command.arg("main.rs");\n'
    "        command.status().unwrap();\n"
    "    }\n"
    "}\n"
)


def test_an_if_header_condition_does_not_guard_the_bodys_helper_call(
    tmp_path: pathlib.Path,
) -> None:
    """The condition's `&&` does not make the helper's `--version` optional."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_CALL_IN_AN_IF_BODY)
    assert ids(tmp_path) == set()


NESTED_VALUE_OPTION_BEFORE_A_PAIRED_CHOICE = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool, mode: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if a {\n"
    "        if b {\n"
    '            command.arg("--color");\n'
    "        }\n"
    "    }\n"
    '    command.arg("always");\n'
    "    if mode {\n"
    '        command.arg("build");\n'
    "    } else {\n"
    '        command.arg("check");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_nested_value_option_is_kept_on_a_paired_choice_path(
    tmp_path: pathlib.Path,
) -> None:
    """`--color` can consume `always`, leaving the arm's subcommand to compile."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", NESTED_VALUE_OPTION_BEFORE_A_PAIRED_CHOICE)
    assert ids(tmp_path) == {"NC-004"}


TWO_INDEPENDENT_VALUE_OPTION_BLOCKS = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool, mode: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if a {\n"
    '        command.arg("--color");\n'
    "    }\n"
    "    if b {\n"
    '        command.arg("--color");\n'
    "    }\n"
    '    command.arg("always");\n'
    "    if mode {\n"
    '        command.arg("build");\n'
    "    } else {\n"
    '        command.arg("check");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_one_of_two_independent_value_option_blocks_is_kept(
    tmp_path: pathlib.Path,
) -> None:
    """Taking exactly one `--color` consumes `always`, so the arm compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", TWO_INDEPENDENT_VALUE_OPTION_BLOCKS)
    assert ids(tmp_path) == {"NC-004"}


PARENTHESIZED_CONSTRUCTOR_LAUNCH = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    (Command::new("cargo").arg("build")).status().unwrap();\n'
    "}\n"
)


def test_a_parenthesized_constructor_chain_still_launches(
    tmp_path: pathlib.Path,
) -> None:
    """Grouping parentheses do not change the command the launch belongs to."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PARENTHESIZED_CONSTRUCTOR_LAUNCH)
    assert ids(tmp_path) == {"NC-004"}


POSTFIX_INITIALIZER_GUARD = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn hook() -> Option<fn(&mut Command)> { None }\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if let Some(configure) = { hook() }.or(None) {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_postfix_call_on_a_block_initializer_still_opens_the_guard(
    tmp_path: pathlib.Path,
) -> None:
    """The pattern binds `configure`, so the free helper's launch is not read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", POSTFIX_INITIALIZER_GUARD)
    assert ids(tmp_path) == set()


def test_a_postfix_call_on_a_block_initializer_returns_the_guard() -> None:
    """`{ hook() }.or(None)` is still the initializer, before the guard body."""
    source = "if let Some(configure) = { hook() }.or(None) { configure(&mut command); }"
    masked = mask_literals(source)
    binder = masked.index("Some(configure) =") + len("Some(configure) =")
    call_at = masked.index("configure(&mut")
    guard = _guarded_block(masked, binder, 0, call_at)
    assert guard is not None
    assert masked[guard + 1 :].lstrip().startswith("configure(&mut")


UNGUARDED_WORD_AFTER_A_SEPARATOR = (
    "use std::process::Command;\n"
    "fn run(topic: &str) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.args([topic, "--", "build"]);\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_compiling_word_after_an_unconditional_separator_is_not_a_subcommand(
    tmp_path: pathlib.Path,
) -> None:
    """`--` ends cargo's words on every path, so `build` goes to the program."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNGUARDED_WORD_AFTER_A_SEPARATOR)
    assert ids(tmp_path) == set()


HELPER_CHAIN_AFTER_ANOTHER_CONSTRUCTOR = (
    "use std::process::Command;\n"
    "fn add_build(target: &mut Command) {\n"
    '    drop(Command::new(target.arg("--quiet").arg("build").get_program()));\n'
    "}\n"
    "fn run() {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    add_build(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_tracked_chain_inside_another_constructor_keeps_its_later_calls(
    tmp_path: pathlib.Path,
) -> None:
    """`.arg("build")` follows the first call on `target` and still reaches cargo."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_CHAIN_AFTER_ANOTHER_CONSTRUCTOR)
    assert ids(tmp_path) == {"NC-004"}


HELPER_ARGUMENT_AFTER_AN_IF_CONDITION = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command, a: bool, b: bool) {\n"
    "    if a && b {}\n"
    '    target.arg("--version");\n'
    "}\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    configure(&mut command, a, b);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_an_if_header_short_circuit_does_not_guard_a_later_helper_argument(
    tmp_path: pathlib.Path,
) -> None:
    """The helper always adds `--version`, so the `rustc` run is a probe."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_ARGUMENT_AFTER_AN_IF_CONDITION)
    assert ids(tmp_path) == set()


GROUPED_CONSTRUCTOR_IN_A_RETURN = (
    "use std::process::Command;\n"
    "fn run() -> std::process::ExitStatus {\n"
    '    return (Command::new("cargo").arg("build")).status().unwrap();\n'
    "}\n"
)


def test_a_grouped_constructor_after_return_still_launches(
    tmp_path: pathlib.Path,
) -> None:
    """`return` is a keyword, not a callable, so its parenthesis groups the command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GROUPED_CONSTRUCTOR_IN_A_RETURN)
    assert ids(tmp_path) == {"NC-004"}


GROUPED_BINDING_IN_A_RETURN = (
    "use std::process::Command;\n"
    "fn run() -> std::process::ExitStatus {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("build");\n'
    "    return (command).status().unwrap();\n"
    "}\n"
)


def test_a_grouped_binding_after_return_keeps_its_launch(
    tmp_path: pathlib.Path,
) -> None:
    """`(command).status()` is the binding's launch even after `return`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GROUPED_BINDING_IN_A_RETURN)
    assert ids(tmp_path) == {"NC-004"}


GUARDED_LAUNCH_INSIDE_ANOTHER_CONSTRUCTOR = (
    "use std::process::Command;\n"
    "fn run(run: bool) {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    drop(Command::new(\n"
    '        if run && cmd.status().is_ok() { "echo" } else { "false" }\n'
    "    ));\n"
    '    cmd.arg("build");\n'
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_guard_around_a_retained_launch_is_kept(
    tmp_path: pathlib.Path,
) -> None:
    """When `run` is false the later `cargo build` still runs."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GUARDED_LAUNCH_INSIDE_ANOTHER_CONSTRUCTOR)
    assert ids(tmp_path) == {"NC-004"}


NESTED_VALUE_OPTION_ABSENT_PATH = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool, choose: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if a {\n"
    "        if b {\n"
    '            command.arg("--color");\n'
    "        }\n"
    "    }\n"
    '    command.arg("test");\n'
    "    if choose {\n"
    '        command.arg("needle");\n'
    "    } else {\n"
    '        command.arg("other");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_nested_value_option_has_an_absent_path(
    tmp_path: pathlib.Path,
) -> None:
    """When the nested block is skipped, `cargo test needle` still compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", NESTED_VALUE_OPTION_ABSENT_PATH)
    assert ids(tmp_path) == {"NC-004"}


def option_blocks_source(arms: tuple[str, str], blocks: int = 24) -> str:
    """Return a source with *blocks* independent `--color` blocks and two arms."""
    lines = [
        "use std::process::Command;\n",
        f"fn run(flags: [bool; {blocks}], mode: bool) {{\n",
        '    let mut command = Command::new("cargo");\n',
    ]
    lines.extend(
        f'    if flags[{i}] {{ command.arg("--color"); }}\n' for i in range(blocks)
    )
    arm = (
        f'    if mode {{ command.arg("{arms[0]}"); }}'
        f' else {{ command.arg("{arms[1]}"); }}\n'
    )
    lines.extend([
        arm,
        "    command.status().unwrap();\n",
        "}\n",
    ])
    return "".join(lines)


def test_many_independent_value_option_blocks_are_bounded(
    tmp_path: pathlib.Path,
) -> None:
    """An odd number of `--color` blocks leaves the arm's word as subcommand."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    source = option_blocks_source(("build", "check"))
    put(tmp_path, "tests/common/mod.rs", source)
    assert ids(tmp_path) == {"NC-004"}


def test_many_independent_value_option_blocks_finish_when_none_compile(
    tmp_path: pathlib.Path,
) -> None:
    """With non-compiling arms, the bounded search still finishes and is quiet."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    source = option_blocks_source(("metadata", "fetch"))
    put(tmp_path, "tests/common/mod.rs", source)
    assert ids(tmp_path) == set()
