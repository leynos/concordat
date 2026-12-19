"""Closure parameters, print queries, patterns and helpers."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.nested_cargo_nextest_envelope import _predicate_arguments
from tests.unit.nested_cargo_nextest_support import (
    BUILD_TEST,
    grouped_config,
    ids,
    put,
)

if typ.TYPE_CHECKING:
    import pathlib


def test_a_selected_predicate_beside_a_negated_one_still_names_the_spawner(
    tmp_path: pathlib.Path,
) -> None:
    """`not(binary(other)) | binary(ui)` selects `ui` however it also excludes."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", BUILD_TEST)
    put(
        tmp_path,
        ".config/nextest.toml",
        grouped_config("not(binary(other)) | binary(ui)"),
    )
    assert ids(tmp_path) == set()


@pytest.mark.parametrize(
    "filter_expression",
    [
        "all() & binary(ui)",
        "!(!binary(ui))",
        "!(!(binary(ui)))",
        "!!binary(ui)",
    ],
)
def test_a_predicate_selected_after_cancelling_exclusions_names_the_spawner(
    tmp_path: pathlib.Path, filter_expression: str
) -> None:
    """An even number of exclusions around `ui` selects it again."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", BUILD_TEST)
    put(tmp_path, ".config/nextest.toml", grouped_config(filter_expression))
    assert ids(tmp_path) == set()


def test_an_escaped_parenthesis_does_not_end_a_negated_group() -> None:
    r"""`\\)` is matcher data, so the rest of the negated group stays excluded."""
    assert _predicate_arguments("!(test(=other\\)) | binary(ui))") == []


ESCAPED_BUILD = (
    "use std::process::Command;\n"
    "#[test]\nfn compiles() {\n"
    '    Command::new("cargo").arg("buil\\x64").status().unwrap();\n'
    "}\n"
)


def test_an_escape_in_a_subcommand_is_decoded(tmp_path: pathlib.Path) -> None:
    """A hexadecimal escape spells `build`, so the test compiles the crate."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", ESCAPED_BUILD)
    assert ids(tmp_path) == {"NC-004"}


UNICODE_ESCAPED_BUILD = ESCAPED_BUILD.replace("buil\\x64", "buil\\u{64}")


def test_a_unicode_escape_in_a_subcommand_is_decoded(tmp_path: pathlib.Path) -> None:
    """A Unicode escape spells `build` too, so it cannot hide the compile."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", UNICODE_ESCAPED_BUILD)
    assert ids(tmp_path) == {"NC-004"}


ESCAPED_VERSION_PROBE = (
    "use std::process::Command;\n"
    "#[test]\nfn probes() {\n"
    '    Command::new("rustc").arg("--ver\\x73ion").status().unwrap();\n'
    "}\n"
)


def test_an_escape_in_a_probe_flag_is_decoded(tmp_path: pathlib.Path) -> None:
    """A hexadecimal escape spells `--version`, so the test compiles nothing."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ESCAPED_VERSION_PROBE)
    assert ids(tmp_path) == set()


ESCAPED_QUOTE_BEFORE_A_BUILD = (
    "use std::process::Command;\n"
    "#[test]\nfn compiles() {\n"
    '    Command::new("cargo").args(["a\\"b", "build"]).status().unwrap();\n'
    "}\n"
)


def test_an_escaped_quote_does_not_split_the_literal(tmp_path: pathlib.Path) -> None:
    """The first word is `a"b`, so the later `build` is an argument of it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", ESCAPED_QUOTE_BEFORE_A_BUILD)
    assert ids(tmp_path) == set()


PRINT_IN_EACH_ARM = (
    "use std::process::Command;\n"
    "fn probe(choice: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    if choice {\n"
    '        command.arg("--print");\n'
    "    } else {\n"
    '        command.arg("--print");\n'
    "    }\n"
    '    command.arg("cfg");\n'
    "    command.status().unwrap();\n"
    "}\n"
)


def test_each_arm_is_read_with_the_shared_words_before_the_branch(
    tmp_path: pathlib.Path,
) -> None:
    """`--print` in either arm is completed by the `cfg` given after the choice."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PRINT_IN_EACH_ARM)
    assert ids(tmp_path) == set()


