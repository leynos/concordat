"""Reading a bound command passed on to a helper function."""

from __future__ import annotations

import typing as typ

import pytest

from tests.unit.nested_cargo_nextest_support import (
    HANDED_ON,
    HANDED_ON_QUERY,
    ids,
    put,
)

if typ.TYPE_CHECKING:
    import pathlib


def test_a_bound_command_handed_to_a_helper_is_read_with_the_helper(
    tmp_path: pathlib.Path,
) -> None:
    """The callee that adds `build` still makes the spawn compiler work."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HANDED_ON)
    assert ids(tmp_path) == {"NC-004"}


def test_a_bound_command_handed_to_a_query_helper_is_not_compiler_work(
    tmp_path: pathlib.Path,
) -> None:
    """The same shape with `metadata` compiles nothing."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HANDED_ON_QUERY)
    assert ids(tmp_path) == set()


HANDED_ON_WRAPPED = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_build_request(\n        &mut command,\n    );\n}\n"
    "fn add_build_request(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n}\n'
)


def test_a_helper_call_that_spans_lines_is_still_read_with_the_helper(
    tmp_path: pathlib.Path,
) -> None:
    """A wrapped call with a trailing comma still hands on the bound command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HANDED_ON_WRAPPED)
    assert ids(tmp_path) == {"NC-004"}


DUPLICATE_HELPER = (
    "use std::process::Command;\n"
    "mod b {\n"
    "    use super::Command;\n"
    "    pub fn add_build(command: &mut Command) {\n"
    '        command.arg("build").status().unwrap();\n'
    "    }\n}\n"
    "mod a {\n"
    "    use super::Command;\n"
    "    fn add_build(command: &mut Command) {\n"
    '        command.arg("metadata").output().unwrap();\n'
    "    }\n"
    "    #[test]\n"
    "    fn reads() {\n"
    '        let mut command = Command::new(env!("CARGO"));\n'
    "        add_build(&mut command);\n"
    "        command.status().unwrap();\n"
    "    }\n}\n"
)


def test_a_helper_name_defined_twice_is_not_read_from_another_module(
    tmp_path: pathlib.Path,
) -> None:
    """A duplicated helper name declines rather than borrowing the other body."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", DUPLICATE_HELPER)
    assert ids(tmp_path) == set()


RECEIVER_BLIND_GIT = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_metadata_request(&mut command);\n}\n"
    "fn add_metadata_request(command: &mut Command) {\n"
    '    Command::new("git").arg("build").status().unwrap();\n'
    '    command.arg("metadata").output().unwrap();\n}\n'
)


def test_an_unrelated_command_in_a_helper_is_not_the_bound_command(
    tmp_path: pathlib.Path,
) -> None:
    """A git command that also takes `build` is not the cargo command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", RECEIVER_BLIND_GIT)
    assert ids(tmp_path) == set()


SECOND_COMMAND_PARAMETER = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut other = Command::new("git");\n'
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add(&mut other, &mut command);\n}\n"
    "fn add(first: &mut Command, second: &mut Command) {\n"
    '    first.arg("build").status().unwrap();\n'
    '    second.arg("metadata").output().unwrap();\n}\n'
)


def test_a_helper_argument_is_read_from_the_parameter_at_the_bound_position(
    tmp_path: pathlib.Path,
) -> None:
    """A second command parameter's `build` is not the bound command's argument."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SECOND_COMMAND_PARAMETER)
    assert ids(tmp_path) == set()


RENAMED_HELPER_PARAMETER = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut cmd = Command::new(env!("CARGO"));\n'
    "    add_build(&mut cmd);\n}\n"
    "fn add_build(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n}\n'
)


def test_a_helper_parameter_named_differently_still_reads_its_arguments(
    tmp_path: pathlib.Path,
) -> None:
    """The formal parameter name, not the caller's binding, selects statements."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", RENAMED_HELPER_PARAMETER)
    assert ids(tmp_path) == {"NC-004"}


PROBE_AFTER_LAUNCH = (
    "use std::process::Command;\n"
    "fn compile_then_probe() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    add_build(&mut command);\n}\n"
    "fn add_build(command: &mut Command) {\n"
    '    command.arg("input.rs").status().unwrap();\n'
    '    command.arg("--version").status().unwrap();\n}\n'
)


def test_a_probe_after_a_helper_launch_does_not_hide_the_compile(
    tmp_path: pathlib.Path,
) -> None:
    """A version probe in a later helper statement is not the first launch."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PROBE_AFTER_LAUNCH)
    assert ids(tmp_path) == {"NC-004"}


