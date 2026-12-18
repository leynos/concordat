"""Closures, options, match arms, constants and comments."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.nested_cargo_closures import closure_spans
from concordat.rules.nested_cargo_statements import _blank_spans
from concordat.rules.rust_source import mask_literals
from tests.unit.nested_cargo_nextest_support import (
    ids,
    put,
)

if typ.TYPE_CHECKING:
    import pathlib

CLOSURE_RUNNING_LATER_IN_ITS_BODY = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("rustc");\n'
    '    command.arg("input.rs");\n'
    "    let _later = |command: &mut Command| {\n"
    '        command.arg("other.rs");\n'
    "        command.status().unwrap();\n"
    "    };\n"
    "}\n"
)


def test_a_closure_body_keeps_hiding_across_its_own_semicolon(
    tmp_path: pathlib.Path,
) -> None:
    """A `;` inside the body splits the statement, not the closure's scope."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CLOSURE_RUNNING_LATER_IN_ITS_BODY)
    assert ids(tmp_path) == set()


def test_closure_hiding_reads_the_text_before_the_statement() -> None:
    """A statement after a body's `;` is hidden by the header before it."""
    source = 'let f = |command: &mut Command| { command.arg("x");\ncommand.status(); };'
    masked = mask_literals(source)
    begin = masked.index("command.status")
    stop = masked.index(";", begin)
    ((start, end),) = closure_spans(masked)
    assert start < begin < stop <= end
    assert masked[begin:stop].strip() != ""
    assert _blank_spans(masked, closure_spans(masked))[begin:stop].strip() == ""


HELP_BESIDE_A_CONDITIONAL_SUBCOMMAND = (
    "use std::process::Command;\n"
    "fn run(show: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    if show { command.args(["build", "--help"]); }\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_help_flag_beside_a_conditional_subcommand_excuses_it(
    tmp_path: pathlib.Path,
) -> None:
    """The block that gives `build` gives `--help` with it, so nothing builds."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELP_BESIDE_A_CONDITIONAL_SUBCOMMAND)
    assert ids(tmp_path) == set()


BITWISE_OR_AROUND_A_LAUNCH = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    let ok = a | command.arg("build").status().unwrap().success() | b;\n'
    "    let _ = ok;\n"
    "}\n"
)


def test_a_bitwise_or_is_not_a_closure_header(tmp_path: pathlib.Path) -> None:
    """A `|` between two operands is an operator, not a parameter list."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", BITWISE_OR_AROUND_A_LAUNCH)
    assert ids(tmp_path) == {"NC-004"}


HELP_ONLY_ARMS_BESIDE_AN_OPTION = (
    "use std::process::Command;\n"
    "fn run(quiet: bool, verbose: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("build");\n'
    '    if quiet { command.arg("--help"); } else { command.arg("-h"); }\n'
    '    if verbose { command.arg("-v"); }\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_help_only_arms_survive_an_option_only_block_beside_them(
    tmp_path: pathlib.Path,
) -> None:
    """Both arms of the choice give help; the `-v` block beside it is not an arm."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELP_ONLY_ARMS_BESIDE_AN_OPTION)
    assert ids(tmp_path) == set()


VALUE_OPTION_BESIDE_A_PAIRED_CHOICE = (
    "use std::process::Command;\n"
    "fn run(color: bool, mode: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if color {\n"
    '        command.arg("--color");\n'
    "    }\n"
    "    if mode {\n"
    '        command.arg("always");\n'
    "    } else {\n"
    '        command.arg("never");\n'
    "    }\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_value_option_beside_a_paired_choice_still_compiles(
    tmp_path: pathlib.Path,
) -> None:
    """`--color` can consume either arm's word, so both arms are read with it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", VALUE_OPTION_BESIDE_A_PAIRED_CHOICE)
    assert ids(tmp_path) == {"NC-004"}


