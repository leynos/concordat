"""Spawn-reader edge cases for chains, scopes and bindings."""

from __future__ import annotations

import typing as typ

from concordat.rules.nested_cargo_syntax import generic_arguments_end
from concordat.rules.nested_cargo_words import _literal_word
from tests.unit.nested_cargo_nextest_support import ids_for

if typ.TYPE_CHECKING:
    import pathlib


PLAIN_GUARD_BINDING_INITIALIZER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn noop(_target: &mut Command) {}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if let configure = { noop as fn(&mut Command) } {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_plain_guard_binding_shadows_from_the_body_not_its_initializer(
    tmp_path: pathlib.Path,
) -> None:
    """The initializer block is not the guard body, so the callback shadows."""
    assert ids_for(tmp_path, PLAIN_GUARD_BINDING_INITIALIZER) == set()


CURRENT_DIR_BLOCK_ARGUMENT = (
    "use std::process::Command;\n"
    "fn run() {\n"
    '    Command::new("cargo")\n'
    '        .current_dir({ let dir = "."; dir })\n'
    '        .arg("build")\n'
    "        .status()\n"
    "        .unwrap();\n"
    "}\n"
)


def test_a_semicolon_in_a_builder_block_argument_keeps_the_chain(
    tmp_path: pathlib.Path,
) -> None:
    """The block's `;` belongs to `current_dir`'s argument, not the statement."""
    assert ids_for(tmp_path, CURRENT_DIR_BLOCK_ARGUMENT) == {"NC-004"}


IF_CONDITION_BEFORE_A_LAUNCH = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    if a && b {}\n"
    '    cmd.arg("--version").status().unwrap();\n'
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_an_if_condition_ends_the_short_circuit_operand(
    tmp_path: pathlib.Path,
) -> None:
    """The launch after the `if` runs unconditionally, so `--version` is a probe."""
    assert ids_for(tmp_path, IF_CONDITION_BEFORE_A_LAUNCH) == set()


CHAIN_ENV_GUARD = (
    "use std::process::Command;\n"
    "fn run(ready: bool) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    let _ = ready\n"
    '        && cmd.env("X", "Y").arg("--version").get_args().next().is_some();\n'
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_an_enclosing_short_circuit_crosses_earlier_chained_calls(
    tmp_path: pathlib.Path,
) -> None:
    """`ready` guards the whole chain, so the guarded probe cannot excuse `main.rs`."""
    assert ids_for(tmp_path, CHAIN_ENV_GUARD) == {"NC-004"}


SHORT_CIRCUIT_INSIDE_AN_EARLIER_CHAIN_ARGUMENT = (
    "use std::process::Command;\n"
    "fn run(ready: bool, other: bool) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    '    cmd.env("X", (ready && other).to_string())\n'
    '        .arg("--version")\n'
    "        .status()\n"
    "        .unwrap();\n"
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_a_short_circuit_inside_an_earlier_chain_argument_is_skipped(
    tmp_path: pathlib.Path,
) -> None:
    """The `&&` belongs to `env`'s argument, so `--version` still runs."""
    assert ids_for(tmp_path, SHORT_CIRCUIT_INSIDE_AN_EARLIER_CHAIN_ARGUMENT) == set()


ELSE_IF_CONDITION_BLOCK = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    if a {\n"
    '        cmd.arg("--version");\n'
    "    } else if ({ b }) {\n"
    '        cmd.arg("-vV");\n'
    "    } else {\n"
    '        cmd.arg("--version");\n'
    "    }\n"
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_an_else_if_condition_block_is_not_the_arm_body(
    tmp_path: pathlib.Path,
) -> None:
    """Every arm supplies a version flag, so the shared launch is a probe."""
    assert ids_for(tmp_path, ELSE_IF_CONDITION_BLOCK) == set()


ELSE_IF_PARENTHESIZED_CONDITION_NO_SPACE = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    if a {\n"
    '        cmd.arg("--version");\n'
    "    } else if ({ b }){\n"
    '        cmd.arg("-vV");\n'
    "    } else {\n"
    '        cmd.arg("--version");\n'
    "    }\n"
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_an_else_if_grouped_condition_without_spacing_keeps_the_body(
    tmp_path: pathlib.Path,
) -> None:
    """The body brace immediately after the grouped condition is still the body."""
    assert ids_for(tmp_path, ELSE_IF_PARENTHESIZED_CONDITION_NO_SPACE) == set()


ELSE_IF_BARE_CONDITION_NO_SPACE = (
    "use std::process::Command;\n"
    "fn run(a: bool, b: bool) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    if a {\n"
    '        cmd.arg("--version");\n'
    "    } else if { b }{\n"
    '        cmd.arg("-vV");\n'
    "    } else {\n"
    '        cmd.arg("--version");\n'
    "    }\n"
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_an_else_if_bare_condition_without_spacing_keeps_the_body(
    tmp_path: pathlib.Path,
) -> None:
    """A bare condition block followed immediately by the body pairs correctly."""
    assert ids_for(tmp_path, ELSE_IF_BARE_CONDITION_NO_SPACE) == set()


NEWLINE_MUT_BINDING = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build");\n'
    "    target.status().unwrap();\n"
    "}\n"
    "fn run() {\n"
    "    let mut\n"
    '    cmd = Command::new("cargo");\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_binding_split_across_lines_still_names_the_command(
    tmp_path: pathlib.Path,
) -> None:
    """`let mut` on one line and `cmd = ..` on the next is one binding."""
    assert ids_for(tmp_path, NEWLINE_MUT_BINDING) == {"NC-004"}


GENERIC_TUPLE_CHAIN = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build");\n'
    "}\n"
    "fn run() {\n"
    "    trait OwnedArgs {\n"
    "        fn owned_args<A, B>(self, _: A) -> Self;\n"
    "    }\n"
    "    impl OwnedArgs for Command {\n"
    "        fn owned_args<A, B>(self, _: A) -> Self { self }\n"
    "    }\n"
    "    let mut cmd = (\n"
    '        Command::new("cargo").owned_args::<Vec<&str>, &str>(Vec::new())\n'
    "    );\n"
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_generic_argument_comma_does_not_make_the_binding_a_tuple(
    tmp_path: pathlib.Path,
) -> None:
    """A nested generic comma stays inside type arguments, not a tuple."""
    assert ids_for(tmp_path, GENERIC_TUPLE_CHAIN) == {"NC-004"}


def test_generic_arguments_end_closes_only_the_outermost_turbofish() -> None:
    """Nested generics, arrows, shifts and const blocks keep the outer close."""
    sources = [
        "consume::<Vec<&str>, &str>(x)",
        "consume::<Vec<u8>, u16>(x)",
        "consume::<fn() -> Vec<u8>, [u8; 4 >> 1]>(x)",
        "consume::<Flag<{ 1 < 2 }>, u8>(x)",
    ]
    for source in sources:
        after_open = source.index("::<") + 3
        assert generic_arguments_end(source, after_open) == source.index("(x)")
    unclosed = "consume::<Vec<u8>, &str"
    assert generic_arguments_end(unclosed, unclosed.index("::<") + 3) is None


def test_malformed_string_escapes_are_not_decoded() -> None:
    r"""Rust rejects `\xFF` and `\u{_62}`, so no word is invented from them."""
    assert _literal_word(r'"\xFF"') is None
    assert _literal_word(r'"\u{_62}"') is None
    assert _literal_word(r'"\x62"') == "b"
    assert _literal_word(r'"\u{6_2}"') == "b"
    assert _literal_word(r'"\u{62_}"') == "b"


GENERIC_TUPLE_CHAIN_SPACED = GENERIC_TUPLE_CHAIN.replace(
    "owned_args::<Vec<&str>, &str>", "owned_args:: <Vec<&str>, &str>"
)


def test_a_spaced_turbofish_keeps_a_grouped_chain_from_reading_as_a_tuple(
    tmp_path: pathlib.Path,
) -> None:
    """Whitespace before `<` still hides the generic comma from the tuple test."""
    assert ids_for(tmp_path, GENERIC_TUPLE_CHAIN_SPACED) == {"NC-004"}
