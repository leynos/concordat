"""Imports, conditional branches, probes and match arms."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.nested_cargo_shadows import file_index
from tests.unit.nested_cargo_nextest_support import (
    BUILD_TEST,
    grouped_config,
    ids,
    put,
)

if typ.TYPE_CHECKING:
    import pathlib

GLOB_IMPORTED_HELPER = (
    "use support::*;\n"
    "use std::process::Command;\n"
    "fn compile() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    '    command.arg("input.rs");\n'
    "    configure(&mut command);\n"
    "    command.status().unwrap();\n}\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("--version");\n'
    "}\n"
)


def test_a_glob_import_hides_the_helper(tmp_path: pathlib.Path) -> None:
    """`use support::*` could bring another `configure` in, so none is read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GLOB_IMPORTED_HELPER)
    assert ids(tmp_path) == {"NC-004"}


ARGUMENT_AFTER_A_CLOSED_BLOCK = (
    "use std::process::Command;\n"
    "fn build_when_not_help(help: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if help {\n"
    '        command.arg("--help");\n'
    "        command.status().unwrap();\n"
    "    }\n"
    '    command.arg("build");\n'
    "    command.status().unwrap();\n}\n"
)


def test_an_argument_after_a_closed_block_is_read(tmp_path: pathlib.Path) -> None:
    """The `build` follows the block, so it begins the next run."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ARGUMENT_AFTER_A_CLOSED_BLOCK)
    assert ids(tmp_path) == {"NC-004"}


CONDITIONAL_HELP_FLAG = (
    "use std::process::Command;\n"
    "fn build_unless_help(help: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("build");\n'
    "    if help {\n"
    '        command.arg("--help");\n'
    "    }\n"
    "    command.status().unwrap();\n}\n"
)


def test_a_conditional_help_flag_does_not_excuse_a_build(
    tmp_path: pathlib.Path,
) -> None:
    """`build` is given on every path; the `--help` only on one."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_HELP_FLAG)
    assert ids(tmp_path) == {"NC-004"}


ASSIGNED_IN_A_BLOCK = (
    "use std::process::Command;\n"
    "fn git_command() -> Command {\n"
    '    Command::new("git")\n'
    "}\n"
    "fn build_after_assignment() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    {\n"
    "        command = git_command();\n"
    "    }\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_an_assignment_inside_a_block_also_moves_the_name(
    tmp_path: pathlib.Path,
) -> None:
    """The block may have run, so `command` is no longer certainly the cargo one."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ASSIGNED_IN_A_BLOCK)
    assert ids(tmp_path) == set()


PROBE_SHARED_BEFORE_A_BRANCH = (
    "use std::process::Command;\n"
    "fn probe_either_way(probe: bool) {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    '    command.arg("--version");\n'
    "    if probe {\n"
    "        command.status().unwrap();\n"
    "    } else {\n"
    "        command.status().unwrap();\n"
    "    }\n"
    "}\n"
)


def test_an_else_arm_keeps_the_arguments_given_before_the_branch(
    tmp_path: pathlib.Path,
) -> None:
    """`--version` is on every path, so the `else` run asks a question too."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PROBE_SHARED_BEFORE_A_BRANCH)
    assert ids(tmp_path) == set()


FIELD_INITIALIZER_RECEIVER = (
    "use std::process::Command;\n"
    "fn build_in_a_struct_literal() {\n"
    '    let mut command = Command::new("cargo");\n'
    '    let _ = Settings { status: command.arg("build").status() };\n'
    "}\n"
)


def test_a_field_initializer_receiver_is_still_the_binding(
    tmp_path: pathlib.Path,
) -> None:
    """A single colon initializes a field; the value is still the command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", FIELD_INITIALIZER_RECEIVER)
    assert ids(tmp_path) == {"NC-004"}


NAMESPACE_CALL_NAMED_LIKE_THE_BINDING = (
    "use std::process::Command;\n"
    "fn build_around_a_namespace_call() {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("--verbose")\n'
    '        .env("V", command::factory().output())\n'
    '        .arg("build")\n'
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_namespace_call_named_like_the_binding_is_not_its_launch(
    tmp_path: pathlib.Path,
) -> None:
    """`command::factory()` starts at a path root, so its launch is not ours."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", NAMESPACE_CALL_NAMED_LIKE_THE_BINDING)
    assert ids(tmp_path) == {"NC-004"}


