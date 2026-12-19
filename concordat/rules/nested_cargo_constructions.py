"""Find another command's constructor chain, and the calls it encloses.

A statement may build a second command beside the one under review
(`let _ = (Command::new("echo"), target.arg("build"));`). That command and the
calls posted to it are another command's, so the reader drops them while the
statement's other operands keep their place. A call chain the tracked command makes
inside another constructor's argument still runs first, though:
`Command::new(command.arg("build").arg("--message").get_program())` evaluates
the whole chain before constructing the other command, so every chained call
is kept while the rest of the span goes. Control-flow tokens around a kept call
are left in place, so a retained launch inside a guard stays guarded.

:mod:`concordat.rules.nested_cargo_statements` and
:mod:`concordat.rules.nested_cargo_handoffs` use these spans to blank another
command's chain without losing the tracked command's own calls.
"""

from __future__ import annotations

import re
import typing as typ

from .nested_cargo_receivers import reaches_through
from .rust_source import scan_balanced

COMMAND_NEW: typ.Final = re.compile(r"\bCommand\s*::\s*new\s*\(")
# A call written after a constructor's own parenthesis belongs to the
# constructor's chain (`.arg(..)`, `.status()`). Whitespace may sit around the
# dot and before the argument list.
_POSTFIX_CALL: typ.Final = re.compile(r"\s*\.\s*[A-Za-z_]\w*\s*\(")
# Control flow around a tracked call still decides whether the call runs:
# short-circuit operators, blocks, argument commas, and the keywords that pair
# arms or return. Blanks leave these tokens in place so a retained launch keeps
# its guard and an earlier argument's short circuit stays inside that argument.
_STRUCTURE: typ.Final = re.compile(
    r"&&|\|\||[{}]|,"
    r"|(?<![A-Za-z0-9_])(?:if|else|match|while|loop|for|return)(?![A-Za-z0-9_])"
)


def _constructor_chain(masked: str) -> tuple[int, int] | None:
    """Return the span of the first constructor in *masked* and its calls.

    A helper statement may build another command beside a use of the receiving
    parameter (`let _ = (Command::new("echo"), target.arg("build"));`). That
    command and the calls posted to it are not statements about the caller's
    command, but the rest of the statement still is, so the chain is dropped
    while the statement keeps its other operands in order. A call the command
    under review makes inside the chain's own argument is inside this span too;
    :func:`spans_outside` keeps it.

    Returns
    -------
    tuple[int, int] | None
        The chain's start and exclusive end, or None when no constructor is
        written or its parenthesis never closes.
    """
    found = COMMAND_NEW.search(masked)
    if found is None:
        return None
    close = scan_balanced(masked, found.end() - 1)
    if close is None:
        return None
    while (call := _POSTFIX_CALL.match(masked, close)) is not None:
        ended = scan_balanced(masked, call.end() - 1)
        if ended is None:
            break
        close = ended
    return found.start(), close


def _call_span(masked: str, start: int) -> tuple[int, int]:
    """Return the span of the call chain whose receiver starts at *start*.

    The span begins at the receiver's name and runs through every call chained
    on it (`cmd.arg("a").arg("b").get_program()`), because each later call still
    changes the tracked command. A call the tracked command makes inside another
    constructor's span (`Command::new(cmd.arg("build").get_program())`) is kept
    whole when the rest of that span is dropped. The receiver is kept whole
    however whitespace sits around the dot (`cmd . arg("build")`), because the
    dropped text around it would otherwise leave the call on nothing.

    Returns
    -------
    tuple[int, int]
        The chain's start and exclusive end, or the end of *masked* when the
        chain's parenthesis never closes.
    """
    opened = masked.find("(", start)
    close = scan_balanced(masked, opened) if opened >= 0 else None
    while (
        close is not None
        and (chained := _POSTFIX_CALL.match(masked, close)) is not None
    ):
        closed = scan_balanced(masked, chained.end() - 1)
        if closed is None:
            break
        close = closed
    return start, len(masked) if close is None else close


def spans_outside(
    masked: str, span: tuple[int, int], name: str | None
) -> list[tuple[int, int]]:
    """Return the parts of *span* that are not calls on the command *name*.

    Another command's chain is dropped as a whole, but a call the tracked
    command makes inside that chain's text still runs first:
    `Command::new(cmd.arg("build").get_program())` evaluates `cmd.arg("build")`
    before constructing the other command. Those calls are kept, and the
    other command's own calls (`Command::new("echo").arg(..)`) are not, so a
    later launch of *name* is still read.

    Returns
    -------
    list[tuple[int, int]]
        The sub-spans to drop, in source order; the tracked command's own calls
        are left out.
    """
    begin, stop = span
    if name is None:
        return [span]
    own = _own_calls(masked, begin, stop, name)
    if not own:
        return [span]
    return _gaps_outside(masked, begin, stop, own)


def _own_calls(masked: str, begin: int, stop: int, name: str) -> list[tuple[int, int]]:
    """Return the tracked command's calls inside ``masked[begin:stop]``.

    A field or path receiver (`holder . cmd`) is not the binding, so its calls
    do not belong to the command under review. The lookbehind only keeps the
    name whole; :func:`reaches_through` tells a field's dot or a path's `::`
    from a range's `..`, so `0..cmd.arg("build")` still calls the command.

    Returns
    -------
    list[tuple[int, int]]
        Each call's start and exclusive end, in source order.
    """
    pattern = rf"(?<![\w]){re.escape(name)}\s*\."
    return [
        _call_span(masked, begin + found.start())
        for found in re.finditer(pattern, masked[begin:stop])
        if not reaches_through(masked, begin + found.start())
    ]


def _gaps_outside(
    masked: str, begin: int, stop: int, own: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Return the parts of ``[begin, stop)`` outside *own* that may be dropped.

    A gap's control-flow tokens (short-circuit operators, braces and branch
    keywords) are kept, because they decide whether a retained call runs:
    `if run && cmd.status().is_ok() { .. }` keeps `if`, `&&`, `else` and the
    braces, so the launch is still seen to be conditional.

    Returns
    -------
    list[tuple[int, int]]
        The uncovered gaps with control-flow tokens left out, in source order.
    """
    gaps: list[tuple[int, int]] = []
    cursor = begin
    for call_begin, call_stop in own:
        if call_begin > cursor:
            gaps.append((cursor, call_begin))
        cursor = max(cursor, call_stop)
    if cursor < stop:
        gaps.append((cursor, stop))
    return [
        piece
        for gap_begin, gap_stop in gaps
        for piece in _without_structure(masked, gap_begin, gap_stop)
    ]


def _without_structure(masked: str, begin: int, stop: int) -> list[tuple[int, int]]:
    """Return the sub-spans of ``[begin, stop)`` that are not structure.

    Returns
    -------
    list[tuple[int, int]]
        The spans between the structural tokens, in source order.
    """
    pieces: list[tuple[int, int]] = []
    cursor = begin
    for found in _STRUCTURE.finditer(masked[begin:stop]):
        token_begin = begin + found.start()
        if token_begin > cursor:
            pieces.append((cursor, token_begin))
        cursor = begin + found.end()
    if cursor < stop:
        pieces.append((cursor, stop))
    return pieces
