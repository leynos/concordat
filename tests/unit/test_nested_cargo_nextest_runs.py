"""Helper statements, branches, runs and return paths."""

from __future__ import annotations

import typing as typ

from concordat.rules.nested_cargo_receivers import (
    _statement_end,
    call_chains,
    owns_chain,
)
from tests.unit.nested_cargo_nextest_support import (
    ids,
    put,
)

if typ.TYPE_CHECKING:
    import pathlib

HELPER_WITH_TWO_USES_IN_ONE_STATEMENT = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n}\n"
    "fn configure(target: &mut Command) {\n"
    '    if target.get_program() != "x" {\n'
    '        target.arg("build");\n'
    "    }\n"
    "    target.status().unwrap();\n}\n"
)


def test_a_helper_statement_hands_every_use_of_its_parameter_on(
    tmp_path: pathlib.Path,
) -> None:
    """The `build` after `get_program()` is on the same parameter."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_WITH_TWO_USES_IN_ONE_STATEMENT)
    assert ids(tmp_path) == {"NC-004"}


IMPORTED_HELPER_WITH_A_LOCAL_NAMESAKE = (
    "use support::configure;\n"
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    configure(&mut command);\n"
    '    command.arg("input.rs").status().unwrap();\n}\n'
    "mod helpers {\n"
    "    use std::process::Command;\n"
    "    pub fn configure(target: &mut Command) {\n"
    '        target.arg("--version");\n'
    "    }\n"
    "}\n"
)


def test_an_imported_helper_is_not_read_from_a_local_namesake(
    tmp_path: pathlib.Path,
) -> None:
    """The call reaches the imported `configure`, not the module's `fn`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", IMPORTED_HELPER_WITH_A_LOCAL_NAMESAKE)
    assert ids(tmp_path) == {"NC-004"}


BRANCHING_LAUNCHES = (
    "use std::process::Command;\n"
    "fn build_or_metadata(metadata: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if metadata {\n"
    '        command.arg("metadata").status().unwrap();\n'
    "    } else {\n"
    '        command.arg("build").status().unwrap();\n'
    "    }\n}\n"
)


def test_each_branch_ends_at_its_own_launch(tmp_path: pathlib.Path) -> None:
    """The `else` branch builds, so the metadata run does not end the scan."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", BRANCHING_LAUNCHES)
    assert ids(tmp_path) == {"NC-004"}


HELPER_BRANCH_THAT_RETURNS = (
    "use std::process::Command;\n"
    "fn build_test_binary(metadata: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    prepare(&mut command, metadata);\n}\n"
    "fn prepare(target: &mut Command, metadata: bool) {\n"
    "    if metadata {\n"
    '        target.arg("metadata").status().unwrap();\n'
    "        return;\n"
    "    }\n"
    '    target.arg("build").status().unwrap();\n}\n'
)


def test_a_helper_branch_that_returns_keeps_its_later_run(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's `return` is the caller's too, so `build` is still read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_BRANCH_THAT_RETURNS)
    assert ids(tmp_path) == {"NC-004"}


ASSIGNED_AWAY = (
    "use std::process::Command;\n"
    "fn git_command() -> Command {\n"
    '    Command::new("git")\n'
    "}\n"
    "fn git_after_cargo() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    command = git_command();\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_reassigned_binding_is_no_longer_the_command(
    tmp_path: pathlib.Path,
) -> None:
    """After `command = ..` the name denotes another command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ASSIGNED_AWAY)
    assert ids(tmp_path) == set()


UNREADABLE_OPTION_VALUE = (
    "use std::process::Command;\n"
    "fn build_with_colour(colour: &str) {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.args(["--color", colour, "build"]).status().unwrap();\n}\n'
)


def test_an_unreadable_option_value_does_not_end_the_subcommand_read(
    tmp_path: pathlib.Path,
) -> None:
    """`colour` fills the `--color` slot, so `build` is the subcommand."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", UNREADABLE_OPTION_VALUE)
    assert ids(tmp_path) == {"NC-004"}


SPLIT_PRINT_QUERY = (
    "use std::process::Command;\n"
    "fn query_without_compiling() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    '    command.arg("--print").arg("cfg").status().unwrap();\n}\n'
)


def test_a_print_query_split_across_two_arguments_is_a_probe(
    tmp_path: pathlib.Path,
) -> None:
    """`--print cfg` in two calls asks the same question as one array."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPLIT_PRINT_QUERY)
    assert ids(tmp_path) == set()


