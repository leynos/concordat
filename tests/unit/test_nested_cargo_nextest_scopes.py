"""Contains matchers, constructors, loop patterns and guards."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.nested_cargo_closures import closure_spans
from concordat.rules.nested_cargo_nextest_envelope import _predicate_arguments
from concordat.rules.nested_cargo_runs import (
    Statement,
    _Placement,
    _record_statement,
)
from concordat.rules.nested_cargo_window import Window
from concordat.rules.rust_source import mask_literals
from tests.unit.nested_cargo_nextest_support import (
    BLOCK_VALUED_LOOP_ITERATOR,
    BUILD_TEST,
    grouped_config,
    ids,
    put,
)

if typ.TYPE_CHECKING:
    import pathlib

CONTAINS_MATCHERS_AROUND_A_NAMED_BINARY = (
    "!test(~src/foo) | binary(ui) | test(~bar/baz)"
)


def test_a_slash_in_a_contains_matcher_is_not_a_regex() -> None:
    """An unpaired slash stays data, so the group naming `ui` is still selected."""
    assert _predicate_arguments(CONTAINS_MATCHERS_AROUND_A_NAMED_BINARY) == [
        "ui",
        "~bar/baz",
    ]


def test_a_parenthesis_in_a_contains_matcher_is_data() -> None:
    """`~foo(` is one matcher, so the negated group closes before `binary(ui)`."""
    expression = "!(test(~foo( | binary(other))) | binary(ui)"
    assert _predicate_arguments(expression) == ["ui"]


COMMENT_BEFORE_THE_CONSTRUCTOR = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    let mut cmd = /* fixture */ Command::new("rustc");\n'
    '    cmd.arg("input.rs").status().unwrap();\n'
    "}\n"
)


def test_a_comment_before_the_constructor_still_binds_the_command(
    tmp_path: pathlib.Path,
) -> None:
    """Rust reads the comment as whitespace, so `cmd` is the bound command."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", COMMENT_BEFORE_THE_CONSTRUCTOR)
    assert ids(tmp_path) == {"NC-004"}


CARGO_LOOKUP_AS_THE_CONSTRUCTOR_ARGUMENT = (
    "use std::process::Command;\n"
    "#[test]\nfn builds() {\n"
    '    Command::new(std::env::var_os("CARGO").unwrap())\n'
    '        .arg("build")\n'
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_cargo_lookup_as_the_constructor_argument_is_read(
    tmp_path: pathlib.Path,
) -> None:
    """The window starts at the constructor, so its `build` launch is read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CARGO_LOOKUP_AS_THE_CONSTRUCTOR_ARGUMENT)
    assert ids(tmp_path) == {"NC-004"}


PARENTHESISED_ARM_EXPRESSION = (
    "use std::process::Command;\n"
    "fn run(callback: fn(&mut Command) -> usize) {\n"
    '    let mut command = Command::new("cargo");\n'
    "    let _ = match callback { configure => noop() + configure(&mut command) };\n"
    '    command.arg("metadata").status().unwrap();\n'
    "}\n"
    'fn configure(command: &mut Command) -> usize { command.arg("build"); 0 }\n'
    "fn noop() -> usize { 0 }\n"
)


def test_a_closed_call_does_not_end_the_match_arm(tmp_path: pathlib.Path) -> None:
    """The arm's pattern still binds `configure` after `noop()` has closed."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", PARENTHESISED_ARM_EXPRESSION)
    assert ids(tmp_path) == set()


LOOP_PATTERN_REBINDS_THE_PARAMETER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command, other: &mut Command) {\n"
    "    for (target,) in [(other,)] {\n"
    '        target.arg("build").status().unwrap();\n'
    "    }\n"
    "}\n"
    "fn run() {\n"
    '    let mut other = Command::new("echo");\n'
    '    let mut command = Command::new("cargo");\n'
    "    configure(&mut command, &mut other);\n"
    "}\n"
)


