"""Scan condition guards to locate their body and later operands.

An `if let` or `while let` condition can hold blocks, brackets and chained
`&& let` operands before the guard body opens. These helpers track bracket
depth and whether an operand is expected, so a brace in operand position is a
condition expression and a brace after a completed operand opens the guard
itself. A nested `if` initializer is read whole, and a leading `&&` counts as
borrowing rather than a chain separator. The scan also tells a binding's
initializer apart from the operands that follow it in the same chain.
"""

from __future__ import annotations

import re
import typing as typ

from .nested_cargo_runs import _nested_if_end
from .nested_cargo_syntax import initializer_equals
from .rust_source import scan_balanced

# Keywords that introduce a block expression rather than complete an operand.
_BLOCK_PREFIX: typ.Final = re.compile(r"\b(?:unsafe|async|const|loop|move)\b")


class _GuardScan(typ.NamedTuple):
    """The bracket depth and operand state while a guard is scanned.

    Attributes
    ----------
    depth:
        The nesting depth of the brackets read so far.
    expects_operand:
        True when the next token starts an operand rather than ending one.
    """

    depth: int = 0
    expects_operand: bool = True


def _guard_body(masked: str, after: int) -> int | None:
    """Return the guard body brace that follows a condition let's initializer.

    The body is the first brace written outside the initializer's own
    brackets. An initializer that begins with a block
    (`if let Some(configure) = { hook() } { .. }`) is skipped, along with any
    postfix expression on it (`{ hook() }.or(None)`), because the next brace
    written at the guard's depth opens the body; a call written inside the
    initializer still runs before the binding and stays the free function's. A
    block is skipped only while the scan is still in the initializer -- nothing
    but whitespace has been read since the `=` -- so the guard body itself is
    never mistaken for an initializer when a block happens to follow it
    (`if let Some(configure) = hook { configure(&mut command); } { noop(); }`).

    Returns
    -------
    int | None
        The opening brace of the guard body, or None when no body follows.
    """
    start = after
    scan = _GuardScan()
    while start < len(masked):
        stop = _condition_end(masked, start, scan)
        if stop >= len(masked):
            return None
        if not masked.startswith("&&", stop):
            return stop
        word = _after_space(masked, stop + 2)
        if not _keyword_at(masked, word, "let"):
            start, scan = stop + 2, _GuardScan(expects_operand=True)
            continue
        start, scan = _after_let_initializer(masked, word)
    return None


def _after_let_initializer(masked: str, word: int) -> tuple[int, _GuardScan]:
    """Return where a chained `let` initializer begins and the scan state.

    The operand starts at the `let` keyword *word*. A binding with no `=` has
    no initializer, so the scan resumes after the keyword with a completed
    operand's state.

    Returns
    -------
    tuple[int, _GuardScan]
        The offset to resume scanning at and the guard scan state there.
    """
    start = word + len("let")
    equals = initializer_equals(masked, start, len(masked))
    if equals is None:
        return start, _GuardScan(expects_operand=False)
    return equals + 1, _GuardScan()


def _condition_operand_start(masked: str, after: int) -> int:
    """Return the offset just past a condition let's own initializer.

    A let chain writes `&&` after its initializer and before later operands;
    without one, the initializer runs up to the guard body's brace. A call in
    later operands is governed once it sits past that boundary, while a call
    in the initializer itself is still the free function's.

    Returns
    -------
    int
        The offset where later condition operands begin, or the guard body's
        brace when no `&&` follows.
    """
    stop = _condition_end(masked, after)
    return stop + 2 if masked.startswith("&&", stop) else stop


def _condition_end(masked: str, start: int, scan: _GuardScan | None = None) -> int:
    """Return the offset where one guard-condition operand ends.

    The operand ends at the next top-level `&&` separator or at the brace that
    opens the guard's own body; a condition block in operand position is
    skipped whole.

    Returns
    -------
    int
        The ending offset, or the length of *masked* when neither is found.
    """
    index = start
    current = _GuardScan() if scan is None else scan
    while index < len(masked):
        step = _guard_condition_step(masked, index, current)
        if isinstance(step, int):
            return step
        index, current = step
    return len(masked)