CONDITIONAL_PROBE = (
    "use std::process::Command;\n"
    "fn compile_after_check() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    add_build(&mut command, false);\n}\n"
    "fn add_build(command: &mut Command, query: bool) {\n"
    "    if query {\n"
    '        command.arg("--version");\n'
    "    }\n"
    '    command.arg("input.rs").status().unwrap();\n}\n'
)


def test_a_probe_inside_a_helper_branch_does_not_hide_the_compile(
    tmp_path: pathlib.Path,
) -> None:
    """A flag added under an `if` is not an unconditional probe."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_PROBE)
    assert ids(tmp_path) == {"NC-004"}


LAUNCH_AFTER_BLOCK = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_build(&mut command);\n}\n"
    "fn add_build(command: &mut Command) {\n"
    "    if true {\n"
    "        let marker = ();\n"
    "    }\n"
    '    command.arg("build").status().unwrap();\n}\n'
)


def test_a_launch_after_a_helper_block_is_not_lost(
    tmp_path: pathlib.Path,
) -> None:
    """A statement that follows a closing brace still adds `build`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", LAUNCH_AFTER_BLOCK)
    assert ids(tmp_path) == {"NC-004"}


SHADOWED_PARAMETER = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_metadata(&mut command);\n}\n"
    "fn add_metadata(command: &mut Command) {\n"
    '    command.arg("metadata").output().unwrap();\n'
    "    let mut command = clone_command();\n"
    '    command.arg("build").status().unwrap();\n}\n'
)


def test_a_local_declaration_that_shadows_the_parameter_is_not_the_command(
    tmp_path: pathlib.Path,
) -> None:
    """A `build` added after the parameter is rebound belongs to the new value."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SHADOWED_PARAMETER)
    assert ids(tmp_path) == set()


GENERIC_ARROW_PARAMETERS = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut git = Command::new("git");\n'
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add(noop, &mut git, &mut command);\n}\n"
    "fn add(hook: Result<fn() -> (), ()>, first: &mut Command, "
    "second: &mut Command) {\n"
    '    first.arg("metadata").output().unwrap();\n'
    '    second.arg("build").status().unwrap();\n'
    "    let _ = hook;\n}\n"
)


def test_a_comma_after_a_function_pointer_return_keeps_parameter_positions(
    tmp_path: pathlib.Path,
) -> None:
    """The arrow's `>` does not close `Result`, so `second` runs the build."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GENERIC_ARROW_PARAMETERS)
    assert ids(tmp_path) == {"NC-004"}


GENERIC_ARROW_SIGNATURE = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add(&mut command, noop);\n}\n"
    "fn add<F: Fn() -> ()>(command: &mut Command, hook: F) {\n"
    '    command.arg("build").status().unwrap();\n'
    "    let _ = hook;\n}\n"
)


def test_a_generic_return_arrow_does_not_hide_the_parameter_list(
    tmp_path: pathlib.Path,
) -> None:
    """The `()` of `Fn() -> ()` is a return type, not the parameter list."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GENERIC_ARROW_SIGNATURE)
    assert ids(tmp_path) == {"NC-004"}


HELPER_PROBE_BEFORE_LAUNCH = (
    "use std::process::Command;\n"
    "fn probe_then_compile() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    add_version(&mut command);\n"
    '    command.arg("input.rs").status().unwrap();\n}\n'
    "fn add_version(command: &mut Command) {\n"
    '    command.arg("--version");\n}\n'
)


def test_a_helper_probe_is_applied_before_the_caller_launch(
    tmp_path: pathlib.Path,
) -> None:
    """A version flag added by the helper is still the command's argument."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_PROBE_BEFORE_LAUNCH)
    assert ids(tmp_path) == set()


HELPER_COMPILE_BEFORE_CALLER_PROBE = (
    "use std::process::Command;\n"
    "fn compile_then_probe() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    add_input(&mut command);\n"
    '    command.arg("--version").status().unwrap();\n}\n'
    "fn add_input(command: &mut Command) {\n"
    '    command.arg("input.rs").status().unwrap();\n}\n'
)