UNREADABLE_WORD_BEFORE_A_SUBCOMMAND = (
    "use std::process::Command;\n"
    "fn run(enabled: bool, flag: &str) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if enabled {\n"
    '        command.args([flag, "build"]);\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_an_unreadable_word_before_a_subcommand_still_compiles(
    tmp_path: pathlib.Path,
) -> None:
    """`flag` may be `--quiet`, so the conditional path still runs `build`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNREADABLE_WORD_BEFORE_A_SUBCOMMAND)
    assert ids(tmp_path) == {"NC-004"}


HELP_BEFORE_A_BUILD_ON_A_CONDITIONAL_PATH = (
    "use std::process::Command;\n"
    "fn run(enabled: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if enabled {\n"
    '        command.args(["help", "build"]);\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_known_help_topic_does_not_compile_on_a_conditional_path(
    tmp_path: pathlib.Path,
) -> None:
    """The subcommand is a known `help`, so `build` is its topic and compiles not."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELP_BEFORE_A_BUILD_ON_A_CONDITIONAL_PATH)
    assert ids(tmp_path) == set()


CONST_IN_THE_ARM_THAT_CALLS = (
    "use std::process::Command;\n"
    "fn run(flag: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    if flag {\n"
    "        const configure: fn(&mut Command) = noop;\n"
    "        configure(&mut command);\n"
    "    } else {\n"
    "        configure(&mut command);\n"
    "    }\n"
    '    command.arg("input.rs");\n'
    "    command.status().unwrap();\n"
    "}\n"
    'fn configure(command: &mut Command) { command.arg("--version"); }\n'
    "fn noop(_command: &mut Command) {}\n"
)


def test_a_const_in_the_arms_block_shadows_the_helper(tmp_path: pathlib.Path) -> None:
    """An item is in scope throughout its block, so that arm calls the constant."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONST_IN_THE_ARM_THAT_CALLS)
    assert ids(tmp_path) == {"NC-004"}


CONST_IN_A_SIBLING_BLOCK = (
    "use std::process::Command;\n"
    "fn run(flag: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    if flag {\n"
    "        configure(&mut command);\n"
    "    } else {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "    { const configure: fn(&mut Command) = noop; }\n"
    '    command.arg("input.rs");\n'
    "    command.status().unwrap();\n"
    "}\n"
    'fn configure(command: &mut Command) { command.arg("--version"); }\n'
    "fn noop(_command: &mut Command) {}\n"
)


def test_a_const_in_a_sibling_block_does_not_shadow_the_helper(
    tmp_path: pathlib.Path,
) -> None:
    """The constant's block opens and closes apart from the calls it does not hold."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONST_IN_A_SIBLING_BLOCK)
    assert ids(tmp_path) == set()


MATCH_ARM_BINDING = (
    "use std::process::Command;\n"
    "fn run(callback: fn(&mut Command)) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    match callback { configure => configure(&mut command) }\n"
    '    command.arg("metadata").status().unwrap();\n'
    "}\n"
    'fn configure(command: &mut Command) { command.arg("build"); }\n'
)


def test_a_match_arm_binding_hides_the_helper(tmp_path: pathlib.Path) -> None:
    """The arm's pattern binds `configure` to the callback, not the free `fn`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", MATCH_ARM_BINDING)
    assert ids(tmp_path) == set()


ELSE_IF_ARM_IS_NOT_THE_ONLY_PATH = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if a { return; }\n"
    '    else if b { command.arg("--help"); }\n'
    '    else { command.arg("build"); }\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_an_else_if_arm_is_not_the_only_path_to_the_launch(
    tmp_path: pathlib.Path,
) -> None:
    """`a` returning leaves `b` or the final `else`, so the help is conditional."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ELSE_IF_ARM_IS_NOT_THE_ONLY_PATH)
    assert ids(tmp_path) == {"NC-004"}


EXPRESSION_CLOSURE_BEFORE_A_LAUNCH = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    '    let noop = |command: &mut Command| command.arg("x");\n'
    '    command.arg("build");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_an_expression_closure_ends_at_its_semicolon(
    tmp_path: pathlib.Path,
) -> None:
    """The closure ends with its expression, so the launch beside it compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", EXPRESSION_CLOSURE_BEFORE_A_LAUNCH)
    assert ids(tmp_path) == {"NC-004"}


CONDITIONAL_HELP_BESIDE_METADATA = (
    "use std::process::Command;\n"
    "fn run(show: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    if show { command.args(["build", "--help"]); }\n'
    '    command.arg("metadata");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_conditional_help_does_not_make_the_metadata_compile(
    tmp_path: pathlib.Path,
) -> None:
    """One path asks for help and the other runs `metadata`; neither compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_HELP_BESIDE_METADATA)
    assert ids(tmp_path) == set()


