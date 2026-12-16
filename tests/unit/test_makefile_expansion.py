"""Specify the Make variable expansion the envelope builders share."""

from __future__ import annotations

import typing as typ

import pytest

if typ.TYPE_CHECKING:
    from concordat.rules.makefile_facts import MakeVariable

from concordat.rules.makefile_expansion import (
    SHELL_DOLLAR,
    Assignments,
    expand,
    shown,
    single_assignments,
)
from concordat.rules.makefile_tool_paths import read_tool_paths


def _variable(
    name: str,
    value: str,
    *,
    operator: str = "=",
    **extra: object,
) -> MakeVariable:
    """Return a variable as `makeutil` reports it.

    `extra` carries the shape flags a test needs (`conditions`, `define_block`),
    so adding one does not widen this helper's signature.

    Returns
    -------
    MakeVariable
        The variable as `makeutil` reports it.
    """
    conditions = typ.cast("list[object] | None", extra.get("conditions"))
    return typ.cast(
        "MakeVariable",
        {
            "name": name,
            "raw_value": value,
            "conditions": conditions or [],
            "define_block": bool(extra.get("define_block")),
            "operator": operator,
        },
    )


def test_a_single_plain_assignment_is_kept() -> None:
    """One unconditional assignment has one value to substitute."""
    values = single_assignments([_variable("A", "x")])

    assert values == {"A": "x"}


def test_ambiguous_assignments_are_left_out() -> None:
    """Twice assigned, conditional and `define` variables have no one value."""
    values = single_assignments([
        _variable("TWICE", "a"),
        _variable("TWICE", "b"),
        _variable("COND", "c", conditions=[{"kind": "ifeq"}]),
        _variable("DEF", "d", define_block=True),
    ])

    assert values == {}


def test_an_escaped_hash_in_a_value_is_a_hash() -> None:
    r"""Make reads `\#` in a variable's value as `#`."""
    values = single_assignments([_variable("A", "x\\#y")])

    assert values == {"A": "x#y"}


def test_nested_references_settle() -> None:
    """A value that names another variable resolves through it."""
    result = expand("$(A) end", {"A": "$(B) mid", "B": "start"})

    assert (result.text, result.is_resolved) == ("start mid end", True)


def test_an_unknown_reference_is_unresolved() -> None:
    """A reference with no one value stays, and is flagged."""
    result = expand("run $(MISSING)", {})

    assert (result.text, result.is_resolved) == ("run $(MISSING)", False)


def test_a_cycle_ends_unresolved() -> None:
    """A self-referencing variable never settles."""
    assert expand("$(A)", {"A": "$(A)"}).is_resolved is False


def test_a_shell_dollar_survives_as_a_placeholder() -> None:
    """`$$` is a shell dollar, kept apart from Make references."""
    result = expand("echo $$HOME", {})

    assert SHELL_DOLLAR in result.text
    assert shown(result.text) == "echo $HOME"
    assert result.is_resolved is True


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$(dir src/a.py)", "src/"),
        ("$(dir a.py)", "./"),
        ("$(notdir src/a.py)", "a.py"),
        ("$(lastword a b c)", "c"),
        ("$(firstword a b c)", "a"),
        ("$(abspath ./x/../y)", "y"),
        ("$(strip a  b)", "a b"),
    ],
)
def test_the_file_name_functions_are_evaluated(text: str, expected: str) -> None:
    """The text functions that build file names are evaluated."""
    assert expand(text, {}).text == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$(filter-out --all-targets,--all-targets --all-features)", "--all-features"),
        ("$(filter-out a b,a b c d)", "c d"),
        ("$(filter-out --x,--y --z)", "--y --z"),
        ("$(filter-out %.rs,a.rs b.toml c.rs)", "b.toml"),
        ("$(filter-out a,)", ""),
    ],
)
def test_filter_out_drops_the_words_its_patterns_match(
    text: str, expected: str
) -> None:
    """`filter-out` keeps the words no pattern matches, `%` standing for any run."""
    result = expand(text, {})
    assert result.text == expected
    assert result.is_resolved is True


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$(filter --all-features,--all-targets --all-features)", "--all-features"),
        ("$(filter --a --b,--a --c --b)", "--a --b"),
        ("$(filter --features=%,--all-features --features=x)", "--features=x"),
        ("$(filter --x,--y)", ""),
    ],
)
def test_filter_keeps_the_words_its_patterns_match(text: str, expected: str) -> None:
    """`filter` keeps the words some pattern matches, `%` standing for any run."""
    result = expand(text, {})
    assert result.text == expected
    assert result.is_resolved is True