HELP_TOPIC_AFTER_A_CONDITIONAL_RUN = (
    "use std::process::Command;\n"
    "fn build_test_binary(metadata: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if metadata {\n"
    '        command.arg("metadata").status().unwrap();\n'
    "        return;\n"
    "    }\n"
    '    command.arg("help").arg("build").status().unwrap();\n}\n'
)


def test_each_run_is_asked_for_its_own_subcommand(
    tmp_path: pathlib.Path,
) -> None:
    """`cargo help build` prints help; the earlier run reads metadata."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELP_TOPIC_AFTER_A_CONDITIONAL_RUN)
    assert ids(tmp_path) == set()


INNER_REBINDING_BEFORE_A_BUILD = (
    "use std::process::Command;\n"
    "fn reused() -> Command {\n"
    '    Command::new("echo")\n'
    "}\n"
    "fn build_after_rebinding(reuse: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if reuse {\n"
    "        let mut command = reused();\n"
    '        command.arg("check").status().unwrap();\n'
    "    }\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_attribution_resumes_on_the_statement_that_closes_the_block(
    tmp_path: pathlib.Path,
) -> None:
    """The outer `build` follows the inner block, so it is still this command's."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", INNER_REBINDING_BEFORE_A_BUILD)
    assert ids(tmp_path) == {"NC-004"}


NAMESAKE_BINDING = (
    "use std::process::Command;\n"
    "fn other_command() -> Command {\n"
    '    Command::new("git")\n'
    "}\n"
    "fn build_after_a_namesake() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    let my_command = other_command();\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_namesake_binding_does_not_move_the_command(tmp_path: pathlib.Path) -> None:
    """`my_command` is another binding, so `command` still denotes the cargo one."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", NAMESAKE_BINDING)
    assert ids(tmp_path) == {"NC-004"}


LAUNCH_AS_A_CONDITION = (
    "use std::process::Command;\n"
    "fn build_after_a_probe(probe: bool) -> bool {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if probe {\n"
    '        command.arg("--version").status().unwrap();\n'
    "        return false;\n"
    "    }\n"
    '    if command.arg("build").status().is_ok() {\n'
    "        return true;\n"
    "    }\n"
    "    false\n"
    "}\n"
)


def test_a_launch_is_read_at_the_depth_it_reaches(
    tmp_path: pathlib.Path,
) -> None:
    """The close brace before the launch reaches the outer depth, so a run starts."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", LAUNCH_AS_A_CONDITION)
    assert ids(tmp_path) == {"NC-004"}


DOUBLY_NESTED_PROBE = (
    "use std::process::Command;\n"
    "fn compile_after_a_nested_probe(outer: bool, inner: bool) {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    if outer {\n"
    "        if inner {\n"
    '            command.arg("--version").status().unwrap();\n'
    "        }\n"
    "    }\n"
    '    command.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_a_nested_arm_does_not_leave_its_launch_to_a_later_run(
    tmp_path: pathlib.Path,
) -> None:
    """The arm sits one block down, so the later run is not that probe's path."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", DOUBLY_NESTED_PROBE)
    assert ids(tmp_path) == {"NC-004"}


HELPER_RETURN_BESIDE_A_PROBE = (
    "use std::process::Command;\n"
    "fn skip() -> bool { true }\n"
    "fn compile_after_a_helper() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    setup(&mut command);\n"
    '    command.arg("main.rs").status().unwrap();\n'
    "}\n"
    "fn setup(target: &mut Command) {\n"
    "    if skip() {\n"
    '        target.arg("main.rs");\n'
    "        return;\n"
    "    }\n"
    '    target.arg("--version");\n'
    "}\n"
)


def test_a_return_and_a_later_call_in_one_piece_guard_the_call(
    tmp_path: pathlib.Path,
) -> None:
    """The call after the `return` shares its piece, so the skipping path builds."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_RETURN_BESIDE_A_PROBE)
    assert ids(tmp_path) == {"NC-004"}


HELPER_RETURN_BEFORE_A_PROBE_LAUNCH = (
    "use std::process::Command;\n"
    "fn skip() -> bool { true }\n"
    "fn compile_after_a_helper() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    "    setup(&mut command);\n"
    '    command.arg("main.rs").status().unwrap();\n'
    "}\n"
    "fn setup(target: &mut Command) {\n"
    "    if skip() {\n"
    '        target.arg("main.rs");\n'
    "        return;\n"
    "    }\n"
    '    target.arg("--version").status().unwrap();\n'
    "}\n"
)