def test_a_loop_pattern_rebinding_the_parameter_is_not_spliced(
    tmp_path: pathlib.Path,
) -> None:
    """The loop's `target` is `other`, so its `build` launch is not the caller's."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", LOOP_PATTERN_REBINDS_THE_PARAMETER)
    assert ids(tmp_path) == set()


def test_an_async_closure_header_is_a_closure() -> None:
    """`async` qualifies the header, so the call inside it is deferred."""
    source = "let _deferred = async || { configure(&mut command); };"
    ((start, stop),) = closure_spans(source)
    assert start < source.index("configure(&mut command)") < stop


COMMENTED_BINDING_WITH_A_HELPER = (
    "use std::process::Command;\n"
    "fn probe_version() {\n"
    '    let mut command = /* fixture */ Command::new("rustc");\n'
    "    add_version(&mut command);\n"
    '    command.arg("input.rs").status().unwrap();\n'
    "}\n"
    "fn add_version(command: &mut Command) {\n"
    '    command.arg("--version");\n'
    "}\n"
)


def test_a_helper_of_a_comment_bound_command_is_spliced(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's `--version` is read, so the run is a probe, not a compile."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", COMMENTED_BINDING_WITH_A_HELPER)
    assert ids(tmp_path) == set()


SHORT_CIRCUITED_LAUNCH_THEN_A_BUILD = (
    "use std::process::Command;\n"
    "fn maybe_build(clean: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    clean && command.arg("metadata").output().is_ok();\n'
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_the_path_that_skips_a_short_circuited_launch_still_builds(
    tmp_path: pathlib.Path,
) -> None:
    """`clean == false` skips the metadata run, so the later `build` is read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SHORT_CIRCUITED_LAUNCH_THEN_A_BUILD)
    assert ids(tmp_path) == {"NC-004"}


CONDITIONAL_HELP_TOPIC = (
    "use std::process::Command;\n"
    "fn maybe_help(show: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if show {\n"
    '        command.args(["help", "build"]);\n'
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_conditional_help_topic_is_not_a_conditional_build(
    tmp_path: pathlib.Path,
) -> None:
    """`help` is first in its block, so `build` is its topic on that path."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_HELP_TOPIC)
    assert ids(tmp_path) == set()


CONDITIONAL_VALUE_OPTION_BEFORE_A_BUILD = (
    "use std::process::Command;\n"
    "fn build_with_color(verbose_color: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if verbose_color {\n"
    '        command.arg("--color");\n'
    "    }\n"
    '    command.args(["always", "build"]).status().unwrap();\n'
    "}\n"
)


def test_a_conditional_value_option_keeps_the_value_on_its_path(
    tmp_path: pathlib.Path,
) -> None:
    """`--color always build` builds when the option's block runs."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_VALUE_OPTION_BEFORE_A_BUILD)
    assert ids(tmp_path) == {"NC-004"}


DESTRUCTURED_LOCAL_COMMAND = (
    "use std::process::Command;\n"
    "fn build_test_binary(other: &mut Command) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    {\n"
    "        let (mut command,) = (other,);\n"
    '        command.arg("build");\n'
    "    }\n"
    '    command.arg("metadata").status().unwrap();\n'
    "}\n"
)


def test_a_destructured_local_command_shadows_only_inside_its_block(
    tmp_path: pathlib.Path,
) -> None:
    """The inner `build` belongs to `other`, so the outer command only reads."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", DESTRUCTURED_LOCAL_COMMAND)
    assert ids(tmp_path) == set()


@pytest.mark.parametrize("keyword", ["return", "break"])
def test_an_expression_introducing_keyword_opens_a_closure(keyword: str) -> None:
    """A closure may follow `return` or `break`, however the keyword ends."""
    source = f"{keyword} |command: &mut Command| {{ configure(command); }};"
    ((start, stop),) = closure_spans(source)
    assert start < source.index("configure(command)") < stop


def test_a_rejected_boolean_or_does_not_pair_with_a_later_closure() -> None:
    """The second pipe of `a || b` is not a header's opening pipe."""
    source = "let enabled = a || b; configure(command); let f = || ();"
    call = source.index("configure(command)")
    assert not any(start < call < stop for start, stop in closure_spans(source))


def test_a_shift_in_an_array_return_type_keeps_the_body_in_the_closure() -> None:
    """`4 >> 1` closes the array, not the closure's return type."""
    source = "let f = || -> [u8; 4 >> 1] { configure(command); };"
    ((start, stop),) = closure_spans(source)
    assert start < source.index("configure(command)") < stop


def test_a_turbofish_comma_keeps_the_expression_body_in_the_closure() -> None:
    """The comma of `::<u8, u16>` separates types, not statements."""
    source = 'let deferred = || consume::<u8, u16>(command.arg("build"));'
    ((start, stop),) = closure_spans(source)
    assert start < source.index("command.arg") < stop


CLOSURE_PARAMETER_AFTER_THE_CLOSURE = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let hook = |configure: fn(&mut Command)| {};\n"
    "    configure(&mut command);\n"
    "}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_closure_parameter_does_not_shadow_the_name_after_the_closure(
    tmp_path: pathlib.Path,
) -> None:
    """The closure has ended, so the later call reaches the free function."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CLOSURE_PARAMETER_AFTER_THE_CLOSURE)
    assert ids(tmp_path) == {"NC-004"}


CONDITIONAL_LET_BINDING = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let hook = |_command: &mut Command| {};\n"
    "    if let Some(configure) = Some(hook) {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "    configure(&mut command);\n"
    "}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_an_if_let_binding_ends_with_its_consequent(
    tmp_path: pathlib.Path,
) -> None:
    """The call after the conditional reaches the free function again."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", CONDITIONAL_LET_BINDING)
    assert ids(tmp_path) == {"NC-004"}