def test_filter_reads_a_variable_it_is_given() -> None:
    """A recursive variable settles through `filter` and the one it names."""
    values = {
        "WARM": "$(filter --all-features,$(FLAGS))",
        "FLAGS": "--all-targets --all-features",
    }
    assert expand("cargo test $(WARM)", values).text == "cargo test --all-features"


def test_filter_out_reads_a_variable_it_is_given() -> None:
    """A variable in the text settles before `filter-out` reads it."""
    values = {"FLAGS": "--all-targets --all-features"}
    assert expand("$(filter-out --all-targets,$(FLAGS))", values).text == (
        "--all-features"
    )


def test_a_filter_out_with_an_unresolved_reference_stays_unresolved() -> None:
    """The words a reference may add are unknown, so the call is left alone."""
    assert expand("$(filter-out a,$(UNKNOWN))", {}).is_resolved is False


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$(addprefix --exclude ,a b)", "--exclude a --exclude b"),
        ("$(addprefix -p ,a)", "-p a"),
        ("$(addsuffix .rs,a b)", "a.rs b.rs"),
        (
            "--workspace $(addprefix --exclude ,a b)",
            "--workspace --exclude a --exclude b",
        ),
    ],
)
def test_the_affix_functions_are_evaluated(text: str, expected: str) -> None:
    """`addprefix` and `addsuffix` keep the affix as written, spaces included."""
    assert expand(text, {}).text == expected


def test_an_affix_over_a_variable_settles_once_the_variable_does() -> None:
    """The words an affix call decorates may come from a variable."""
    result = expand("$(addprefix -p ,$(CRATES))", {"CRATES": "a b"})

    assert (result.text, result.is_resolved) == ("-p a -p b", True)


def test_an_affix_over_an_unknown_variable_stays_unresolved() -> None:
    """An unset variable inside the call leaves the whole call unresolved."""
    result = expand("$(addprefix -p ,$(UNSET))", {})

    assert result.is_resolved is False


def test_an_error_only_guard_expands_to_nothing() -> None:
    """`$(if COND,$(error ...))` either aborts Make or adds no text."""
    guard = (
        "$(if $(or $(strip $(T)),$(findstring --x,$(F) $(G))),"
        "$(error use cargo directly, or unset T))"
    )
    result = expand("$(GUARD)RUSTFLAGS=-Dw cargo test", {"GUARD": guard})

    assert (result.text, result.is_resolved) == ("RUSTFLAGS=-Dw cargo test", True)


@pytest.mark.parametrize(
    "guard",
    [
        "$(if $(T),$(error no),yes)",
        "$(if $(T),echo hi)",
        "$(if $(T),$(error no) and more)",
        # `$(error)` with no text is a reference to a variable named `error`.
        "$(if yes,$(error))",
        # A condition that can redefine a variable the recipe then uses.
        "$(if $(eval CMD := cargo test),$(error stop))",
        "$(if $(shell touch x),$(error stop))",
        "$(if $(file >x,y),$(error stop))",
    ],
)
def test_a_guard_with_other_text_stays_unresolved(guard: str) -> None:
    """Only a guard whose sole branch is an error is empty; the rest is unread."""
    assert expand(f"{guard} cargo test", {}).is_resolved is False


def test_a_guard_condition_that_reaches_eval_through_a_variable_stays_unresolved() -> (
    None
):
    """A known variable in the condition is looked through for side effects."""
    values = {"SETUP": "$(eval CMD := cargo test)"}

    result = expand("$(if $(SETUP),$(error stop))go", values)

    assert result.is_resolved is False


def test_a_substitution_reference_is_looked_through() -> None:
    """`$(SETUP:x=y)` expands SETUP, so SETUP's eval is part of the condition."""
    values = Assignments({"SETUP": "$(eval CMD := cargo test)"}, ["SETUP", "CMD"])

    result = expand("$(if $(SETUP:x=y),$(error stop))go", values)

    assert result.is_resolved is False


