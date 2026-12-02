"""Settle the Make conditions that depend only on variables the reader can read.

`makeutil parse` attaches the `ifeq`, `ifneq`, `ifdef` and `ifndef` blocks around
a rule to the rule as conditions, without judging them. A Makefile that guards a
rule with `ifneq ($(strip $(TOOLS)),)` (a stock idiom for a variable that may be
empty) makes the rule conditional as far as a reader that judges nothing can
tell, although the variable holds a fixed literal and Make takes the same branch
every time.

This module judges a condition only when both sides expand fully from variables
with one plain assignment. A condition it cannot judge stays on the rule, so the
rule stays conditional. The `else` branch is judged only from the `if` it
belongs to: the parser reports `else ifdef X` as a bare `else`, so an `else`
whose `if` was false may still be guarded by a condition the report dropped.
"""

from __future__ import annotations

import re
import typing as typ

from .makefile_expansion import close_of, expand, top_level_commas

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .makefile_facts import MakeRule

_QUOTED_PAIR: typ.Final = re.compile(
    r"""\s*(?:"(?P<d1>[^"]*)"|'(?P<s1>[^']*)')\s+(?:"(?P<d2>[^"]*)"|'(?P<s2>[^']*)')\s*"""
)
_EQUALITY: typ.Final = frozenset({"ifeq", "ifneq"})
_DEFINEDNESS: typ.Final = frozenset({"ifdef", "ifndef"})


def _parenthesised_operands(text: str) -> tuple[str, str] | None:
    """Return the operands of `(a,b)`, or None when it is not that form."""
    if not (text.startswith("(") and close_of(text, 0) == len(text) - 1):
        return None
    body = text[1:-1]
    commas = top_level_commas(body)
    if len(commas) != 1:
        return None
    return body[: commas[0]].strip(), body[commas[0] + 1 :].strip()


def _quoted_operands(text: str) -> tuple[str, str] | None:
    """Return the operands of `"a" "b"` (either quote), or None."""
    match = _QUOTED_PAIR.fullmatch(text)
    if match is None:
        return None
    left = match["d1"] if match["d1"] is not None else match["s1"]
    right = match["d2"] if match["d2"] is not None else match["s2"]
    return left, right


def _operands(expression: str) -> tuple[str, str] | None:
    """Return the two operands of an `ifeq`/`ifneq` expression, or None."""
    text = expression.strip()
    if text.startswith("("):
        return _parenthesised_operands(text)
    return _quoted_operands(text)


def _expanded(text: str, values: cabc.Mapping[str, str]) -> str | None:
    """Return *text* fully expanded, or None when a reference is left."""
    result = expand(text, values)
    return result.text if result.is_resolved else None


def _equality_holds(
    kind: str, expression: str, values: cabc.Mapping[str, str]
) -> bool | None:
    """Return whether an `ifeq`/`ifneq` holds, or None when a side is unreadable."""
    operands = _operands(expression)
    if operands is None:
        return None
    left, right = (_expanded(side, values) for side in operands)
    if left is None or right is None:
        return None
    return (left == right) == (kind == "ifeq")


def _definedness_holds(
    kind: str, expression: str, values: cabc.Mapping[str, str]
) -> bool | None:
    """Return whether an `ifdef`/`ifndef` holds, or None for an unknown variable."""
    name = expression.strip()
    if name not in values:
        return None
    return bool(values[name].strip()) == (kind == "ifdef")


def _holds(condition: object, values: cabc.Mapping[str, str]) -> bool | None:
    """Return whether the `if` of *condition* holds, or None when unreadable."""
    fields = typ.cast("dict[str, typ.Any]", condition)
    kind = str(fields.get("kind"))
    expression = str(fields.get("expression", ""))
    if kind in _EQUALITY:
        return _equality_holds(kind, expression, values)
    if kind in _DEFINEDNESS:
        return _definedness_holds(kind, expression, values)
    return None


def _verdict(condition: object, values: cabc.Mapping[str, str]) -> bool | None:
    """Return whether the rule's block is taken: True, False, or None if unknown."""
    holds = _holds(condition, values)
    if holds is None:
        return None
    if typ.cast("dict[str, typ.Any]", condition).get("branch") == "if":
        return holds
    # An `else` is not taken when its `if` held; when the `if` failed, a dropped
    # `else if` may still guard it, so that is not known to be taken.
    return False if holds else None


def settle_conditions(
    rule: MakeRule, values: cabc.Mapping[str, str]
) -> MakeRule | None:
    """Return *rule* with the conditions the reader can judge removed.

    Returns
    -------
    MakeRule | None
        None when a condition shows the rule is never taken; otherwise the rule
        with only its unjudged conditions left, which is *rule* itself when no
        condition could be judged.
    """
    verdicts = [_verdict(c, values) for c in rule["conditions"]]
    if False in verdicts:
        return None
    unjudged = [
        c for c, v in zip(rule["conditions"], verdicts, strict=True) if v is None
    ]
    if len(unjudged) == len(rule["conditions"]):
        return rule
    return typ.cast("MakeRule", {**rule, "conditions": unjudged})