def test_a_helper_launch_still_ends_arguments_before_a_later_probe(
    tmp_path: pathlib.Path,
) -> None:
    """The caller's probe follows the helper's launch, so it does not hide it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_COMPILE_BEFORE_CALLER_PROBE)
    assert ids(tmp_path) == {"NC-004"}


SHADOWED_CALLEE = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    let configure = |cmd: &mut Command| { cmd.arg("metadata"); };\n'
    "    configure(&mut command);\n"
    "    command.status().unwrap();\n}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n}\n'
)


def test_a_closure_that_shadows_the_helper_name_is_not_the_free_function(
    tmp_path: pathlib.Path,
) -> None:
    """A local closure named `configure` is not the `fn configure` beside it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SHADOWED_CALLEE)
    assert ids(tmp_path) == set()


PROBE_THROUGH_RENAMED_PARAMETER = (
    "use std::process::Command;\n"
    "fn probe_toolchain() {\n"
    '    let mut cmd = Command::new(env!("RUSTC"));\n'
    "    add_version(&mut cmd);\n"
    "    cmd.status().unwrap();\n}\n"
    "fn add_version(command: &mut Command) {\n"
    '    command.arg("--version");\n}\n'
)


def test_a_helper_probe_counts_against_the_callers_binding(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's `command` and the caller's `cmd` are the same command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PROBE_THROUGH_RENAMED_PARAMETER)
    assert ids(tmp_path) == set()


RECEIVER_AFTER_IF = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_build(&mut command, true);\n}\n"
    "fn add_build(command: &mut Command, enabled: bool) {\n"
    '    if enabled { command.arg("build").status().unwrap(); }\n'
    "    let _ = enabled;\n}\n"
)


def test_a_helper_argument_after_a_block_opener_is_retained(
    tmp_path: pathlib.Path,
) -> None:
    """`if enabled { command.arg("build") ... }` still adds the argument."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", RECEIVER_AFTER_IF)
    assert ids(tmp_path) == {"NC-004"}


CARGO_LAUNCH_BEFORE_LATER_ARGUMENT = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    probe(&mut command);\n"
    "    add_build(&mut command);\n}\n"
    "fn probe(command: &mut Command) {\n"
    '    command.arg("--version").status().unwrap();\n}\n'
    "fn add_build(command: &mut Command) {\n"
    '    command.arg("build");\n}\n'
)


def test_a_compile_argument_after_a_helper_launch_is_not_the_command(
    tmp_path: pathlib.Path,
) -> None:
    """`build` is added after `cargo --version` has run, so it compiles nothing."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CARGO_LAUNCH_BEFORE_LATER_ARGUMENT)
    assert ids(tmp_path) == set()


LOOP_SHADOWS_HELPER = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    for add_build in [noop] {\n"
    "        add_build(&mut command);\n"
    "    }\n"
    "    command.status().unwrap();\n}\n"
    "fn add_build(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n}\n'
)


def test_a_loop_binding_that_shadows_the_helper_name_is_not_the_function(
    tmp_path: pathlib.Path,
) -> None:
    """A loop variable named `add_build` is not the `fn add_build` beside it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", LOOP_SHADOWS_HELPER)
    assert ids(tmp_path) == set()


PROBE_AFTER_CLOSED_BLOCK = (
    "use std::process::Command;\n"
    "fn probe_toolchain() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    add_version(&mut command);\n"
    "    command.status().unwrap();\n}\n"
    "fn add_version(command: &mut Command) {\n"
    '    if enabled() { setup(); } command.arg("--version");\n}\n'
)


def test_a_probe_after_a_closed_block_is_unconditional(
    tmp_path: pathlib.Path,
) -> None:
    """A `--version` added after an `if` block closes runs on every path."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PROBE_AFTER_CLOSED_BLOCK)
    assert ids(tmp_path) == set()


CALLER_PARAMETER_SHADOWS_HELPER = (
    "use std::process::Command;\n"
    "fn run(configure: fn(&mut Command)) {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    configure(&mut command);\n"
    '    command.arg("input.rs").status().unwrap();\n}\n'
    "fn configure(command: &mut Command) {\n"
    '    command.arg("--version");\n}\n'
)


def test_a_caller_parameter_that_shadows_the_helper_name_is_not_the_function(
    tmp_path: pathlib.Path,
) -> None:
    """A callback parameter named `configure` is not the `fn configure`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CALLER_PARAMETER_SHADOWS_HELPER)
    assert ids(tmp_path) == {"NC-004"}


FIRST_ITEM_SHADOWS_HELPER = CALLER_PARAMETER_SHADOWS_HELPER.removeprefix(
    "use std::process::Command;\n"
)


def test_a_parameter_shadows_the_helper_before_any_leading_item(
    tmp_path: pathlib.Path,
) -> None:
    """The caller is found even when its `fn` is the file's first item."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", FIRST_ITEM_SHADOWS_HELPER)
    assert ids(tmp_path) == {"NC-004"}


