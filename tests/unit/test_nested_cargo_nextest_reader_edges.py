"""Spawn-reader edge cases for patterns, constructions and helper bodies."""

from __future__ import annotations

import typing as typ

from concordat.rules.nested_cargo_guards import (
    _condition_operand_start,
    _guard_body,
)
from concordat.rules.nested_cargo_match import in_match_pattern, match_arm_binds
from concordat.rules.nested_cargo_runs import _else_body_brace
from concordat.rules.nested_cargo_shadows import file_index, shadowed
from concordat.rules.rust_source import mask_literals
from tests.unit.nested_cargo_nextest_support import ids_for

if typ.TYPE_CHECKING:
    import pathlib


MATCH_OR_PATTERN_PIPE = (
    "use std::process::Command;\n"
    "fn run(flag: bool) {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    match flag {\n"
    '        | true | false => { cmd.arg("build").status().unwrap(); }\n'
    "    }\n"
    "}\n"
)


def test_a_match_or_pattern_pipe_is_not_a_closure(tmp_path: pathlib.Path) -> None:
    """The pattern's leading pipe does not defer the arm's launch as a closure."""
    assert ids_for(tmp_path, MATCH_OR_PATTERN_PIPE) == {"NC-004"}


MATCH_PIPE_BEFORE_A_LATER_CLOSURE = (
    "use std::process::Command;\n"
    "fn run(flag: bool) {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    match flag { | true => {} _ => {} }\n"
    '    let deferred = || cmd.arg("build").status().unwrap();\n'
    "    drop(deferred);\n"
    "}\n"
)


def test_a_match_pattern_pipe_does_not_hide_a_later_closure(
    tmp_path: pathlib.Path,
) -> None:
    """The later `||` is still a closure, so its launch is deferred."""
    assert ids_for(tmp_path, MATCH_PIPE_BEFORE_A_LATER_CLOSURE) == set()


SHORT_CIRCUIT_IN_AN_EARLIER_ARGUMENT = (
    "use std::process::Command;\n"
    "fn ready() -> bool { true }\n"
    'fn select<T>(_: bool, _: T) -> &\'static str { "echo" }\n'
    "fn run(flag: bool) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    drop(Command::new(select(\n"
    '        flag && ready(), cmd.arg("--version").get_program()\n'
    "    )));\n"
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_a_short_circuit_in_an_earlier_argument_does_not_guard_the_probe(
    tmp_path: pathlib.Path,
) -> None:
    """`--version` runs before the constructor, so the probe covers the launch."""
    assert ids_for(tmp_path, SHORT_CIRCUIT_IN_AN_EARLIER_ARGUMENT) == set()


SHORT_CIRCUIT_IN_AN_EARLIER_ARGUMENT_HELPER = (
    "use std::process::Command;\n"
    "fn flag() -> bool { true }\n"
    "fn ready() -> bool { true }\n"
    'fn select<T>(_: bool, _: T) -> &\'static str { "echo" }\n'
    "fn configure(target: &mut Command) {\n"
    "    drop(Command::new(select(\n"
    '        flag() && ready(), target.arg("--version").get_program()\n'
    "    )));\n"
    "}\n"
    "fn run() {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    configure(&mut cmd);\n"
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_a_helper_short_circuit_in_an_earlier_argument_keeps_the_probe(
    tmp_path: pathlib.Path,
) -> None:
    """The helper's earlier `&&` does not guard `target`'s `--version` probe."""
    assert ids_for(tmp_path, SHORT_CIRCUIT_IN_AN_EARLIER_ARGUMENT_HELPER) == set()


RANGE_CALL_IN_A_CONSTRUCTOR = (
    "use std::process::Command;\n"
    'fn select<T>(_: T) -> &\'static str { "echo" }\n'
    "fn configure(target: &mut Command) {\n"
    "    let _ = Command::new(select(\n"
    '        0..target.arg("build").get_args().count()\n'
    "    ));\n"
    "}\n"
    "fn run() {\n"
    '    let mut cmd = Command::new("cargo");\n'
    "    configure(&mut cmd);\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_a_range_receiver_after_a_constructor_keeps_the_build_call(
    tmp_path: pathlib.Path,
) -> None:
    """The `..` leaves `target` a plain receiver, so its `build` still counts."""
    assert ids_for(tmp_path, RANGE_CALL_IN_A_CONSTRUCTOR) == {"NC-004"}


OTHER_TARGET_ASSIGNMENT = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    "    let mut other_target = 0;\n"
    "    other_target = 1;\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "}\n"
)


