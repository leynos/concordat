"""Return paths, separators and deferred helper calls."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.nested_cargo_closures import closure_spans
from tests.unit.nested_cargo_nextest_support import (
    RUSTC_TEST,
    ids,
    put,
)

if typ.TYPE_CHECKING:
    import pathlib

STRUCT_PATTERN_COMMA_KEEPS_THE_PARAMETERS = (
    "use std::process::Command;\n"
    "struct Pair { first: u8, command: u8 }\n"
    "fn configure(Pair { first, command: other }: Pair, cmd: &mut Command) {\n"
    '    cmd.arg("build");\n'
    "    cmd.status().unwrap();\n"
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    let pair = Pair { first: 1, command: 2 };\n"
    "    configure(pair, &mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_struct_pattern_comma_does_not_split_the_parameters(
    tmp_path: pathlib.Path,
) -> None:
    """The field comma stays inside the pattern, so `cmd` is the second parameter."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", STRUCT_PATTERN_COMMA_KEEPS_THE_PARAMETERS)
    assert ids(tmp_path) == {"NC-004"}


CONST_BLOCK_COMPARISON = (
    "use std::process::Command;\n"
    "fn configure(cmd: &mut Command) {\n"
    '    cmd.arg("--version");\n'
    "}\n"
    "fn run(\n"
    "    flag: Flag<{ 1 < 2 }>,\n"
    "    (configure,): (fn(&mut Command),),\n"
    ") {\n"
    '    let mut cmd = Command::new("rustc");\n'
    '    cmd.arg("input.rs");\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_comparison_in_a_const_block_does_not_merge_the_parameters(
    tmp_path: pathlib.Path,
) -> None:
    """The `<` is a comparison, so the tuple pattern's binding still shadows."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONST_BLOCK_COMPARISON)
    assert ids(tmp_path) == {"NC-004"}


SIBLING_BUILD_BESIDE_METADATA = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if a {\n"
    '        command.arg("metadata");\n'
    "    }\n"
    "    if b {\n"
    '        command.arg("build");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_conditional_build_beside_metadata_still_compiles(
    tmp_path: pathlib.Path,
) -> None:
    """With `a` false and `b` true the command runs `cargo build`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SIBLING_BUILD_BESIDE_METADATA)
    assert ids(tmp_path) == {"NC-004"}


UNCONDITIONAL_METADATA_BESIDE_BUILD = (
    "use std::process::Command;\n"
    "fn run(b: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("metadata");\n'
    "    if b {\n"
    '        command.arg("build");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_an_unconditional_metadata_beside_a_build_runs_metadata(
    tmp_path: pathlib.Path,
) -> None:
    """`metadata` is the subcommand on every path, so no path builds."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNCONDITIONAL_METADATA_BESIDE_BUILD)
    assert ids(tmp_path) == set()


CONDITIONAL_SEPARATOR_BEFORE_HELP = (
    "use std::process::Command;\n"
    "fn run(forward: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("test");\n'
    '    if forward { command.arg("--"); }\n'
    '    command.arg("--help");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_help_flag_after_a_conditional_separator_still_compiles(
    tmp_path: pathlib.Path,
) -> None:
    """On the path that writes `--`, cargo passes `--help` to the test binary."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_SEPARATOR_BEFORE_HELP)
    assert ids(tmp_path) == {"NC-004"}


CLOSURE_PARAMETER_SCOPE_ENDS_WITH_ITS_STATEMENT = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    let _noop = |command: &mut Command| {};\n"
    '    command.arg("build");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_closure_parameter_shadows_only_its_own_body(tmp_path: pathlib.Path) -> None:
    """`command` denotes the outer binding again once the closure has ended."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(
        tmp_path, "tests/common/mod.rs", CLOSURE_PARAMETER_SCOPE_ENDS_WITH_ITS_STATEMENT
    )
    assert ids(tmp_path) == {"NC-004"}


UNLAUNCHED_RETURN_PATH_IS_NOT_A_RUN = (
    "use std::process::Command;\n"
    "fn probe(skip: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    '    command.arg("input.rs");\n'
    "    if skip { return; }\n"
    '    command.arg("--version");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_returning_path_without_a_launch_is_not_a_run(
    tmp_path: pathlib.Path,
) -> None:
    """The path that returns starts no process, so it asks no probe question."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNLAUNCHED_RETURN_PATH_IS_NOT_A_RUN)
    assert ids(tmp_path) == set()


