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

Make reads a conditional where it stands in the file, so a guard is judged only
against variables assigned above it, with `=`, `:=` or `::=` (never `?=`, which
the environment can override, and never `+=` or `!=`), and the variable values
are the raw ones: a tool search is not replaced by its tool name, because the
guard compares what the search prints.
"""

from __future__ import annotations

import dataclasses
import re
import typing as typ

from .makefile_expansion import BUILTIN_VARIABLES, close_of, expand, top_level_commas

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .makefile_facts import MakeRule, MakeVariable

_QUOTED_PAIR: typ.Final = re.compile(
    r"""\s*(?:"(?P<d1>[^"]*)"|'(?P<s1>[^']*)')\s+(?:"(?P<d2>[^"]*)"|'(?P<s2>[^']*)')\s*"""
)
_REFERENCE: typ.Final = re.compile(r"\$\(([^()$]+)\)|\$\{([^{}$]+)\}")
_JUDGEABLE_OPERATORS: typ.Final = frozenset({"=", ":=", "::="})
_SIMPLE_OPERATORS: typ.Final = frozenset({":=", "::="})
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


@dataclasses.dataclass(frozen=True, slots=True)
class _Assignment:
    """Hold where and how a variable is first assigned."""

    line: int
    operator: str


_SIMPLE_REFERENCE: typ.Final = re.compile(r"\$\([A-Za-z_]\w*\)|\$\{[A-Za-z_]\w*\}")
_STRIP_CALL: typ.Final = re.compile(r"\$\(strip\s+")


def _has_only_simple_references(text: str) -> bool:
    """Return whether every `$` in *text* starts a plain `$(NAME)` or `${NAME}`.

    `$(strip ...)` around such references is allowed. A computed name
    (`$($(K))`), a one-letter `$V`, or any other function call is not judged, as
    the ordering check cannot see which variable it reads.

    Returns
    -------
    bool
        True when nothing but plain references (and `strip` around them) remains.
    """
    plain = _SIMPLE_REFERENCE.sub("X", _STRIP_CALL.sub("(", text))
    return "$" not in plain


class Scope:
    """Hold the variables a guard may be judged against, and where they stand.

    A guard is judged only when every variable it reads, directly or through
    other values, was assigned above it with an operator the environment cannot
    override. A recursive (`=`) value is read where the guard stands; a simple
    one (`:=`) where it was assigned. `used` collects every variable a judged
    guard read, so a caller can refuse a `make VAR=value` override of one.
    """

    def __init__(
        self, values: cabc.Mapping[str, str], variables: cabc.Sequence[MakeVariable]
    ) -> None:
        """Index the first assignment of each variable."""
        self.values = values
        self.used: set[str] = set()
        self._memo: dict[tuple[str, int], bool] = {}
        self.first: dict[str, _Assignment] = {}
        for variable in variables:
            name = str(variable.get("name", ""))
            line = variable.get("location", {}).get("start_line", 0)
            known = self.first.get(name)
            if known is None or line < known.line:
                self.first[name] = _Assignment(line, str(variable.get("operator")))

    def is_settled(self, text: str, line: int) -> bool:
        """Return whether every variable *text* reads is settled before *line*."""
        if not _has_only_simple_references(text):
            return False
        return all(
            self._is_name_settled(name, line, frozenset()) for name in _referenced(text)
        )

    def note_used(self, text: str) -> None:
        """Record every variable *text* reads, through other values too."""
        pending = set(_referenced(text))
        while pending:
            name = pending.pop()
            if name not in self.used:
                self.used.add(name)
                pending |= set(_referenced(self.values.get(name, "")))

    def _is_name_settled(self, name: str, line: int, trail: frozenset[str]) -> bool:
        """Return whether one variable, and what it reads, is settled before *line*."""
        assigned = self.first.get(name)
        if assigned is None:
            # Not assigned here: the expansion leaves it unresolved, so no verdict.
            # A built-in is the exception: the expansion stands in a fixed value
            # (`CURDIR` is `.`), while Make supplies the absolute path.
            return name not in BUILTIN_VARIABLES
        key = (name, line)
        if key not in self._memo:
            self._memo[key] = self._compute(name, assigned, line, trail)
        return self._memo[key]

    def _compute(
        self, name: str, assigned: _Assignment, line: int, trail: frozenset[str]
    ) -> bool:
        """Judge one variable at one line, following what its value reads."""
        value = self.values.get(name, "")
        if name in trail or assigned.operator not in _JUDGEABLE_OPERATORS:
            return False
        if assigned.line >= line or not _has_only_simple_references(value):
            return False
        at = assigned.line if assigned.operator in _SIMPLE_OPERATORS else line
        return all(
            self._is_name_settled(inner, at, trail | {name})
            for inner in _referenced(value)
        )