def test_an_assignment_to_another_target_does_not_rebind_the_parameter(
    tmp_path: pathlib.Path,
) -> None:
    """`other_target` is a whole name, so the helper's later launch still counts."""
    assert ids_for(tmp_path, OTHER_TARGET_ASSIGNMENT) == {"NC-004"}


SHADOWING_LET_INITIALIZER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    let target = target.arg("build").status().unwrap();\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "}\n"
)


def test_a_shadowing_let_keeps_its_initializer_launch(
    tmp_path: pathlib.Path,
) -> None:
    """The initializer runs on the old receiver before the new name is bound."""
    assert ids_for(tmp_path, SHADOWING_LET_INITIALIZER) == {"NC-004"}


CONSTRUCTOR_GAP_JOIN = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    Command::new(if target.arg("build").get_args().len() > 0 {\n'
    '        "echo"\n'
    "    } else {\n"
    '        "git"\n'
    "    })\n"
    "    .status()\n"
    "    .unwrap();\n"
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_removed_constructor_text_leaves_adjacent_tokens_separate(
    tmp_path: pathlib.Path,
) -> None:
    """Blanked gaps keep `if` apart from `target`, so the build call survives."""
    assert ids_for(tmp_path, CONSTRUCTOR_GAP_JOIN) == {"NC-004"}


GENERIC_COMMA_IN_A_MATCH_ARM = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    let mut other = Command::new("git");\n'
    "    match Some(&mut other) {\n"
    '        Some(target) => inspect::<Vec<u8>, u16>(target.arg("build")),\n'
    "        None => {}\n"
    "    }\n"
    "}\n"
    "fn inspect<A, B>(_x: &mut Command) {}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_generic_argument_comma_keeps_the_match_binding(
    tmp_path: pathlib.Path,
) -> None:
    """`target` stays shadowed after `inspect::<Vec<u8>, u16>`.

    Its `build` is therefore not attributed to the caller's command.
    """
    assert ids_for(tmp_path, GENERIC_COMMA_IN_A_MATCH_ARM) == set()


def test_a_comma_after_a_generic_call_ends_the_match_arm() -> None:
    """The outer comma still closes the arm after its generic call."""
    source = (
        "match Some(target) { Some(target) => inspect::<Vec<u8>, u16>("
        'target.arg("metadata")), None => target.arg("build") }'
    )
    masked = mask_literals(source)
    first = masked.index("target.arg(")
    second = masked.index("target.arg(", first + 1)
    assert match_arm_binds(masked, "target", 0, first)
    assert not match_arm_binds(masked, "target", 0, second)


GENERIC_COMMA_WITH_SPACED_TURBOFISH = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    let mut other = Command::new("git");\n'
    "    match Some(&mut other) {\n"
    "        Some(target) => "
    'inspect:: <Vec<u8>, u16>(target.arg("build")),\n'
    "        None => {}\n"
    "    }\n"
    "}\n"
    "fn inspect<A, B>(_x: &mut Command) {}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_spaced_turbofish_still_hides_its_generic_comma(
    tmp_path: pathlib.Path,
) -> None:
    """`inspect:: <Vec<u8>, u16>` keeps the binding and ends at the call."""
    assert ids_for(tmp_path, GENERIC_COMMA_WITH_SPACED_TURBOFISH) == set()


def test_a_comma_after_a_spaced_generic_call_ends_the_arm() -> None:
    """Whitespace before `<` does not make the generic comma an arm boundary."""
    source = (
        "match Some(target) { Some(target) => inspect:: <Vec<u8>, u16>("
        'target.arg("metadata")), None => target.arg("build") }'
    )
    masked = mask_literals(source)
    first = masked.index("target.arg(")
    second = masked.index("target.arg(", first + 1)
    assert match_arm_binds(masked, "target", 0, first)
    assert not match_arm_binds(masked, "target", 0, second)