SELF_NAMED_INITIALIZER = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let configure = configure(&mut command);\n"
    "}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_binding_does_not_shadow_its_own_initializer(
    tmp_path: pathlib.Path,
) -> None:
    """The initializer call still resolves to the free function."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SELF_NAMED_INITIALIZER)
    assert ids(tmp_path) == {"NC-004"}


EMPTY_LOOP_THEN_A_BLOCK = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    "    let hooks: [(); 1] = [()];\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    for configure in hooks {}\n"
    "    {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_block_after_an_empty_loop_body_is_not_the_loop_body(
    tmp_path: pathlib.Path,
) -> None:
    """The loop binding has ended, so the later call reaches the helper."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", EMPTY_LOOP_THEN_A_BLOCK)
    assert ids(tmp_path) == {"NC-004"}


def test_a_filter_with_an_escape_reaches_the_filter_parser(
    tmp_path: pathlib.Path,
) -> None:
    r"""The TOML string keeps `\)` as filter data instead of rejecting it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", BUILD_TEST)
    put(
        tmp_path,
        ".config/nextest.toml",
        grouped_config(r"binary(ui) | test(~a\)b)"),
    )
    assert ids(tmp_path) == set()


RETURNING_ELSE_IF_THEN_A_SHARED_LAUNCH = (
    "use std::process::Command;\n"
    "fn build_test_binary(flag: bool, other: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if flag {\n"
    "    } else if other {\n"
    "        return;\n"
    "    } else {\n"
    '        command.arg("metadata");\n'
    "    }\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_returning_else_if_does_not_promote_the_final_else(
    tmp_path: pathlib.Path,
) -> None:
    """The first arm reaches the launch without the final arm's `metadata`."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", RETURNING_ELSE_IF_THEN_A_SHARED_LAUNCH)
    assert ids(tmp_path) == {"NC-004"}


GUARDED_CALLBACK_ONLY = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let hook = |_command: &mut Command| {};\n"
    "    if let Some(configure) = Some(hook) {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_guarded_callback_call_is_not_spliced(tmp_path: pathlib.Path) -> None:
    """The only call reaches the guarded binding, so the helper is not read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", GUARDED_CALLBACK_ONLY)
    assert ids(tmp_path) == set()


SELF_NAMED_REBINDING_INITIALIZER = (
    "use std::process::Command;\n"
    "fn rebuild() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    let command = command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_rebinding_initializer_is_read_before_the_shadow(
    tmp_path: pathlib.Path,
) -> None:
    """The initializer still runs the old command, so its `build` counts."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", SELF_NAMED_REBINDING_INITIALIZER)
    assert ids(tmp_path) == {"NC-004"}