HELP_ON_ONE_PATH_VERSION_ON_THE_OTHER = (
    "use std::process::Command;\n"
    "fn run(choice: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if choice {\n"
    '        command.arg("build").arg("--help");\n'
    "    } else {\n"
    '        command.arg("--version");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_help_on_one_path_excuses_that_path_alone(tmp_path: pathlib.Path) -> None:
    """The if arm prints help and the else arm its version, so nothing builds."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELP_ON_ONE_PATH_VERSION_ON_THE_OTHER)
    assert ids(tmp_path) == set()


HELP_ON_ONE_PATH_BUILD_ON_THE_OTHER = HELP_ON_ONE_PATH_VERSION_ON_THE_OTHER.replace(
    'command.arg("--version")', 'command.arg("check")'
)


def test_help_on_one_path_does_not_excuse_the_other(tmp_path: pathlib.Path) -> None:
    """The else arm still type-checks the crate without a help flag."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELP_ON_ONE_PATH_BUILD_ON_THE_OTHER)
    assert ids(tmp_path) == {"NC-004"}


CLOSURE_PARAMETER_SHADOWS_THE_HELPER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    let inspect = |_: (), target: &mut Command| target.arg("--version");\n'
    "}\n"
    "fn probe() {\n"
    '    let mut cmd = Command::new("rustc");\n'
    '    cmd.arg("src/lib.rs");\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_closure_parameter_hides_the_helpers_parameter(
    tmp_path: pathlib.Path,
) -> None:
    """The closure's own `target` is not the command the helper was given."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CLOSURE_PARAMETER_SHADOWS_THE_HELPER)
    assert ids(tmp_path) == {"NC-004"}


PATTERN_BOUND_PARAMETER = (
    "use std::process::Command;\n"
    "fn configure(cmd: &mut Command) {\n"
    '    cmd.arg("--version");\n'
    "}\n"
    "fn run((configure,): (fn(&mut Command),)) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    '    cmd.arg("input.rs");\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_pattern_bound_parameter_hides_the_helper(tmp_path: pathlib.Path) -> None:
    """A tuple pattern binds `configure`, so the call is not the free function."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PATTERN_BOUND_PARAMETER)
    assert ids(tmp_path) == {"NC-004"}