MATCH_BODY_BEFORE_IF_CLOSURE = (
    "use std::process::Command;\n"
    "fn work() {}\n"
    "fn run(flag: bool) {\n"
    '    let mut cmd = Command::new(env!("CARGO"));\n'
    "    match flag { true => {}, false => {} } if flag {\n"
    '        let deferred = || cmd.arg("build").status().unwrap();\n'
    "        drop(deferred);\n"
    "    }\n"
    "    cmd.status().unwrap();\n"
    "}\n"
)


def test_an_earlier_match_body_is_not_later_ifs_match_body(
    tmp_path: pathlib.Path,
) -> None:
    """The closure inside the later `if` stays a closure, not a pattern."""
    assert ids_for(tmp_path, MATCH_BODY_BEFORE_IF_CLOSURE) == set()


def test_match_ownership_keeps_scrutinee_blocks_and_rejects_later_ifs() -> None:
    """Only a brace that is the match body opens a pattern scope."""
    pattern_source = "match { value() } { | true | false => {} }"
    masked_pattern = mask_literals(pattern_source)
    assert in_match_pattern(masked_pattern, masked_pattern.index("|"))

    closure_source = (
        "match flag { true => {}, false => {} } if flag { let f = || work(); }"
    )
    masked_closure = mask_literals(closure_source)
    assert not in_match_pattern(masked_closure, masked_closure.index("||"))


def test_match_ownership_accepts_an_adjacent_scrutinee_block() -> None:
    """A block scrutinee directly after `match` still opens pattern scope."""
    source = "match{true}{ |true | false => () }"
    masked = mask_literals(source)
    assert in_match_pattern(masked, masked.index("|"))


MATCH_ARM_BLOCK_SCRUTINEES = (
    (
        'match { Some(target) } { Some(target) => target.arg("metadata"), '
        'None => target.arg("build") }'
    ),
    (
        'match{Some(target)}{ Some(target) => target.arg("metadata"), '
        'None => target.arg("build") }'
    ),
)


def test_match_arm_binds_keeps_spaced_and_adjacent_block_scrutinees() -> None:
    """Both block-scrutinee spellings keep the arm's binding in scope."""
    for source in MATCH_ARM_BLOCK_SCRUTINEES:
        masked = mask_literals(source)
        first = masked.index("target.arg(")
        second = masked.index("target.arg(", first + 1)
        assert match_arm_binds(masked, "target", 0, first)
        assert not match_arm_binds(masked, "target", 0, second)


UNSAFE_BLOCK_SCRUTINEE = (
    'match unsafe { Some(target) } { Some(target) => target.arg("metadata"), '
    'None => target.arg("build") }'
)


def test_match_ownership_accepts_keyword_prefixed_scrutinee_blocks() -> None:
    """Keyword-prefixed block scrutinees still open the pattern scope."""
    patterns = (
        "match unsafe { true } { |true | false => () }",
        "match async move { true } { |true | false => () }",
        "match const { true } { |true | false => () }",
        "match loop { break true; } { |true | false => () }",
    )
    for pattern in patterns:
        masked_pattern = mask_literals(pattern)
        assert in_match_pattern(masked_pattern, masked_pattern.index("|"))

    masked = mask_literals(UNSAFE_BLOCK_SCRUTINEE)
    first = masked.index("target.arg(")
    second = masked.index("target.arg(", first + 1)
    assert match_arm_binds(masked, "target", 0, first)
    assert not match_arm_binds(masked, "target", 0, second)


MATCH_UNSAFE_SCRUTINEE_SHADOW = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn noop(_target: &mut Command) {}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    let _ = match unsafe { Some(noop as fn(&mut Command)) } {\n"
    "        Some(configure) => configure(&mut command),\n"
    "        None => {}\n"
    "    };\n"
    "}\n"
)


def test_a_keyword_prefixed_match_scrutinee_keeps_the_arm_binding(
    tmp_path: pathlib.Path,
) -> None:
    """The bound callback is not attributed to the same-named free helper."""
    assert ids_for(tmp_path, MATCH_UNSAFE_SCRUTINEE_SHADOW) == set()


LET_CHAIN_DESTRUCTURED_SHADOW = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn noop(_target: &mut Command) {}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if let Some(_) = Some(())\n"
    "        && let Some(configure) = Some(noop as fn(&mut Command))\n"
    "    {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_destructured_let_chain_binding_shadows_in_the_guarded_block(
    tmp_path: pathlib.Path,
) -> None:
    """`&& let Some(configure) = ..` does not attribute the callback to `fn`."""
    assert ids_for(tmp_path, LET_CHAIN_DESTRUCTURED_SHADOW) == set()