UNREADABLE_WORD_INSIDE_A_PRINT_QUERY = (
    "use std::process::Command;\n"
    "fn print_a_kind(print_kind: &str) {\n"
    '    Command::new("rustc")\n'
    '        .args(["--print", print_kind, "cfg"])\n'
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_word_between_the_two_halves_of_a_print_query_breaks_the_query(
    tmp_path: pathlib.Path,
) -> None:
    """The unseen word may be `link-args`, so `cfg` is not certainly its answer."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNREADABLE_WORD_INSIDE_A_PRINT_QUERY)
    assert ids(tmp_path) == {"NC-004"}


DESTRUCTURED_HELPER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build");\n'
    "}\n"
    "fn noop(_: &mut Command) {}\n"
    "fn read_help() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    let (configure,) = (noop as fn(&mut Command),);\n"
    "    configure(&mut command);\n"
    '    command.arg("help").status().unwrap();\n'
    "}\n"
)


def test_a_destructured_binding_hides_the_helper(tmp_path: pathlib.Path) -> None:
    """The local `configure` is a destructured value, not the module's `fn`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", DESTRUCTURED_HELPER)
    assert ids(tmp_path) == set()


CONDITIONAL_HELP_BEFORE_A_BUILD = (
    "use std::process::Command;\n"
    "fn build_after_a_conditional_help(debug: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if debug {\n"
    '        command.arg("help");\n'
    "    }\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_conditional_subcommand_does_not_stop_the_build_being_read(
    tmp_path: pathlib.Path,
) -> None:
    """`build` is the subcommand on every path; the `help` is on one."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_HELP_BEFORE_A_BUILD)
    assert ids(tmp_path) == {"NC-004"}


PROBE_INSIDE_ITS_LAUNCHING_BRANCH = (
    "use std::process::Command;\n"
    "fn probe_in_a_branch(only_version: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    if only_version {\n"
    '        command.arg("--version").status().unwrap();\n'
    "    }\n"
    "}\n"
)


def test_a_probe_flag_inside_its_launching_branch_is_a_probe(
    tmp_path: pathlib.Path,
) -> None:
    """The flag and the launch share a branch, so every run asks a question."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PROBE_INSIDE_ITS_LAUNCHING_BRANCH)
    assert ids(tmp_path) == set()


PROBE_IN_BOTH_ARMS = (
    "use std::process::Command;\n"
    "fn probe_either_branch(only_version: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    if only_version {\n"
    '        command.arg("--version").status().unwrap();\n'
    "    } else {\n"
    '        command.arg("--version").status().unwrap();\n'
    "    }\n"
    "}\n"
)


def test_a_probe_flag_in_both_arms_is_a_probe(tmp_path: pathlib.Path) -> None:
    """Neither arm compiles, so the command never compiles on any path."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PROBE_IN_BOTH_ARMS)
    assert ids(tmp_path) == set()


LAUNCH_IN_A_SIBLING_BLOCK = (
    "use std::process::Command;\n"
    "fn build_on_the_other_path(probe: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    if probe { command.arg("--version").status().unwrap(); return; }\n'
    '    if !probe { command.arg("build").status().unwrap(); }\n'
    "}\n"
)


def test_a_launch_in_a_sibling_block_is_another_run(tmp_path: pathlib.Path) -> None:
    """A closed block that sits beside the launch is not the same path."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", LAUNCH_IN_A_SIBLING_BLOCK)
    assert ids(tmp_path) == {"NC-004"}


SPACED_ARGUMENT_CALL = (
    "use std::process::Command;\n"
    "fn build_with_a_spaced_call() {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command . arg("build") . status().unwrap();\n'
    "}\n"
)


