"""Check which Make conditions the reader judges and which it leaves alone."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.makefile_conditions import Scope, settle_conditions

if typ.TYPE_CHECKING:
    from concordat.rules.makefile_facts import MakeRule

VALUES = {"V": "pytest", "EMPTY": " "}


def _variable(name: str, line: int, operator: str = ":=") -> dict[str, typ.Any]:
    """Return a parsed assignment of *name* on *line*."""
    return {"name": name, "operator": operator, "location": {"start_line": line}}


def _scope(values: dict[str, str] | None = None, operator: str = ":=") -> Scope:
    """Return a scope whose variables are all assigned on line 1."""
    held = VALUES if values is None else values
    variables = [_variable(name, 1, operator) for name in held]
    return Scope(held, typ.cast("typ.Any", variables))


def _rule(kind: str, expression: str, branch: str = "if", line: int = 5) -> MakeRule:
    """Return a rule guarded by one condition."""
    condition = {
        "kind": kind,
        "expression": expression,
        "branch": branch,
        "location": {"start_line": line},
    }
    return typ.cast(
        "MakeRule",
        {
            "targets": ["t"],
            "prerequisites": [],
            "conditions": [condition],
            "recipes": [],
            "location": {},
            "double_colon": False,
        },
    )


@pytest.mark.parametrize(
    ("kind", "expression", "branch"),
    [
        ("ifneq", "($(strip $(V)),)", "if"),
        ("ifeq", "($(V),pytest)", "if"),
        ("ifneq", '"$(V)" "other"', "if"),
        ("ifdef", "V", "if"),
        ("ifndef", "EMPTY", "if"),
    ],
)
def test_a_guard_that_holds_is_removed(kind: str, expression: str, branch: str) -> None:
    """A rule whose block is certainly taken has no conditions left."""
    settled = settle_conditions(_rule(kind, expression, branch), _scope())

    assert settled is not None
    assert settled["conditions"] == []


@pytest.mark.parametrize(
    ("kind", "expression", "branch"),
    [
        ("ifeq", "($(V),other)", "if"),
        ("ifneq", "($(V),pytest)", "if"),
        ("ifndef", "V", "if"),
        ("ifeq", "($(V),pytest)", "else"),
    ],
)
def test_a_block_that_is_never_taken_drops_the_rule(
    kind: str, expression: str, branch: str
) -> None:
    """A rule whose block is certainly skipped is no rule."""
    assert settle_conditions(_rule(kind, expression, branch), _scope()) is None


@pytest.mark.parametrize(
    ("kind", "expression", "branch"),
    [
        ("ifneq", "($(FROM_ENVIRONMENT),)", "if"),
        ("ifdef", "FROM_ENVIRONMENT", "if"),
        # The parser reports `else ifdef X` as a bare `else`, so an `else` whose
        # `if` failed may still be guarded.
        ("ifeq", "($(V),other)", "else"),
        ("ifeq", "$(V)", "if"),
    ],
)
def test_a_guard_the_reader_cannot_judge_stays_on_the_rule(
    kind: str, expression: str, branch: str
) -> None:
    """The conditions are left in place so the rule stays conditional."""
    rule = _rule(kind, expression, branch)

    assert settle_conditions(rule, _scope()) is rule


def test_a_guard_above_the_assignment_it_reads_is_not_judged() -> None:
    """Make reads a guard where it stands, before a later assignment exists."""
    variables = [_variable("V", 9)]
    scope = Scope({"V": "pytest"}, typ.cast("typ.Any", variables))
    rule = _rule("ifeq", "($(V),pytest)")

    assert settle_conditions(rule, scope) is rule


@pytest.mark.parametrize("operator", ["?=", "+=", "!="])
def test_a_variable_the_environment_or_a_later_append_may_change_is_not_judged(
    operator: str,
) -> None:
    """Only `=`, `:=` and `::=` give a value the reader can rely on."""
    rule = _rule("ifeq", "($(V),pytest)")

    assert settle_conditions(rule, _scope({"V": "pytest"}, operator)) is rule


def test_ifdef_is_not_judged_from_a_value_that_holds_a_reference() -> None:
    """The text of `V := $(EMPTY)` or `V = $(EMPTY)` decides neither verdict."""
    rule = _rule("ifdef", "V")

    assert settle_conditions(rule, _scope({"V": "$(EMPTY)", "EMPTY": ""})) is rule


@pytest.mark.parametrize(
    "expression", ["($($(K)),pytest)", "($V,pytest)", "($(call f,x),pytest)"]
)
def test_a_guard_with_a_computed_or_short_reference_is_not_judged(
    expression: str,
) -> None:
    """The ordering check cannot see which variable such a reference reads."""
    rule = _rule("ifeq", expression)
    values = {"K": "V", "V": "pytest"}

    assert settle_conditions(rule, _scope(values)) is rule


def test_a_deep_chain_of_variables_is_judged_without_repeating_work() -> None:
    """Each layer reads the one below it twice; the traversal must stay linear."""
    values = {"A0": "", "B0": ""}
    for layer in range(1, 60):
        previous = f"$(A{layer - 1}) $(B{layer - 1})"
        values[f"A{layer}"] = previous
        values[f"B{layer}"] = previous
    scope = Scope(
        values,
        typ.cast(
            "typ.Any",
            [_variable(name, index + 1) for index, name in enumerate(values)],
        ),
    )
    guarded = _rule("ifneq", "($(strip $(A59)),)", line=999)

    assert settle_conditions(guarded, scope) is not None


def test_a_guard_on_a_make_builtin_is_not_judged() -> None:
    """The expansion stands in `.` for `CURDIR`; Make supplies the absolute path."""
    rule = _rule("ifeq", "($(CURDIR),.)")

    assert settle_conditions(rule, _scope({})) is rule