def test_a_comparison_in_a_const_return_type_ends_the_closure() -> None:
    """The body closes at its brace, so the later launch is not hidden."""
    source = 'let f = || -> Flag<{ 1 < 2 }> { Flag }; command.arg("build").status();'
    body = source.index("Flag };")
    later = source.index("command.arg")
    ((start, stop),) = closure_spans(source)
    assert start < body < stop < later


def test_a_shift_in_a_turbofish_keeps_the_call_in_the_closure() -> None:
    """`4 >> 1` stays inside the type arguments, so the call is deferred."""
    source = 'let deferred = || consume::<[u8; 4 >> 1]>(command.arg("build").status());'
    ((start, stop),) = closure_spans(source)
    assert start < source.index("command.arg") < stop


def test_a_block_valued_iterator_is_not_the_loop_body(
    tmp_path: pathlib.Path,
) -> None:
    """The call reaches the loop binding, so the helper is not spliced."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", BLOCK_VALUED_LOOP_ITERATOR)
    assert ids(tmp_path) == set()


MATCH_GUARD_CALLS_THE_BOUND_CALLBACK = (
    "use std::process::Command;\n"
    "fn build_test_binary(callback: fn(&mut Command) -> bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    match callback {\n"
    "        configure if { configure(&mut command); false } => {}\n"
    "        _ => {}\n"
    "    }\n"
    '    command.arg("metadata").status().unwrap();\n'
    "}\n"
    "fn configure(command: &mut Command) -> bool {\n"
    '    command.arg("build");\n'
    "    true\n"
    "}\n"
)


def test_a_match_guard_call_reaches_the_bound_pattern(
    tmp_path: pathlib.Path,
) -> None:
    """An arm's pattern is in scope in its guard, so the helper is not read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", MATCH_GUARD_CALLS_THE_BOUND_CALLBACK)
    assert ids(tmp_path) == set()


def test_an_else_arm_opened_in_a_statement_holds_the_launch() -> None:
    """The arm's entry blocks leave out the arm the statement has closed."""
    source = '} else { if other { command.arg("build").status(); } }'
    masked = mask_literals(source)
    launch = masked.index(".status")
    statements: list[Statement] = []
    _record_statement(
        statements,
        Window(source, masked),
        _Placement((0, launch), 1, (100,)),
        launch,
    )
    assert statements[-1].launch_blocks == (7, 18)
    assert statements[-1].blocks == (7,)
    assert statements[-1].start_depth == 1


NEWLINE_BEFORE_A_FUNCTION_NAME = (
    "use std::process::Command;\n"
    "fn noop() {}\n"
    "fn\n"
    "run(configure: fn(&mut Command)) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_function_name_on_the_next_line_starts_a_scope(
    tmp_path: pathlib.Path,
) -> None:
    """`run` is the caller, so its parameter shadows the free function."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", NEWLINE_BEFORE_A_FUNCTION_NAME)
    assert ids(tmp_path) == set()


LAUNCH_BESIDE_A_CLOSURE = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    '    let _ = (|| { noop(); }, command.arg("metadata").status());\n'
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn noop() {}\n"
)


def test_a_launch_beside_a_closure_is_unconditional(
    tmp_path: pathlib.Path,
) -> None:
    """The tuple's second element runs at the outer depth, ending the read."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", LAUNCH_BESIDE_A_CLOSURE)
    assert ids(tmp_path) == set()


RETURNING_MIDDLE_ARM = (
    "use std::process::Command;\n"
    "fn build_test_binary(flag: bool, other: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if flag {\n"
    '        command.arg("metadata");\n'
    "    } else if other {\n"
    "        return;\n"
    "    } else {\n"
    "        return;\n"
    "    }\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
)


def test_a_returning_middle_arm_leaves_the_first_arm_launching(
    tmp_path: pathlib.Path,
) -> None:
    """The first arm is the only path left, so its `metadata` is given."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/common/mod.rs", RETURNING_MIDDLE_ARM)
    assert ids(tmp_path) == set()