GUARDED_HELP_BESIDE_A_BUILD = (
    "use std::process::Command;\n"
    "fn run(show: bool, query: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if show {\n"
    '        command.arg("build");\n'
    '        query && command.arg("--help").get_args().next().is_some();\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_guarded_help_flag_does_not_excuse_the_build(
    tmp_path: pathlib.Path,
) -> None:
    """`query` false leaves the build without help, so the command compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GUARDED_HELP_BESIDE_A_BUILD)
    assert ids(tmp_path) == {"NC-004"}


CAPTURING_CLOSURE_DEFERS_ITS_LAUNCH = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    '    let deferred = || command.arg("build").status();\n'
    "    drop(deferred);\n"
    "}\n"
)


def test_a_capturing_closure_defers_its_launch(tmp_path: pathlib.Path) -> None:
    """Building the closure starts no process, so its body is no launch."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CAPTURING_CLOSURE_DEFERS_ITS_LAUNCH)
    assert ids(tmp_path) == set()


CONDITIONAL_SEPARATOR_FORWARDS_HELP = (
    "use std::process::Command;\n"
    "fn run(show: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    if show { command.args(["test", "--", "--help"]); }\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_help_after_a_separator_on_a_conditional_path_still_compiles(
    tmp_path: pathlib.Path,
) -> None:
    """The `--` sends `--help` to the test binary, so the run compiles tests."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_SEPARATOR_FORWARDS_HELP)
    assert ids(tmp_path) == {"NC-004"}


STATIC_MUT_SHADOWS_THE_HELPER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build");\n'
    "}\n"
    "fn run() {\n"
    "    static mut configure: fn(&mut Command) = noop;\n"
    '    let mut command = Command::new("cargo");\n'
    "    unsafe { configure(&mut command); }\n"
    '    command.arg("metadata");\n'
    "    command.status().unwrap();\n"
    "}\n"
    "fn noop(_target: &mut Command) {}\n"
)


def test_a_mutable_static_shadows_the_helper(tmp_path: pathlib.Path) -> None:
    """The static binds `configure` in its block, so the free `fn` is not called."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", STATIC_MUT_SHADOWS_THE_HELPER)
    assert ids(tmp_path) == set()


DEFERRED_PARAMETER_USE_IN_A_HELPER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    let _deferred = || { setup(); target.arg("build"); };\n'
    "}\n"
    "fn probe() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    configure(&mut command);\n"
    '    command.arg("metadata").status().unwrap();\n'
    "}\n"
    "fn setup() {}\n"
)


def test_a_parameter_use_inside_a_deferred_closure_is_not_spliced(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's only `build` is deferred, so the caller runs `metadata`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", DEFERRED_PARAMETER_USE_IN_A_HELPER)
    assert ids(tmp_path) == set()


MATCH_ARM_TARGET_BESIDE_THE_PARAMETER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command, other: Option<&mut Command>) {\n"
    "    match other {\n"
    '        Some(mut target) => { target.arg("build"); }\n'
    "        None => {}\n"
    "    }\n"
    "}\n"
    "fn probe() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    configure(&mut command, None);\n"
    '    command.arg("metadata").status().unwrap();\n'
    "}\n"
)


def test_a_match_arm_target_is_not_the_helpers_parameter(
    tmp_path: pathlib.Path,
) -> None:
    """The arm's `target` is the other command, so its `build` is not spliced."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", MATCH_ARM_TARGET_BESIDE_THE_PARAMETER)
    assert ids(tmp_path) == set()


ARGUMENT_RETURNED_WITH_THE_HELP = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) -> &mut Command {\n"
    '    return target.arg("--help");\n'
    "}\n"
    "fn probe() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    configure(&mut command);\n"
    '    command.arg("build");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_returned_argument_is_not_conditional(tmp_path: pathlib.Path) -> None:
    """The return expression runs before control leaves, so the help is certain."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ARGUMENT_RETURNED_WITH_THE_HELP)
    assert ids(tmp_path) == set()