CONST_GENERIC_RETURN = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n}\n"
    "fn configure(target: &mut Command) -> Tag<{ 1 + 1 }> {\n"
    '    target.arg("build").status().unwrap();\n'
    "    Tag\n}\n"
)


def test_a_const_generic_return_brace_is_not_the_helper_body(
    tmp_path: pathlib.Path,
) -> None:
    """The `{` of `Tag<{ 1 + 1 }>` is not the body that follows it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONST_GENERIC_RETURN)
    assert ids(tmp_path) == {"NC-004"}


QUALIFIED_CALL = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    support::configure(&mut command);\n"
    '    command.arg("input.rs").status().unwrap();\n}\n'
    "fn configure(command: &mut Command) {\n"
    '    command.arg("--version");\n}\n'
)


def test_a_qualified_call_is_not_the_same_file_function(tmp_path: pathlib.Path) -> None:
    """`support::configure` is not the free `fn configure` in this file."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", QUALIFIED_CALL)
    assert ids(tmp_path) == {"NC-004"}


BRACE_IN_LITERAL = (
    "use std::process::Command;\n"
    "fn probe_toolchain() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    add_version(&mut command);\n"
    "    command.status().unwrap();\n}\n"
    "fn add_version(command: &mut Command) {\n"
    '    command.env("KEY", "{");\n'
    '    command.arg("--version");\n}\n'
)


def test_a_brace_in_a_literal_does_not_make_a_probe_conditional(
    tmp_path: pathlib.Path,
) -> None:
    """The `{` in `env("KEY", "{")` opens no block, so the probe still counts."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", BRACE_IN_LITERAL)
    assert ids(tmp_path) == set()


CONST_COMPARISON_PARAMETER = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    "    let flag = Flag;\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(flag, &mut command);\n}\n"
    "fn configure(_: Flag<{ 1 < 2 }>, target: &mut Command) {\n"
    '    target.arg("build").status().unwrap();\n}\n'
)


def test_a_comparison_in_a_const_generic_keeps_parameter_positions(
    tmp_path: pathlib.Path,
) -> None:
    """The `<` of `1 < 2` is not a generic opener, so `target` stays second."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONST_COMPARISON_PARAMETER)
    assert ids(tmp_path) == {"NC-004"}


SPACED_QUALIFIED_CALL = QUALIFIED_CALL.replace(
    "support::configure(", "support:: configure("
)


def test_a_qualified_call_with_a_space_after_the_path_is_not_the_function(
    tmp_path: pathlib.Path,
) -> None:
    """Rust allows whitespace after `::`, so `support:: configure` is still a path."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPACED_QUALIFIED_CALL)
    assert ids(tmp_path) == {"NC-004"}


SPACED_METHOD_CALL = QUALIFIED_CALL.replace(
    "support::configure(", "harness . configure("
)


def test_a_method_call_with_a_space_before_the_name_is_not_the_function(
    tmp_path: pathlib.Path,
) -> None:
    """A receiver and a `.` name a method, however the call is spaced."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPACED_METHOD_CALL)
    assert ids(tmp_path) == {"NC-004"}


COMMENT_MARKERS_IN_A_LITERAL = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "add_build(&mut command);\n}\n"
    "fn add_build(command: &mut Command) {\n"
    '    command.env("RUSTDOC_LINK", "https://r/a").arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_comment_marker_in_a_string_is_not_a_comment(
    tmp_path: pathlib.Path,
) -> None:
    """A `//` inside a string does not blank the argument that follows it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", COMMENT_MARKERS_IN_A_LITERAL)
    assert ids(tmp_path) == {"NC-004"}


SHORT_CIRCUITED_PROBE = (
    "use std::process::Command;\n"
    "fn compile_after_check() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    add_version(&mut command, query_only);\n"
    '    command.arg("input.rs").status().unwrap();\n}\n'
    "fn add_version(command: &mut Command, query: bool) {\n"
    '    let _ = query && command.arg("--version").status().is_ok();\n'
    '    command.arg("input.rs");\n'
    "    let _ = query;\n}\n"
)


SHORT_CIRCUITED_PROBE_IF = SHORT_CIRCUITED_PROBE.replace(
    '    let _ = query && command.arg("--version").status().is_ok();\n',
    '    if query && command.arg("--version").status().is_ok() {}\n',
)


@pytest.mark.parametrize(
    "source",
    [SHORT_CIRCUITED_PROBE, SHORT_CIRCUITED_PROBE_IF],
    ids=["in-a-let", "in-an-if-condition"],
)
def test_a_probe_behind_a_short_circuit_is_not_unconditional(
    tmp_path: pathlib.Path, source: str
) -> None:
    """`query && command.arg("--version")` skips the flag when `query` is false."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", source)
    assert ids(tmp_path) == {"NC-004"}