LET_CHAIN_PLAIN_SHADOW = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn noop(_target: &mut Command) {}\n"
    "fn run(ready: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if ready && let configure = noop as fn(&mut Command) {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_plain_let_chain_binding_shadows_in_the_guarded_block(
    tmp_path: pathlib.Path,
) -> None:
    """A plain chained `let` binds inside the condition's guarded block."""
    assert ids_for(tmp_path, LET_CHAIN_PLAIN_SHADOW) == set()


def test_a_let_chain_binding_shadows_later_condition_operands() -> None:
    """Plain and destructuring `let` chains govern later operands and body."""
    sources = [
        "fn run() { if let configure = noop && configure() { configure(); } }",
        (
            "fn run() { if let Some(configure) = Some(noop) && configure() "
            "{ configure(); } }"
        ),
        (
            "fn run() { if let Some(_) = Some(()) && let Some(configure) = "
            "Some(noop) && configure() { configure(); } }"
        ),
        (
            "fn run() { if let Some(configure) = Some(noop) "
            "&& { configure(); true } { configure(); } }"
        ),
    ]
    for source in sources:
        masked = mask_literals(source)
        index = file_index(masked)
        first = masked.index("configure()")
        second = masked.index("configure()", first + 1)
        assert shadowed(masked, "configure", first, index)
        assert shadowed(masked, "configure", second, index)


UNSAFE_BLOCK_LET_CHAINS = (
    (
        "fn run(ready: bool) { if ready && let Some(configure) = "
        "unsafe { Some(noop) } && configure() { configure(); } }"
    ),
    (
        "fn run(ready: bool) { if ready && let configure = "
        "unsafe { noop } && configure() { configure(); } }"
    ),
    (
        "fn run(ready: bool) { while ready && let Some(configure) = "
        "unsafe { Some(noop) } && configure() { configure(); break; } }"
    ),
    (
        "fn run(ready: bool) { while ready && let configure = "
        "unsafe { noop } && configure() { configure(); break; } }"
    ),
    (
        "fn run(ready: bool) { if ready && let Some(configure) = "
        "async move { Some(noop) } && configure() { configure(); } }"
    ),
)


def test_unsafe_block_let_chains_shadow_later_operands_and_body() -> None:
    """`unsafe { .. }` initializers stay initializers in if and while chains."""
    for source in UNSAFE_BLOCK_LET_CHAINS:
        masked = mask_literals(source)
        index = file_index(masked)
        first = masked.index("configure()")
        second = masked.index("configure()", first + 1)
        assert shadowed(masked, "configure", first, index)
        assert shadowed(masked, "configure", second, index)


LET_CHAIN_UNSAFE_BLOCK_SHADOW = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn noop(_target: &mut Command) {}\n"
    "fn run(ready: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if ready && let Some(configure) = "
    "unsafe { Some(noop as fn(&mut Command)) } {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "    while ready && let Some(configure) = "
    "unsafe { Some(noop as fn(&mut Command)) } {\n"
    "        configure(&mut command);\n"
    "        break;\n"
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_an_unsafe_block_let_chain_binding_shadows_in_if_and_while(
    tmp_path: pathlib.Path,
) -> None:
    """The callback inside `unsafe { .. }` is not attributed to the free helper."""
    assert ids_for(tmp_path, LET_CHAIN_UNSAFE_BLOCK_SHADOW) == set()


GUARD_NESTED_IF_INITIALIZER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn noop(_target: &mut Command) {}\n"
    "fn run(ready: bool, other: bool) {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if let Some(configure) =\n"
    "        if ready && other {\n"
    "            Some(noop as fn(&mut Command))\n"
    "        } else {\n"
    "            None\n"
    "        }\n"
    "    {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_a_nested_if_guard_initializer_keeps_the_outer_body(
    tmp_path: pathlib.Path,
) -> None:
    """The consequent braces belong to the initializer, not the guard body."""
    assert ids_for(tmp_path, GUARD_NESTED_IF_INITIALIZER) == set()