def test_an_argument_call_may_be_spaced_after_its_dot(
    tmp_path: pathlib.Path,
) -> None:
    """`command . arg(..)` is the same call as `command.arg(..)`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPACED_ARGUMENT_CALL)
    assert ids(tmp_path) == {"NC-004"}


LINK_ARGS_ON_ONE_PATH = (
    "use std::process::Command;\n"
    "fn print_with_a_branch(link: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    '    command.arg("--print");\n'
    "    if link {\n"
    '        command.arg("link-args");\n'
    "    }\n"
    '    command.arg("cfg").status().unwrap();\n'
    "}\n"
)


def test_a_conditional_word_between_the_print_halves_breaks_the_query(
    tmp_path: pathlib.Path,
) -> None:
    """On the path that runs the block the query is `link-args`, not `cfg`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", LINK_ARGS_ON_ONE_PATH)
    assert ids(tmp_path) == {"NC-004"}


PROBES_IN_BOTH_ARMS_BEFORE_A_LAUNCH = (
    "use std::process::Command;\n"
    "fn probe_both_ways(choice: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    if choice {\n"
    '        command.arg("-vV");\n'
    "    } else {\n"
    '        command.arg("-V");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_probe_in_every_arm_probes_the_shared_launch(
    tmp_path: pathlib.Path,
) -> None:
    """Neither arm reaches the launch without a version flag."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PROBES_IN_BOTH_ARMS_BEFORE_A_LAUNCH)
    assert ids(tmp_path) == set()


TUPLE_WITH_ANOTHER_RECEIVER = (
    "use std::process::Command;\n"
    "fn build_in_a_tuple(other: &mut Command) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    let _ = (other.get_program(), command.arg("build").status());\n'
    "}\n"
)


def test_another_receiver_does_not_hide_the_command_in_the_statement(
    tmp_path: pathlib.Path,
) -> None:
    """The second tuple element still runs, however the statement starts."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", TUPLE_WITH_ANOTHER_RECEIVER)
    assert ids(tmp_path) == {"NC-004"}


FIELD_ASSIGNMENT_BEFORE_A_BUILD = (
    "use std::process::Command;\n"
    "struct Holder {\n"
    "    command: Command,\n"
    "}\n"
    "fn build_after_a_field_assignment(holder: &mut Holder, replacement: Command) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    holder . command = replacement;\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_field_assignment_does_not_move_the_binding(
    tmp_path: pathlib.Path,
) -> None:
    """`holder . command = ..` moves the field, however it is spaced."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", FIELD_ASSIGNMENT_BEFORE_A_BUILD)
    assert ids(tmp_path) == {"NC-004"}


MODE_BEFORE_A_BUILD = (
    "use std::process::Command;\n"
    "fn build_after_a_mode(mode: &str) {\n"
    '    Command::new("cargo")\n'
    '        .args([mode, "build"])\n'
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_compiling_word_after_an_unreadable_one_is_still_read(
    tmp_path: pathlib.Path,
) -> None:
    """`mode` may be an option, so `build` is still the subcommand."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", MODE_BEFORE_A_BUILD)
    assert ids(tmp_path) == {"NC-004"}


REF_SHADOWED_HELPER = (
    "use std::process::Command;\n"
    "type Configurer = fn(&mut Command);\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build");\n'
    "}\n"
    "fn read_help(callback: Configurer) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    let ref configure = callback;\n"
    "    configure(&mut command);\n"
    '    command.arg("help").status().unwrap();\n'
    "}\n"
)