UNFINISHED_HELPER_BLOCK = (
    "use std::process::Command;\n"
    "fn probe_toolchain() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    add_version(&mut command, query_only);\n"
    '    command.arg("--version");\n'
    "    command.status().unwrap();\n}\n"
    "fn add_version(command: &mut Command, query: bool) {\n"
    "    if query {\n"
    '        command.arg("--version");\n'
    '        let mut other = Command::new("git");\n'
    '        other.arg("status");\n'
    "    }\n"
    "    let _ = query;\n}\n"
)


def test_a_helper_block_that_no_statement_closes_does_not_hide_a_later_probe(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's `if` ends with its body, so the caller's probe is unconditional."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNFINISHED_HELPER_BLOCK)
    assert ids(tmp_path) == set()


REASSIGNED_PARAMETER = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut git = Command::new("git");\n'
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_metadata(&mut command, &mut git);\n}\n"
    "fn add_metadata<'a>(mut command: &'a mut Command, other: &'a mut Command) {\n"
    "    command = other;\n"
    '    command.arg("build").status().unwrap();\n}\n'
)


def test_an_argument_after_the_parameter_is_reassigned_is_not_the_command(
    tmp_path: pathlib.Path,
) -> None:
    """`command = ..` rebinds the parameter, so a later `build` is another command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", REASSIGNED_PARAMETER)
    assert ids(tmp_path) == set()


OTHER_RECEIVER_IN_METHOD_ARGUMENT = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_metadata(&mut command, &mut other);\n}\n"
    "fn add_metadata(command: &mut Command, other: &mut Command) {\n"
    '    command.env("PROGRAM", other.arg("build").get_program());\n'
    '    command.arg("metadata").output().unwrap();\n}\n'
)


def test_an_argument_of_another_command_is_not_the_commands_argument(
    tmp_path: pathlib.Path,
) -> None:
    """`build` is added to `other`, which is only read, not the cargo command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", OTHER_RECEIVER_IN_METHOD_ARGUMENT)
    assert ids(tmp_path) == set()


SHIFTED_ARRAY_LENGTH = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    "    let mut flag = [0u8; 2];\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add(flag, &mut command);\n}\n"
    "fn add(flag: [u8; 4 >> 1], target: &mut Command) {\n"
    '    target.arg("build").status().unwrap();\n'
    "    let _ = flag;\n}\n"
)


def test_a_right_shift_in_an_array_length_keeps_parameter_positions(
    tmp_path: pathlib.Path,
) -> None:
    """The `>` of `4 >> 1` closes no bracket, so `target` stays second."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SHIFTED_ARRAY_LENGTH)
    assert ids(tmp_path) == {"NC-004"}


MARKED_SHIFTED_ARRAY_LENGTH = (
    "use std::process::Command;\n"
    "#[cfg(test)]\n"
    "fn marked(len: [u8; 4 >> 1]) {\n"
    '    Command::new("cargo").arg("build").status().unwrap();\n'
    "    let _ = len;\n"
    "}\n"
)


def test_a_right_shift_in_a_marked_signature_does_not_end_the_item(
    tmp_path: pathlib.Path,
) -> None:
    """The first `>` of `4 >> 1` does not leave the signature unbalanced."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "src/lib.rs", MARKED_SHIFTED_ARRAY_LENGTH)
    assert ids(tmp_path) == {"NC-004"}


METHOD_CALLBACK_PARAMETER = CALLER_PARAMETER_SHADOWS_HELPER.replace(
    "fn run(configure: fn(&mut Command)) {",
    "fn run(&self, configure: fn(&mut Command)) {",
)


def test_a_methods_callback_parameter_shadows_the_helper_name(
    tmp_path: pathlib.Path,
) -> None:
    """A receiver does not hide the parameters that follow it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", METHOD_CALLBACK_PARAMETER)
    assert ids(tmp_path) == {"NC-004"}