CONDITIONAL_OPTION_VALUE = (
    "use std::process::Command;\n"
    "fn run(verbose: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("--color");\n'
    '    if verbose { command.arg("never"); }\n'
    '    command.arg("always");\n'
    '    command.arg("build");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_conditional_word_does_not_fill_an_option_value_slot(
    tmp_path: pathlib.Path,
) -> None:
    """With the block skipped, `--color always` takes the value and `build` runs."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_OPTION_VALUE)
    assert ids(tmp_path) == {"NC-004"}


CLOSURE_PARAMETER_AFTER_THE_FIRST = (
    "use std::process::Command;\n"
    "fn probe() {\n"
    '    let mut command = Command::new("rustc");\n'
    '    command.arg("input.rs");\n'
    "    let _noop = |_: (), command: &mut Command| {\n"
    "        command.status().unwrap()\n"
    "    };\n"
    "}\n"
)


def test_a_later_closure_parameter_also_shadows_the_command(
    tmp_path: pathlib.Path,
) -> None:
    """The closure's launch is its own, so the outer command never runs."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CLOSURE_PARAMETER_AFTER_THE_FIRST)
    assert ids(tmp_path) == set()


ENCLOSING_FUNCTION_OWNS_THE_PARAMETERS = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("--help");\n'
    "}\n"
    "fn run(configure: fn(&mut Command)) {\n"
    "    fn unrelated() {}\n"
    '    let mut command = Command::new("cargo");\n'
    "    configure(&mut command);\n"
    '    command.arg("build");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_the_enclosing_function_owns_the_caller_parameters(
    tmp_path: pathlib.Path,
) -> None:
    """`configure` is `run`'s callback, so the call declines the free function."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ENCLOSING_FUNCTION_OWNS_THE_PARAMETERS)
    assert ids(tmp_path) == {"NC-004"}


TUPLE_STRUCT_PATTERN_BINDS_THE_HELPER = (
    "use std::process::Command;\n"
    "struct Hook(fn(&mut Command));\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("--help");\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    let hook = Hook(noop);\n"
    "    let Hook(configure) = hook;\n"
    "    configure(&mut command);\n"
    '    command.arg("build");\n'
    "    command.status().unwrap();\n"
    "}\n"
    "fn noop(_command: &mut Command) {}\n"
)


def test_a_tuple_struct_pattern_binds_the_helper_name(tmp_path: pathlib.Path) -> None:
    """`configure` is the callback the pattern bound, not the free function."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", TUPLE_STRUCT_PATTERN_BINDS_THE_HELPER)
    assert ids(tmp_path) == {"NC-004"}