def test_a_probe_launch_after_a_conditional_return_does_not_block_the_guard(
    tmp_path: pathlib.Path,
) -> None:
    """A launch after the return is in the guarded tail, not before it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_RETURN_BEFORE_A_PROBE_LAUNCH)
    assert ids(tmp_path) == {"NC-004"}


HELPER_LATER_UNCONDITIONAL_RETURN = (
    "use std::process::Command;\n"
    "fn compile_after_a_helper() {\n"
    '    let mut command = Command::new("cargo");\n'
    "    setup(&mut command, true);\n"
    "    command.status().unwrap();\n"
    "}\n"
    "fn setup(target: &mut Command, skip: bool) {\n"
    "    if skip {\n"
    "        return;\n"
    "    }\n"
    "    return;\n"
    '    target.arg("build");\n'
    "}\n"
)


def test_a_helper_stops_at_a_later_unconditional_return(
    tmp_path: pathlib.Path,
) -> None:
    """The `build` after the second return is unreachable, so neither path builds."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_LATER_UNCONDITIONAL_RETURN)
    assert ids(tmp_path) == set()


NESTED_CONSTRUCTOR_BEFORE_A_PROBE = (
    "use std::process::Command;\n"
    "fn probe() {\n"
    '    Command::new("rustc")\n'
    '        .env("X", if Command::new("git").status().unwrap().success()'
    ' { "yes" } else { "no" })\n'
    '        .arg("--version")\n'
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_nested_constructor_does_not_own_the_outer_launch(
    tmp_path: pathlib.Path,
) -> None:
    """The `git` launch is another command's, so the `--version` is still read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", NESTED_CONSTRUCTOR_BEFORE_A_PROBE)
    assert ids(tmp_path) == set()


def test_a_qualified_receiver_does_not_own_the_chain() -> None:
    """`support::command.arg(..)` calls a path item, not the local binding."""
    qualified = 'support::command.arg("build").status()'
    qualified_chain = next(iter(call_chains(qualified, 0, len(qualified))), None)
    assert qualified_chain is not None
    assert not owns_chain(qualified_chain, "command")
    plain = 'command.arg("build").status()'
    plain_chain = next(iter(call_chains(plain, 0, len(plain))), None)
    assert plain_chain is not None
    assert owns_chain(plain_chain, "command")


def test_a_statement_without_a_semicolon_ends_at_the_window_edge() -> None:
    """A statement ends after its own text, not one character short of it.

    The chain search stops at that offset, so returning the last character's
    index instead of the offset past it would hide a call written right at the
    window's edge.
    """
    assert _statement_end('command.arg("x");', 0, 17) == 16
    assert _statement_end('command.arg("x")', 0, 16) == 16
    assert _statement_end("", 0, 0) == 0


SPACED_LAUNCH_AFTER_THE_DOT = (
    "use std::process::Command;\n"
    "fn probe_after_a_run() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    '    command.arg("input.rs"). status().unwrap();\n'
    '    command.arg("--version"). status().unwrap();\n}\n'
)


def test_a_launch_with_a_space_after_its_dot_ends_the_read(
    tmp_path: pathlib.Path,
) -> None:
    """Rust allows `command . status()`, so the spaced run still compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SPACED_LAUNCH_AFTER_THE_DOT)
    assert ids(tmp_path) == {"NC-004"}


HELPER_THAT_RETURNS_BEFORE_A_PROBE = (
    "use std::process::Command;\n"
    "fn compile() {\n"
    '    let mut command = Command::new(env!("RUSTC"));\n'
    '    command.arg("input.rs");\n'
    "    configure(&mut command);\n"
    "    command.status().unwrap();\n}\n"
    "fn configure(target: &mut Command) {\n"
    "    if skip() {\n"
    "        return;\n"
    "    }\n"
    '    target.arg("--version");\n'
    "}\n"
)


def test_a_helper_return_starts_the_callers_next_run(tmp_path: pathlib.Path) -> None:
    """The `--version` is only added when the helper does not return early."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_THAT_RETURNS_BEFORE_A_PROBE)
    assert ids(tmp_path) == {"NC-004"}