def test_a_ref_binding_hides_the_helper(tmp_path: pathlib.Path) -> None:
    """`let ref configure = ..` binds the name to the callback, not the `fn`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", REF_SHADOWED_HELPER)
    assert ids(tmp_path) == set()


UNSAFE_FUNCTION_AFTER_A_COMMAND = (
    "use std::process::Command;\n"
    "fn construct() {\n"
    '    let mut command = Command::new("cargo");\n'
    "}\n"
    "unsafe fn later(command: &mut Command) {\n"
    '    command.arg("build");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_an_unsafe_function_ends_the_command_window(tmp_path: pathlib.Path) -> None:
    """The next function item is another scope, however it is qualified.

    The second function launches the command its own parameter names, so a
    window that ran past the item would take that launch for the first
    command's and report it as compiling.
    """
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNSAFE_FUNCTION_AFTER_A_COMMAND)
    assert ids(tmp_path) == set()


REF_REBOUND_AFTER_A_RUN = (
    "use std::process::Command;\n"
    "fn run(fast: bool, mut other: &mut Command) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if fast {\n"
    '        command.arg("--version").status().unwrap();\n'
    "    }\n"
    "    let ref mut command: &mut &mut Command = other;\n"
    '    command.arg("test").status().unwrap();\n'
    "}\n"
)


def test_a_ref_rebinding_ends_the_argument_read(tmp_path: pathlib.Path) -> None:
    """`let ref mut command = ..` makes the later launch another value's run."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", REF_REBOUND_AFTER_A_RUN)
    assert ids(tmp_path) == set()


SAME_LINE_FUNCTION_AFTER_A_COMMAND = (
    "use std::process::Command;\n"
    'fn construct() { let mut command = Command::new("cargo"); } '
    'fn later(command: &mut Command) { command.arg("build").status(); }\n'
)


def test_a_function_may_begin_on_the_same_line_as_the_last(
    tmp_path: pathlib.Path,
) -> None:
    """A `fn` item ends the window even when the previous one closed on its line."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SAME_LINE_FUNCTION_AFTER_A_COMMAND)
    assert ids(tmp_path) == set()


def test_the_file_index_sees_a_function_that_shares_a_line() -> None:
    """Two items written on one line are two boundaries, not one."""
    masked = (
        'fn first() { let mut command = Command::new("cargo"); } '
        'fn later(command: &mut Command) { command.arg("build"); }'
    )
    index = file_index(masked)
    assert len(index.boundaries) == 2
    assert masked[index.boundaries[1] :].startswith("fn later")


CONDITION_ARGUMENTS_ARE_ON_EVERY_PATH = (
    "use std::process::Command;\n"
    "fn probe() {\n"
    '    let mut command = Command::new("rustc");\n'
    '    if command.arg("--version").get_args().next().is_some() {\n'
    '        command.arg("input.rs").status().unwrap();\n'
    "    } else {\n"
    '        command.arg("input.rs").status().unwrap();\n'
    "    }\n"
    "}\n"
)


def test_a_condition_gives_its_arguments_to_every_run(tmp_path: pathlib.Path) -> None:
    """The `--version` added by the condition runs before either arm."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITION_ARGUMENTS_ARE_ON_EVERY_PATH)
    assert ids(tmp_path) == set()


INLINE_ARMS_WITH_A_PROBE = (
    "use std::process::Command;\n"
    "fn probe(choice: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    '    let _ = if choice { command.arg("-V") } else { command.arg("-vV") };\n'
    '    command.arg("input.rs").status().unwrap();\n'
    "}\n"
)


def test_an_inline_choice_pairs_its_arms(tmp_path: pathlib.Path) -> None:
    """Both arms of `let _ = if c { .. } else { .. }` cover the shared launch."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", INLINE_ARMS_WITH_A_PROBE)
    assert ids(tmp_path) == set()


GUARDED_PROBE_IN_ONE_ARM = (
    "use std::process::Command;\n"
    "fn probe(query: bool, choice: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    if choice {\n"
    '        query && command.arg("-V").get_args().next().is_some();\n'
    "    } else {\n"
    '        command.arg("-vV");\n'
    "    }\n"
    '    command.arg("input.rs").status().unwrap();\n'
    "}\n"
)


def test_a_probe_behind_a_short_circuit_does_not_cover_its_arm(
    tmp_path: pathlib.Path,
) -> None:
    """`query && ..` may skip the `-V`, so the if arm is not a probe."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GUARDED_PROBE_IN_ONE_ARM)
    assert ids(tmp_path) == {"NC-004"}