def _guard_condition_step(
    masked: str, index: int, scan: _GuardScan
) -> tuple[int, _GuardScan] | int:
    """Return the next scan position or the offset of a condition boundary.

    A top-level `&&` or a brace that opens the guard body stops the scan. A
    block or nested `if` in operand position is skipped as a condition
    expression.

    Returns
    -------
    tuple[int, _GuardScan] | int
        The next index and scan state, or the boundary offset at which the
        operand ends.
    """
    if _at_chain(masked, index, scan):
        return index
    if scan.depth == 0:
        expression = _condition_expression(masked, index, scan)
        if expression is not None:
            return expression
        if masked[index] == "{":
            return _brace_step(masked, index, scan)
    return index + 1, _guard_bracket(masked[index], scan)


def _condition_expression(
    masked: str, index: int, scan: _GuardScan
) -> tuple[int, _GuardScan] | int | None:
    """Skip a block prefix or nested `if` expression starting at *index*.

    A block expression prefix leaves the scanner expecting the block operand;
    a nested `if` expression is read whole so its branches and `&&` operators
    stay inside the initializer.

    Returns
    -------
    tuple[int, _GuardScan] | int | None
        The next scan state, the end of *masked* when a nested `if` is
        unclosed, or None when no expression keyword starts at *index*.
    """
    if _raw_prefixed(masked, index):
        return None
    keyword = _BLOCK_PREFIX.match(masked, index)
    if keyword is not None:
        return keyword.end(), _GuardScan(expects_operand=True)
    if not scan.expects_operand or not _keyword_at(masked, index, "if"):
        return None
    end = _nested_if_end(masked, index)
    if end is None:
        return len(masked)
    return end, _GuardScan(expects_operand=False)


def _raw_prefixed(masked: str, index: int) -> bool:
    """Report whether a raw identifier prefix `r#` precedes *index*.

    Returns
    -------
    bool
        True when *masked[index - 1]* is `#`.
    """
    return bool(index and masked[index - 1] == "#")


def _at_chain(masked: str, index: int, scan: _GuardScan) -> bool:
    """Report whether a top-level `&&` separator starts at *index*.

    The left operand must be complete: a leading `&&` can be two prefix
    borrows in an initializer rather than a chain separator.

    Returns
    -------
    bool
        True when *index* is outside brackets, follows a completed operand,
        and begins `&&`.
    """
    return (
        scan.depth == 0 and not scan.expects_operand and masked.startswith("&&", index)
    )


def _after_space(masked: str, index: int) -> int:
    """Return the offset of the next non-space character at or after *index*.

    Returns
    -------
    int
        The next offset, or the length of *masked* when none follows.
    """
    while index < len(masked) and masked[index].isspace():
        index += 1
    return index


def _keyword_at(masked: str, index: int, word: str) -> bool:
    """Report whether *word* is a whole keyword at *index*.

    Returns
    -------
    bool
        True when *masked* has *word* bounded by non-word characters.
    """
    end = index + len(word)
    if not masked.startswith(word, index):
        return False
    before = masked[index - 1] if index else ""
    following = masked[end] if end < len(masked) else ""
    return not (
        before.isalnum() or before == "_" or following.isalnum() or following == "_"
    )


def _brace_step(
    masked: str, index: int, scan: _GuardScan
) -> tuple[int, _GuardScan] | int:
    """Handle a depth-zero brace while scanning a guard's condition.

    A block where an operand is expected is a condition expression and is
    skipped whole. A block after a completed operand opens the guard's own
    body, and an unmatched operand block also ends the scan.

    Returns
    -------
    tuple[int, _GuardScan] | int
        The next index and scan state when the brace is a skipped condition
        block, or the brace's index when it opens the guard's own body.
    """
    if not scan.expects_operand:
        return index
    close = scan_balanced(masked, index)
    if close is None:
        return index
    return close, _GuardScan(depth=scan.depth, expects_operand=False)


def _guard_bracket(char: str, scan: _GuardScan) -> _GuardScan:
    """Return the guard scan state after reading one non-brace character.

    Returns
    -------
    _GuardScan
        The updated scan state.
    """
    if char.isspace():
        return scan
    if char in "([":
        return _GuardScan(depth=scan.depth + 1, expects_operand=True)
    if char in ")]":
        return _GuardScan(
            depth=max(scan.depth - 1, 0),
            expects_operand=scan.depth > 1 and scan.expects_operand,
        )
    if scan.depth:
        return scan
    if char in ".?":
        return scan
    if char in "&|+-*/%^<>=!":
        return _GuardScan(depth=scan.depth, expects_operand=True)
    return _GuardScan(depth=scan.depth, expects_operand=False)