CONDITIONAL_BUILD_ONLY = (
    "use std::process::Command;\n"
    "fn run(flag: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if flag {\n"
    '        command.arg("build");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_conditional_build_is_still_read_as_compiling(tmp_path: pathlib.Path) -> None:
    """`build` is given on the path through the block, so the run may compile."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_BUILD_ONLY)
    assert ids(tmp_path) == {"NC-004"}


STRUCT_PATTERN_BINDS_THE_HELPER = (
    "use std::process::Command;\n"
    "struct Callbacks { setup: fn(&mut Command) }\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("--version");\n'
    "}\n"
    "fn run(Callbacks { setup: configure }: Callbacks) {\n"
    '    let mut command = Command::new("rustc");\n'
    '    command.arg("input.rs");\n'
    "    configure(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_struct_pattern_binds_the_helper_name(tmp_path: pathlib.Path) -> None:
    """The pattern's `setup` field binds `configure`, so the call is not the fn."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", STRUCT_PATTERN_BINDS_THE_HELPER)
    assert ids(tmp_path) == {"NC-004"}


COMMAND_IS_THE_BINDING = (
    "use std::process::Command;\n"
    "#[test]\nfn compiles() {\n"
    '    let mut Command = Command::new("cargo");\n'
    '    Command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_binding_named_command_is_still_the_command(tmp_path: pathlib.Path) -> None:
    """A parameter named `Command` is another value, but this binding is ours."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", COMMAND_IS_THE_BINDING)
    assert ids(tmp_path) == {"NC-004"}


CLOSURE_PARAMETER_AFTER_ITS_NEIGHBOUR = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build");\n'
    "    command.status().unwrap();\n"
    "}\n"
    "fn runs(choice: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    let callback = |_: (), configure: fn(&mut Command)| {\n"
    "        configure(&mut command);\n"
    "    };\n"
    "    callback((), |_| {});\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_closure_parameter_after_the_first_hides_the_helper(
    tmp_path: pathlib.Path,
) -> None:
    """The closure's second parameter is still its own, not the free function."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CLOSURE_PARAMETER_AFTER_ITS_NEIGHBOUR)
    assert ids(tmp_path) == set()


@pytest.mark.parametrize(
    "arguments",
    [
        '.arg("--print=cfg=out.txt")',
        '.args(["--print=file-names", "--crate-name", "x"]).arg("fixture.rs")',
    ],
)
def test_a_print_query_written_to_a_file_compiles_nothing(
    tmp_path: pathlib.Path, arguments: str
) -> None:
    """An output path after the query kind, and `file-names`, still only print."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(
        tmp_path,
        "tests/common/mod.rs",
        "use std::process::Command;\n"
        "fn probe() {\n"
        '    Command::new("rustc")\n'
        f"        {arguments}\n"
        "        .status()\n"
        "        .unwrap();\n"
        "}\n",
    )
    assert ids(tmp_path) == set()


UNICODE_SEPARATED_BUILD = (
    "use std::process::Command;\n"
    "#[test]\nfn compiles() {\n"
    '    Command::new("cargo").arg("buil\\u{6_4}").status().unwrap();\n'
    "}\n"
)


def test_a_unicode_escape_may_separate_its_digits(tmp_path: pathlib.Path) -> None:
    """A digit separator is not part of the number, so the word is `build`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", UNICODE_SEPARATED_BUILD)
    assert ids(tmp_path) == {"NC-004"}


MULTILINE_BINDING = (
    "use std::process::Command;\n"
    "#[test]\nfn compiles() {\n"
    "    let mut command =\n"
    '        Command::new("cargo");\n'
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_binding_split_after_the_equals_is_read(tmp_path: pathlib.Path) -> None:
    """The constructor on the next line still binds the name before it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", MULTILINE_BINDING)
    assert ids(tmp_path) == {"NC-004"}


ELSE_ARM_KEPT_IN_A_HELPER = (
    "use std::process::Command;\n"
    "fn setup() {}\n"
    "fn add(command: &mut Command, choice: bool) {\n"
    "    if choice {\n"
    '        command.arg("-V");\n'
    "    } else {\n"
    "        setup();\n"
    '        command.arg("-vV");\n'
    "    }\n"
    "}\n"
    "fn probe(choice: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    "    add(&mut command, choice);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_helper_else_arm_survives_the_splice(tmp_path: pathlib.Path) -> None:
    """A statement with no call on the parameter keeps the arm it belongs to."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", ELSE_ARM_KEPT_IN_A_HELPER)
    assert ids(tmp_path) == set()


QUALIFIED_CONSTRUCTOR_IN_A_CHAIN = (
    "use std::process::Command;\n"
    "#[test]\nfn compiles() {\n"
    '    std::process::Command::new("cargo")\n'
    '        .arg("build")\n'
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_qualified_constructor_launches_its_command(tmp_path: pathlib.Path) -> None:
    """`std::process::Command` is the constructor, so its launch ends the run."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", QUALIFIED_CONSTRUCTOR_IN_A_CHAIN)
    assert ids(tmp_path) == {"NC-004"}


BUILT_BUT_NEVER_LAUNCHED = (
    "use std::process::Command;\n"
    "#[test]\nfn builds_only() {\n"
    '    let mut command = Command::new("cargo");\n'
    '    command.arg("build");\n'
    "}\n"
)


def test_a_command_that_never_launches_spawns_nothing(tmp_path: pathlib.Path) -> None:
    """Arguments alone start no child process, so the test asks for no config."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", BUILT_BUT_NEVER_LAUNCHED)
    assert ids(tmp_path) == set()


RUSTC_BUILT_BUT_NEVER_LAUNCHED = (
    "use std::process::Command;\n"
    "#[test]\nfn builds_only() {\n"
    '    let mut command = Command::new("rustc");\n'
    '    command.arg("input.rs");\n'
    "}\n"
)


def test_a_rustc_command_that_never_launches_spawns_nothing(
    tmp_path: pathlib.Path,
) -> None:
    """A `rustc` command starts no compiler until it is launched."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", RUSTC_BUILT_BUT_NEVER_LAUNCHED)
    assert ids(tmp_path) == set()


LATER_CONDITIONAL_OPTION = (
    "use std::process::Command;\n"
    "fn probe(choice: bool, verbose: bool) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    if choice {\n"
    '        command.arg("metadata");\n'
    "    } else {\n"
    '        command.arg("build");\n'
    "    }\n"
    "    if verbose {\n"
    '        command.arg("-v");\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_later_conditional_option_keeps_the_arms_readable(
    tmp_path: pathlib.Path,
) -> None:
    """A `-v` in its own block does not merge into the paired choice's arms."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", LATER_CONDITIONAL_OPTION)
    assert ids(tmp_path) == {"NC-004"}


PRINT_KIND_WRITTEN_TO_A_FILE = (
    "use std::process::Command;\n"
    "fn probe() {\n"
    '    Command::new("rustc")\n'
    '        .args(["--print", "cfg=out.txt"])\n'
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_two_word_print_query_written_to_a_file_compiles_nothing(
    tmp_path: pathlib.Path,
) -> None:
    """An output path after the kind leaves the query a query in the split form too."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PRINT_KIND_WRITTEN_TO_A_FILE)
    assert ids(tmp_path) == set()


HELPER_RETURN_INSIDE_A_BLOCK = (
    "use std::process::Command;\n"
    "fn configure(command: &mut Command, skip: bool) {\n"
    "    if skip { return }\n"
    "    let quiet = 1;\n"
    '    command.arg("--print").arg("cfg");\n'
    "}\n"
    "fn probe(skip: bool) {\n"
    '    let mut command = Command::new("rustc");\n'
    '    command.arg("input.rs");\n'
    "    configure(&mut command, skip);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_return_inside_a_helper_block_bounds_its_path(tmp_path: pathlib.Path) -> None:
    """The print is skipped on the returning path, so that path compiles."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", HELPER_RETURN_INSIDE_A_BLOCK)
    assert ids(tmp_path) == {"NC-004"}