SUBCOMMAND_IN_EACH_ARM = (
    "use std::process::Command;\n"
    "fn run(choice: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if choice {\n"
    '        command.arg("metadata");\n'
    "    } else {\n"
    '        command.arg("build");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_each_arm_is_read_for_its_own_subcommand(tmp_path: pathlib.Path) -> None:
    """`metadata` in the if arm does not hide the `build` in the else arm."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SUBCOMMAND_IN_EACH_ARM)
    assert ids(tmp_path) == {"NC-004"}


COMMAND_NAMED_PARAMETER = (
    "use std::process::Command;\n"
    "fn probe(Command: &mut Command) {\n"
    '    let mut command = Command::new("rustc");\n'
    '    command.env("P", Command.arg("--version").get_program());\n'
    '    command.arg("input.rs").status().unwrap();\n'
    "}\n"
)


def test_a_bare_command_root_is_not_the_constructor(tmp_path: pathlib.Path) -> None:
    """`Command.arg(..)` names the parameter, not the command being built."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", COMMAND_NAMED_PARAMETER)
    assert ids(tmp_path) == {"NC-004"}


HELPER_THAT_NAMES_THE_CALLER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command, cmd: &mut Command) {\n"
    '    target.env("P", cmd.arg("--version").get_program());\n'
    "}\n"
    "fn probe(other: &mut Command) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    configure(&mut cmd, other);\n"
    '    cmd.arg("input.rs").status().unwrap();\n'
    "}\n"
)


def test_a_helper_that_names_the_caller_is_not_spliced(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's own `cmd` would read as the caller's after the splice."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_THAT_NAMES_THE_CALLER)
    assert ids(tmp_path) == {"NC-004"}


INNER_ELSE_AFTER_A_RUN = (
    "use std::process::Command;\n"
    "fn probe(ok: bool, inner: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    if ok {\n"
    '        command.arg("--version").status().unwrap();\n'
    "        if inner {\n"
    '            command.arg("-Zunstable");\n'
    "        } else {\n"
    '            command.arg("-Zother");\n'
    '            command.arg("input.rs").status().unwrap();\n'
    "        }\n"
    "    }\n"
    "}\n"
)


def test_an_else_inside_the_launched_block_is_not_another_run(
    tmp_path: pathlib.Path,
) -> None:
    """The inner `else` closes a block the launch is not in, so it is a reuse."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", INNER_ELSE_AFTER_A_RUN)
    assert ids(tmp_path) == set()


GROUPED_GLOB_IMPORT = (
    "use std::process::Command;\n"
    "use support::{*};\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("--version");\n'
    "}\n"
    "fn probe() {\n"
    '    let mut command = Command::new("rustc");\n'
    "    configure(&mut command);\n"
    '    command.arg("input.rs").status().unwrap();\n'
    "}\n"
)


def test_a_grouped_glob_is_still_a_glob(tmp_path: pathlib.Path) -> None:
    """`use support::{*}` binds names without spelling them, like `use x::*`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GROUPED_GLOB_IMPORT)
    assert ids(tmp_path) == {"NC-004"}


HELP_IN_EVERY_ARM = (
    "use std::process::Command;\n"
    "fn run(choice: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("build");\n'
    "    if choice {\n"
    '        command.arg("-h");\n'
    "    } else {\n"
    '        command.arg("--help");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_help_given_in_every_arm_compiles_nothing(tmp_path: pathlib.Path) -> None:
    """Whichever arm runs, cargo prints help instead of building."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELP_IN_EVERY_ARM)
    assert ids(tmp_path) == set()


@pytest.mark.parametrize(
    "filter_expression",
    [
        "not(binary(ui))",
        "!binary(ui)",
        "not (test(/^compiles($|::)/))",
        "!test(compiles)",
        "not(binary(ui)) | binary(other)",
        "!(binary(other) | binary(ui))",
        "not(binary(other) | binary(ui))",
        "!(test(/foo[)]/) | binary(ui))",
        "all() - binary(ui)",
        "all() - (binary(ui) | binary(other))",
    ],
)
def test_a_negated_predicate_does_not_name_the_spawner(
    tmp_path: pathlib.Path, filter_expression: str
) -> None:
    """A filter that excludes `ui` does not place it in the serial group."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", BUILD_TEST)
    put(tmp_path, ".config/nextest.toml", grouped_config(filter_expression))
    assert ids(tmp_path) == {"NC-005"}