CALLER_COMPILE_AFTER_A_BLOCK_LEVEL_RETURN = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command, skip: bool) {\n"
    "    if skip {\n"
    "        return;\n"
    "    }\n"
    '    command.arg("--version");\n'
    "    command.status().unwrap();\n"
    "}\n"
    "fn run(skip: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    configure(&mut command, skip);\n"
    '    command.arg("input.rs");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_the_callers_compile_after_a_block_level_return_is_read(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's probe does not excuse the caller's compiling launch."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CALLER_COMPILE_AFTER_A_BLOCK_LEVEL_RETURN)
    assert ids(tmp_path) == {"NC-004"}


SURVIVING_ARM_OF_A_RETURN = (
    "use std::process::Command;\n"
    "fn probe(skip: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    '    if skip { return; } else { command.arg("--version"); }\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_the_surviving_arm_of_a_return_is_the_only_path_to_the_launch(
    tmp_path: pathlib.Path,
) -> None:
    """The path that skipped the return is the only one that launches."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SURVIVING_ARM_OF_A_RETURN)
    assert ids(tmp_path) == set()


CLOSURE_PARAMETER_BESIDE_A_LAUNCH = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    '    let _ = (|command: &mut Command| {}, command.arg("build").status());\n'
    "}\n"
)


def test_a_closure_parameter_does_not_hide_a_launch_beside_it(
    tmp_path: pathlib.Path,
) -> None:
    """The tuple's second element is the outer command, not the closure's."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CLOSURE_PARAMETER_BESIDE_A_LAUNCH)
    assert ids(tmp_path) == {"NC-004"}


SEPARATOR_ON_ONE_PATH_BESIDE_A_PAIRED_HELP = (
    "use std::process::Command;\n"
    "fn run(forward: bool, alpha: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("test");\n'
    '    if forward { command.arg("--"); }\n'
    "    if alpha {\n"
    '        command.arg("--help");\n'
    '        command.arg("alpha");\n'
    "    } else {\n"
    '        command.arg("--help");\n'
    '        command.arg("beta");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_separator_on_one_path_survives_the_paired_help(
    tmp_path: pathlib.Path,
) -> None:
    """With `--` written, cargo passes `--help` to the test binary and compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SEPARATOR_ON_ONE_PATH_BESIDE_A_PAIRED_HELP)
    assert ids(tmp_path) == {"NC-004"}


TWO_CONDITIONAL_WORDS_BEFORE_A_TOPIC = (
    "use std::process::Command;\n"
    "fn run(search: bool, install: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    if search { command.arg("search"); }\n'
    '    if install { command.arg("install"); }\n'
    '    command.arg("ripgrep");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_each_conditional_word_can_be_the_subcommand(tmp_path: pathlib.Path) -> None:
    """With `search` skipped, `install` is the subcommand and compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", TWO_CONDITIONAL_WORDS_BEFORE_A_TOPIC)
    assert ids(tmp_path) == {"NC-004"}


SEMICOLON_INSIDE_A_BLOCK_ARGUMENT = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    command\n"
    '        .arg("build")\n'
    "        .arg({\n"
    '            let flag = "--quiet";\n'
    "            flag\n"
    "        })\n"
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_semicolon_inside_a_block_argument_does_not_end_the_chain(
    tmp_path: pathlib.Path,
) -> None:
    """The block's own `;` is not a statement boundary, so the launch is read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SEMICOLON_INSIDE_A_BLOCK_ARGUMENT)
    assert ids(tmp_path) == {"NC-004"}


CONST_DECLARED_AFTER_THE_CALL = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("rustc");\n'
    "    configure(&mut command);\n"
    '    command.arg("input.rs");\n'
    "    command.status().unwrap();\n"
    "    const configure: fn(&mut Command) = noop;\n"
    "}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("--version");\n'
    "}\n"
    "fn noop(_command: &mut Command) {}\n"
)


def test_a_const_declared_later_in_the_block_shadows_the_helper(
    tmp_path: pathlib.Path,
) -> None:
    """A block item is in scope throughout its block, before its declaration."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONST_DECLARED_AFTER_THE_CALL)
    assert ids(tmp_path) == {"NC-004"}


DEFERRED_CLOSURE_HANDOFF = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut command = Command::new("rustc");\n'
    "    let deferred = |_: ()| configure(&mut command);\n"
    "    drop(deferred);\n"
    '    command.arg("input.rs");\n'
    "    command.status().unwrap();\n"
    "}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("--version");\n'
    "}\n"
)


def test_a_helper_called_only_inside_a_closure_is_not_spliced(
    tmp_path: pathlib.Path,
) -> None:
    """A closure body runs only when the closure is called, so it adds nothing."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", DEFERRED_CLOSURE_HANDOFF)
    assert ids(tmp_path) == {"NC-004"}


@pytest.mark.parametrize(
    "arguments",
    [
        '.args(["--print", "crate-name"]).arg("fixture.rs")',
        '.arg("--print=crate-name").arg("fixture.rs")',
    ],
)
def test_a_crate_name_print_is_a_probe(arguments: str, tmp_path: pathlib.Path) -> None:
    """`--print crate-name` prints the name and exits without compiling."""
    source = RUSTC_TEST.replace('.arg("fixture.rs")', arguments)
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", source)
    assert ids(tmp_path) == set()


ARGUMENT_AFTER_A_LEADING_BRACE = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    '    if a { setup(); } command.arg("--version");\n'
    "    if b {\n"
    '        command.arg("input.rs");\n'
    "        command.status().unwrap();\n"
    "    } else {\n"
    '        command.arg("other.rs");\n'
    "        command.status().unwrap();\n"
    "    }\n"
    "}\n"
    "fn setup() {}\n"
)


def test_an_argument_after_a_leading_brace_is_on_every_path(
    tmp_path: pathlib.Path,
) -> None:
    """`} command.arg(..)` closes a block, so its argument is not conditional."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ARGUMENT_AFTER_A_LEADING_BRACE)
    assert ids(tmp_path) == set()


def test_a_closure_return_type_does_not_end_its_span() -> None:
    """A `-> Result<(), ()>` body is part of the closure, commas and all."""
    source = (
        "let f = |command: &mut Command| -> Result<(), ()> "
        '{ command.arg("--version"); Ok(()) };'
    )
    ((start, stop),) = closure_spans(source)
    assert start < source.index("command.arg") < stop