CLOSURE_AFTER_A_BITWISE_PAIR = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command) {\n"
    "    let _both = a | b;\n"
    '    let deferred = || { command.arg("--version"); };\n'
    "    drop(deferred);\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    configure(&mut command);\n"
    "}\n"
)


def test_a_closure_after_a_bitwise_pair_is_still_a_closure(
    tmp_path: pathlib.Path,
) -> None:
    """The closure ends the helper's read, so its later launch is not spliced."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CLOSURE_AFTER_A_BITWISE_PAIR)
    assert ids(tmp_path) == set()


def test_a_function_pointer_return_does_not_end_the_closure_span() -> None:
    """The arrow inside `fn() -> ()` closes no generic, so the body stays read."""
    source = (
        "let f = |command: &mut Command| -> Result<fn() -> (), ()> "
        '{ command.arg("--version"); Ok(noop) };'
    )
    ((start, stop),) = closure_spans(source)
    assert start < source.index("command.arg") < stop


DESTRUCTURED_LOOP_BINDING = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    for (configure,) in [(noop as fn(&mut Command),)] {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "}\n"
    'fn configure(command: &mut Command) { command.arg("build").status().unwrap(); }\n'
    "fn noop(_command: &mut Command) {}\n"
)


def test_a_destructured_loop_binding_hides_the_helper(tmp_path: pathlib.Path) -> None:
    """The loop binds `configure` to `noop`, so its body never launches cargo."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", DESTRUCTURED_LOOP_BINDING)
    assert ids(tmp_path) == set()


HELPER_CHAIN_THROUGH_A_BLOCK_ARGUMENT = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build").arg({ let flag = "--quiet"; flag }).status().unwrap();\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    configure(&mut command);\n"
    "}\n"
)


def test_a_semicolon_inside_a_helpers_block_argument_keeps_the_chain(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's `;` is inside the block argument, so its launch is read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_CHAIN_THROUGH_A_BLOCK_ARGUMENT)
    assert ids(tmp_path) == {"NC-004"}


EXPIRED_LOCAL_BINDING = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    { let configure = noop; }\n"
    "    configure(&mut command);\n"
    '    command.arg("metadata").status().unwrap();\n'
    "}\n"
    'fn configure(command: &mut Command) { command.arg("build"); }\n'
    "fn noop(_command: &mut Command) {}\n"
)


def test_an_expired_local_binding_does_not_hide_the_helper(
    tmp_path: pathlib.Path,
) -> None:
    """A `let` in a block that has closed binds nothing at a later call."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", EXPIRED_LOCAL_BINDING)
    assert ids(tmp_path) == {"NC-004"}


LATER_MATCH_ARM_CALLS_THE_HELPER = (
    "use std::process::Command;\n"
    "fn run(callback: Option<fn(&mut Command)>) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    match callback {\n"
    "        Some(configure) => { drop(configure); },\n"
    "        None => configure(&mut command),\n"
    "    }\n"
    '    command.arg("metadata").status().unwrap();\n'
    "}\n"
    'fn configure(command: &mut Command) { command.arg("build"); }\n'
)


def test_a_later_match_arm_does_not_inherit_an_earlier_binding(
    tmp_path: pathlib.Path,
) -> None:
    """Only the arm holding the call decides what its name denotes."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", LATER_MATCH_ARM_CALLS_THE_HELPER)
    assert ids(tmp_path) == {"NC-004"}