def test_a_guard_naming_an_unfollowable_assignment_stays_unresolved() -> None:
    """A variable the Makefile assigns twice has no one value to prove pure."""
    values = Assignments({}, ["SETUP", "SETUP"])

    assert expand("$(if $(SETUP),$(error stop))go", values).is_resolved is False


def test_a_guard_condition_through_a_deep_chain_stays_unresolved() -> None:
    """A chain of variables longer than the passes cannot be proved pure."""
    chain = {f"V{index}": f"$(V{index + 1})" for index in range(20)}
    chain["V20"] = "$(eval X := 1)"

    result = expand("$(if $(V0),$(error stop))go", Assignments(chain, list(chain)))

    assert result.is_resolved is False


def test_mismatched_delimiters_are_not_a_reference() -> None:
    """`$(X}Y)` names the variable `X}Y`, which the reader does not follow."""
    values = Assignments({"X}Y": "$(eval CMD := cargo test)"}, ["X}Y", "CMD"])

    assert expand("$(if $(X}Y),$(error stop))go", values).is_resolved is False


def test_a_later_pass_does_not_repair_a_mismatched_reference() -> None:
    """`$(X}Y)` must stay as written; reading it as `$(X` plus `Y)` would drop it."""
    values = Assignments(
        {"X": "(", "X}Y": "$(eval CMD := cargo test)", "CMD": "echo safe"},
        ["X", "X}Y", "CMD"],
    )

    result = expand("$(if $(X}Y),$(error stop))$(CMD)", values)

    assert result.is_resolved is False


def test_a_kept_guard_is_not_judged_again_after_substitution() -> None:
    """Substituting into a computed name must not make a kept guard look pure."""
    values = Assignments(
        {"X": "", "Y": ")(", "X)(": "$(eval CMD := cargo test)", "CMD": "echo safe"},
        ["X", "Y", "X)(", "CMD"],
    )

    result = expand("$(if $(X$(Y)),$(error stop))$(CMD)", values)

    assert result.is_resolved is False


def test_a_builtin_the_makefile_assigns_twice_is_not_provably_pure() -> None:
    """A built-in name the Makefile reassigns ambiguously is the Makefile's own."""
    values = Assignments({}, ["CURDIR", "CURDIR"])

    assert expand("$(if $(CURDIR),$(error stop))go", values).is_resolved is False


def test_a_single_character_reference_is_followed() -> None:
    """`$X` is a reference to the variable `X`; its eval must be seen."""
    values = Assignments({"X": "$(eval CMD := cargo test)"}, ["X", "CMD"])

    assert expand("$(if $X,$(error stop))go", values).is_resolved is False


def test_an_eval_nested_in_a_substitution_operand_is_seen() -> None:
    """The operand of `$(A:...=x)` is expanded first, so a function there runs."""
    values = Assignments({"SETUP": "text"}, ["SETUP", "CMD"])
    condition = "$(filter never,$(SETUP:$(eval CMD := cargo test)=x))"

    assert expand(f"$(if {condition},$(error stop))go", values).is_resolved is False


def test_a_variable_inside_a_substitution_operand_is_not_provably_pure() -> None:
    """`$(SETUP:$(X)=x)` expands `$(X)` first; the guard is not dropped."""
    values = Assignments(
        {"SETUP": "text", "X": "$(eval CMD := cargo test)"}, ["SETUP", "X", "CMD"]
    )
    condition = "$(filter never,$(SETUP:$(X)=x))"

    assert expand(f"$(if {condition},$(error stop))go", values).is_resolved is False


def test_a_variable_name_with_a_comma_is_not_provably_pure() -> None:
    """Make allows `SET,UP`; the reader does not follow it, so it keeps the guard."""
    values = Assignments({"SET,UP": "$(eval CMD := cargo test)"}, ["SET,UP", "CMD"])

    assert expand("$(if $(SET,UP),$(error stop))go", values).is_resolved is False


def test_a_hyphenated_variable_name_is_followed() -> None:
    """Make allows `SET-UP`; its eval must not slip past the purity check."""
    values = Assignments({"SET-UP": "$(eval CMD := cargo test)"}, ["SET-UP", "CMD"])

    result = expand("$(if $(SET-UP),$(error stop))go", values)

    assert result.is_resolved is False


