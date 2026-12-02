"""Check which Make conditions the reader judges and which it leaves alone."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.makefile_conditions import settle_conditions

if typ.TYPE_CHECKING:
    from concordat.rules.makefile_facts import MakeRule

VALUES = {"V": "pytest", "EMPTY": " "}


def _rule(kind: str, expression: str, branch: str = "if") -> MakeRule:
    """Return a rule guarded by one condition."""
    condition = {"kind": kind, "expression": expression, "branch": branch}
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
    settled = settle_conditions(_rule(kind, expression, branch), VALUES)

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
    assert settle_conditions(_rule(kind, expression, branch), VALUES) is None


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

    assert settle_conditions(rule, VALUES) is rule