ASYNC_HELPER = (
    "use std::process::Command;\n"
    "async fn configure(command: &mut Command) {\n"
    '    command.arg("--version");\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new("rustc");\n'
    "    drop(configure(&mut command));\n"
    '    command.arg("input.rs");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_an_async_helper_is_not_spliced_at_the_call(tmp_path: pathlib.Path) -> None:
    """Dropping the future runs nothing, so the helper's `--version` is not given."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ASYNC_HELPER)
    assert ids(tmp_path) == {"NC-004"}


COMMENTED_CONSTRUCTOR = (
    "use std::process::Command;\n"
    "fn run(cmd: &mut Command) {\n"
    '    // let mut cmd = Command::new("PROGRAM");\n'
    '    cmd.arg("build");\n'
    "    cmd.status().unwrap();\n"
    "}\n"
)


@pytest.mark.parametrize("program", ["rustc", "cargo"])
def test_a_commented_constructor_is_not_a_spawn(
    program: str, tmp_path: pathlib.Path
) -> None:
    """A constructor in a comment starts nothing, so it is not a candidate."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    source = COMMENTED_CONSTRUCTOR.replace("PROGRAM", program)
    put(tmp_path, "tests/common/mod.rs", source)
    assert ids(tmp_path) == set()


GROUPED_CONSTRUCTOR_BINDING = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build");\n'
    "}\n"
    "fn run() {\n"
    '    let mut cmd = (Command::new("cargo"));\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_grouped_constructor_binds_the_command_name(
    tmp_path: pathlib.Path,
) -> None:
    """Parentheses around one constructor still bind `cmd` for the helper call."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GROUPED_CONSTRUCTOR_BINDING)
    assert ids(tmp_path) == {"NC-004"}


TUPLE_CONSTRUCTOR_BINDING = (
    "use std::process::Command;\n"
    "trait TupleCommand {\n"
    "    fn arg(&mut self, arg: &str) -> &mut Self;\n"
    "    fn status(&mut self) -> std::io::Result<()>;\n"
    "}\n"
    "impl TupleCommand for (Command, Command) {\n"
    "    fn arg(&mut self, arg: &str) -> &mut Self {\n"
    "        self.0.arg(arg);\n"
    "        self\n"
    "    }\n"
    "    fn status(&mut self) -> std::io::Result<()> {\n"
    "        self.0.status().map(|_| ())\n"
    "    }\n"
    "}\n"
    "fn configure(target: &mut (Command, Command)) {\n"
    '    target.arg("build");\n'
    "}\n"
    "fn run(other: Command) {\n"
    '    let mut cmd = (Command::new("cargo"), other);\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_tuple_binding_does_not_bind_one_command(
    tmp_path: pathlib.Path,
) -> None:
    """Parentheses holding a comma bind a tuple, not the command's name."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", TUPLE_CONSTRUCTOR_BINDING)
    assert ids(tmp_path) == set()


NESTED_GROUPED_CONSTRUCTOR_BINDING = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build");\n'
    "}\n"
    "fn run() {\n"
    '    let mut cmd = ((Command::new("cargo")));\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_nested_grouping_around_one_constructor_still_binds_the_name(
    tmp_path: pathlib.Path,
) -> None:
    """Nested parentheses holding one chain keep the command bound."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", NESTED_GROUPED_CONSTRUCTOR_BINDING)
    assert ids(tmp_path) == {"NC-004"}


NESTED_GROUPED_WITH_GAP = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build");\n'
    "}\n"
    "fn run() {\n"
    '    let mut cmd = ({gap}(Command::new("cargo")) );\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


@pytest.mark.parametrize("gap", [" ", " /* gap */ "])
def test_nested_grouping_separated_by_a_gap_still_binds_the_name(
    gap: str, tmp_path: pathlib.Path
) -> None:
    """Whitespace or a masked comment between nested groups keeps the binding."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", NESTED_GROUPED_WITH_GAP.replace("{gap}", gap))
    assert ids(tmp_path) == {"NC-004"}


NESTED_TUPLE_CONSTRUCTOR_BINDING = TUPLE_CONSTRUCTOR_BINDING.replace(
    '(Command::new("cargo"), other)', '((Command::new("cargo")), other)'
)


def test_a_nested_tuple_binding_does_not_bind_one_command(
    tmp_path: pathlib.Path,
) -> None:
    """A comma at any enclosing grouping level makes the binding a tuple."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", NESTED_TUPLE_CONSTRUCTOR_BINDING)
    assert ids(tmp_path) == set()


SPACED_NESTED_TUPLE_CONSTRUCTOR_BINDING = TUPLE_CONSTRUCTOR_BINDING.replace(
    '(Command::new("cargo"), other)', '( (Command::new("cargo")), other)'
)


def test_a_spaced_nested_tuple_binding_does_not_bind_one_command(
    tmp_path: pathlib.Path,
) -> None:
    """Spaced nested groups holding a comma still make the binding a tuple."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPACED_NESTED_TUPLE_CONSTRUCTOR_BINDING)
    assert ids(tmp_path) == set()