def test_a_guard_on_an_environment_variable_is_dropped() -> None:
    """A variable the Makefile never assigns is data, not code."""
    values = Assignments({"FLAGS": "-q"}, ["FLAGS"])

    result = expand("$(if $(CARGO_BUILD_TARGET)$(FLAGS),$(error stop))go", values)

    assert (result.text, result.is_resolved) == ("go", True)


def test_make_builtins_are_known() -> None:
    """`$(MAKE)` and `$(MAKEFILE_LIST)` name the root Makefile's own run."""
    assert expand("$(MAKE) x $(MAKEFILE_LIST)", {}).text == "make x Makefile"


def _read(*variables: MakeVariable) -> dict[str, str]:
    """Return the tool-path reading of *variables* as a plain mapping."""
    return dict(read_tool_paths(single_assignments(list(variables))))


def test_a_uv_search_reads_as_uv() -> None:
    """A `$(if $(wildcard ...))` whose branches both end in `uv` is `uv`."""
    values = _read(
        _variable(
            "UV", "$(if $(wildcard $(HOME)/.local/bin/uv),$(HOME)/.local/bin/uv,uv)"
        )
    )

    assert values == {"UV": "uv"}


def test_a_plain_path_variable_keeps_its_path() -> None:
    """Only a search is read; a path a recipe may use as a path is untouched."""
    values = _read(_variable("CARGO_TARGET_DIR", "$(CURDIR)/target"))

    assert values == {"CARGO_TARGET_DIR": "$(CURDIR)/target"}


def test_a_search_for_another_tool_keeps_its_value() -> None:
    """A variable named for one tool is not read from a search for another."""
    value = "$(or $(shell command -v rustc),rustc)"

    assert _read(_variable("CARGO", value)) == {"CARGO": value}


def test_alternatives_naming_different_tools_keep_their_value() -> None:
    """One alternative ending in another name makes the whole value unreadable."""
    value = "$(or $(shell command -v cargo),$(HOME)/bin/rustc)"

    assert _read(_variable("CARGO", value)) == {"CARGO": value}


LOOKUP = "$(shell command -v cargo 2>/dev/null"


@pytest.mark.parametrize(
    "value",
    [
        f"{LOOKUP} || printf '%s/.cargo/bin/cargo' \"$$HOME\")",
        f"{LOOKUP} || printf '%s' \"$$HOME/.cargo/bin/cargo\")",
        "$(firstword $(wildcard $(HOME)/.cargo/bin/cargo) cargo)",
    ],
)
def test_a_home_fallback_or_firstword_search_reads_as_cargo(value: str) -> None:
    """A search whose every outcome is a path ending in `cargo` is `cargo`."""
    assert _read(_variable("CARGO", value)) == {"CARGO": "cargo"}


@pytest.mark.parametrize(
    "value",
    [
        f"{LOOKUP} || printf '%s/.cargo/bin/rustc' \"$$HOME\")",
        f"{LOOKUP} || printf '%s/bin/cargo; rm x' \"$$HOME\")",
        "$(firstword $(wildcard $(HOME)/.cargo/bin/rustc) cargo)",
        "$(firstword $(wildcard $(HOME)/.cargo/bin/cargo))",
    ],
)
def test_a_fallback_that_may_name_another_command_keeps_its_value(value: str) -> None:
    """A fallback printing another name, or more than a path, is not read."""
    assert _read(_variable("CARGO", value)) == {"CARGO": value}


def test_an_eager_value_does_not_read_a_later_assignment() -> None:
    r"""Make expanded `:= $(LATER)` before `LATER` was assigned, so it is empty."""
    values = single_assignments([
        _variable("TOOL_VERSION", "$(LATER)", operator=":="),
        _variable("LATER", "1.13.3"),
    ])

    assert values == {"LATER": "1.13.3"}


def test_an_eager_value_naming_an_earlier_variable_keeps_its_text() -> None:
    """A probe assigned after its inputs still forks into readings at use."""
    values = single_assignments([
        _variable("CARGO", "cargo"),
        _variable("TEST_CMD", "$(CARGO) nextest run", operator=":="),
    ])

    assert values["TEST_CMD"] == "$(CARGO) nextest run"
    assert expand(values["TEST_CMD"], values).text == "cargo nextest run"