def test_a_nested_if_initializer_is_not_the_guard_body() -> None:
    """The outer block, after both branches, is the guard body."""
    source = (
        "if let Some(configure) = "
        "if ready && other { Some(noop) } else { None } "
        "{ configure(&mut command); }"
    )
    masked = mask_literals(source)
    binder = masked.index("Some(configure) =") + len("Some(configure) =")
    guard = _guard_body(masked, binder)
    assert guard is not None
    assert masked[guard + 1 :].lstrip().startswith("configure(&mut")


PREFIX_BORROW_GUARD_INITIALIZER = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    '    target.arg("build").status().unwrap();\n'
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    if let configure = &&configure(&mut command) {\n"
    "        let _ = configure;\n"
    "    }\n"
    "    command.status().unwrap();\n"
    "}\n"
)


def test_prefix_borrowing_in_a_guard_initializer_keeps_the_helper_call(
    tmp_path: pathlib.Path,
) -> None:
    """`&&` borrowing the initializer is not a let-chain separator."""
    assert ids_for(tmp_path, PREFIX_BORROW_GUARD_INITIALIZER) == {"NC-004"}


def test_prefix_borrowing_in_a_guard_initializer_leaves_the_call_before_scope() -> None:
    """Later operands start after the whole borrowed initializer."""
    source = "if let configure = &&configure(&mut command) { configure(&mut command); }"
    masked = mask_literals(source)
    binder = masked.index("configure =") + len("configure =")
    guard = _guard_body(masked, binder)
    assert guard is not None
    assert _condition_operand_start(masked, binder) == guard
    assert masked.index("configure(&mut") < guard


def test_a_long_else_if_condition_chain_is_declined() -> None:
    """Deeply nested conditions return -1 instead of recursing forever."""
    chains = (
        "else if " + "if b { true } else " * 2000 + "{ false } { work(); }",
        "else if "
        + "if " * 2000
        + "b"
        + " { true } else { false }" * 2000
        + " { work(); }",
    )
    for source in chains:
        after = source.index("else") + len("else")
        assert _else_body_brace(source, after, is_if=True) == -1


HELPER_INITIALIZER_WITH_LATER_CALL = (
    "use std::process::Command;\n"
    "fn configure(target: &mut Command) {\n"
    "    {\n"
    "        let mut target = {\n"
    '            target.arg("--quiet");\n'
    '            Command::new("echo")\n'
    "        };\n"
    '        target.arg("build").status().unwrap();\n'
    "    }\n"
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    configure(&mut command);\n"
    '    command.arg("metadata").status().unwrap();\n'
    "}\n"
)


def test_a_shadowing_initializer_stops_before_calls_on_the_new_binding(
    tmp_path: pathlib.Path,
) -> None:
    """`target.arg("build")` after the new `target` is not the caller's cmd."""
    assert ids_for(tmp_path, HELPER_INITIALIZER_WITH_LATER_CALL) == set()


HELPER_INITIALIZER_IN_BRANCH = (
    "use std::process::Command;\n"
    "fn configure(probe: bool, target: &mut Command) {\n"
    "    if probe {\n"
    '        let target = target.arg("--version");\n'
    "    }\n"
    "}\n"
    "fn run() {\n"
    '    let mut command = Command::new("rustc");\n'
    "    configure(true, &mut command);\n"
    '    command.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_a_shadowing_initializer_keeps_its_enclosing_branch(
    tmp_path: pathlib.Path,
) -> None:
    """The guarded `--version` leaves the compiling path when `probe` is false."""
    assert ids_for(tmp_path, HELPER_INITIALIZER_IN_BRANCH) == {"NC-004"}


NESTED_IF_CONDITION_ELSE_CHAIN = (
    "use std::process::Command;\n"
    "fn run(b: bool) {\n"
    '    let mut cmd = Command::new("rustc");\n'
    "    if b {\n"
    '        cmd.arg("-V");\n'
    "    } else if if b { true } else { false } {\n"
    '        cmd.arg("--version");\n'
    "    } else {\n"
    '        cmd.arg("-vV");\n'
    "    }\n"
    '    cmd.arg("main.rs").status().unwrap();\n'
    "}\n"
)


def test_a_nested_if_condition_keeps_the_arm_chain(tmp_path: pathlib.Path) -> None:
    """The inner `else` belongs to the condition, not the outer arm chain."""
    assert ids_for(tmp_path, NESTED_IF_CONDITION_ELSE_CHAIN) == set()