def _referenced(text: str) -> list[str]:
    """Return the names of the plain references in *text*."""
    return [n for m in _REFERENCE.finditer(text) for n in m.groups() if n]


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
    """Return whether an `ifdef`/`ifndef` holds, or None for an unknown variable.

    `ifdef` does not expand a recursive value, and a simple one is expanded where
    it was assigned, so only a value free of references can be judged by its text.

    Returns
    -------
    bool | None
        Whether the guard holds, or None when the text cannot decide it.
    """
    name = expression.strip()
    value = values.get(name)
    if value is None or "$" in value:
        return None
    return bool(value.strip()) == (kind == "ifdef")


def _holds(condition: object, scope: Scope) -> bool | None:
    """Return whether the `if` of *condition* holds, or None when unreadable."""
    fields = typ.cast("dict[str, typ.Any]", condition)
    kind = str(fields.get("kind"))
    expression = str(fields.get("expression", ""))
    line = int(fields.get("location", {}).get("start_line", 0))
    is_known = kind in _EQUALITY | _DEFINEDNESS
    if not is_known or not scope.is_settled(_reads(kind, expression), line):
        return None
    scope.note_used(_reads(kind, expression))
    if kind in _EQUALITY:
        return _equality_holds(kind, expression, scope.values)
    return _definedness_holds(kind, expression, scope.values)


def _reads(kind: str, expression: str) -> str:
    """Return the text of a guard as references, so the scope can order them."""
    return f"$({expression.strip()})" if kind in _DEFINEDNESS else expression


def _verdict(condition: object, scope: Scope) -> bool | None:
    """Return whether the rule's block is taken: True, False, or None if unknown."""
    holds = _holds(condition, scope)
    if holds is None:
        return None
    if typ.cast("dict[str, typ.Any]", condition).get("branch") == "if":
        return holds
    # An `else` is not taken when its `if` held; when the `if` failed, a dropped
    # `else if` may still guard it, so that is not known to be taken.
    return False if holds else None


def settle_conditions(rule: MakeRule, scope: Scope) -> MakeRule | None:
    """Return *rule* with the conditions the reader can judge removed.

    Returns
    -------
    MakeRule | None
        None when a condition shows the rule is never taken; otherwise the rule
        with only its unjudged conditions left, which is *rule* itself when no
        condition could be judged.
    """
    verdicts = [_verdict(c, scope) for c in rule["conditions"]]
    if False in verdicts:
        return None
    unjudged = [
        c for c, v in zip(rule["conditions"], verdicts, strict=True) if v is None
    ]
    if len(unjudged) == len(rule["conditions"]):
        return rule
    return typ.cast("MakeRule", {**rule, "conditions": unjudged})


def judged_index(
    index: dict[str, list[MakeRule]], scope: Scope
) -> dict[str, list[MakeRule]]:
    """Return *index* with the conditions the reader can judge settled.

    A rule whose guard is false is left out; one whose guards all hold loses
    them, so it reads as the plain rule Make runs.

    Returns
    -------
    dict[str, list[MakeRule]]
        The index without the rules that never run.
    """
    judged = {
        name: [kept for rule in rules if (kept := settle_conditions(rule, scope))]
        for name, rules in index.items()
    }
    return {name: rules for name, rules in judged.items() if rules}
