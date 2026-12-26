"""Locate closures, their headers and their bodies, by bracket depth.

A closure's header and body are located here because the scan reads the same
span in three places: the statement reader blanks every closure, since its
body runs only when the closure is called, whether it names a parameter or
captures the command (`|| command.arg("build")`); the handoff reader declines
a helper call written inside such a body for the same reason; and a closure's
own parameter of the command's name hides the name only inside that span.

A `|` that follows an operand is bitwise or rather than a header, so
`a | command.arg("build") | b` holds no closure, and a `?` ends its operand, so
`ready()? || { .. }` is a boolean operator rather than a header; an `async`
qualifier stands where an expression begins even though it ends in a letter, so
`async || { .. }` is a header just as `move ||` is. A `|` in a match arm's
pattern (`| true | false =>`) is a pattern separator rather than a header, so
the arm's body is not mistaken for deferred work and a later real closure is
still found. A header's closing pipe is
found outside every bracket, so a grouped or-pattern's inner pipes
(`|(Slot::Left(x) | Slot::Right(x)): Slot|`) stay inside the header. A return
type before the body is part of the closure, so the body begins after the type
rather than at its first comma, and the `>` of a function-pointer return inside
that type closes no generic. A const block in the type (`Flag<{ 1 < 2 }>`)
holds a comparison rather than a generic opener, so the body is still found
after it, and a turbofish's type arguments are matched by bracket kind, so the
`>` of a shift in an array length (`consume::<[u8; 4 >> 1]>(..)`) closes no
generic and the call stays in the body. An untyped block body continues
through the calls written after its brace (`|| { .. }.status()`), because a
postfix call is still the closure's expression, while a typed body ends at the
brace, since no call can follow a return type. A rejected header resumes at its
own opening pipe, so the first pipe of a later `||` header is not consumed as a
closing delimiter.
"""

from __future__ import annotations

import re
import typing as typ

from .nested_cargo_match import in_match_pattern
from .rust_source import _depth_change, scan_balanced

# A closure's opening pipe. Rust permits `move |..|`, and the parameter list
# may hold a grouped or-pattern whose inner pipes are not the header's end
# (`|(Slot::Left(x) | Slot::Right(x)): Slot|`), so the closing pipe is found by
# scanning to the next one outside every bracket rather than by matching the
# next `|` wherever it falls.
CLOSURE_OPEN: typ.Final = re.compile(r"(?:\bmove\s+)?\|")


class ClosureHeader(typ.NamedTuple):
    """A closure header, from its opening pipe through its closing one."""

    start: int
    end: int
    params: str


# An expression can end in an operand before a `|`: a name, a call, an index,
# a literal, a `?` that propagates an error. A closure's opening pipe instead
# stands where an expression begins, so the operator chains that merely look
# like `|..|` (`ready()? || { .. }`) are told apart by what precedes them.
_OPERAND_END: typ.Final = frozenset(")]}\"'?")


def _opens_a_closure(masked: str, found: re.Match[str]) -> bool:
    """Report whether the `|..|` at *found* is a closure header.

    A single `|` is also bitwise or, so `a | command.arg("build") | b` looks
    like a header whose parameter is `command`. A header's opening pipe stands
    where an expression begins -- after `=`, `(`, `[`, `{`, `,`, `;`, `:`, a
    comparison or an arrow -- while a bitwise chain's pipe follows the operand
    it operates on. A pipe after a name, a call's `)`, an index's `]` or a
    literal's quote is therefore read as an operator, not a header. An `async`
    qualifier stands where an expression begins even though it ends in a
    letter, so `async || { .. }` is a header just as `move ||` is. A `return`
    or `break` introduces the expression that follows it, so a header may
    follow either keyword; a `break` label (`break 'outer`) writes no operand
    of its own, so the label is skipped with the keyword. A keyword followed
    by an operand (`break value`) has the operand in place, and its pipe is
    read as the operator it is.

    Returns
    -------
    bool
        True when the match is a closure header.
    """
    if found.group().startswith("move"):
        return True
    if in_match_pattern(masked, found.start()):
        # A match arm's leading or grouped or-pattern writes a `|` where an
        # expression can begin; it is a pattern separator, not deferred work.
        return False
    before = masked[: found.start()].rstrip()
    if not before:
        return True
    if _ASYNC_END.search(before) is not None:
        return True
    if _KEYWORD_END.search(before) is not None:
        return True
    last = before[-1]
    if last == "_":
        return False
    return not _follows_an_operand(last)


_ASYNC_END: typ.Final = re.compile(r"(?<!\w)async$")
_KEYWORD_END: typ.Final = re.compile(r"(?<!\w)(?:return|break)(?:\s+'[A-Za-z_]\w*)?$")


def _follows_an_operand(last: str) -> bool:
    """Report whether *last* ends an operand a pipe could be bitwise on.

    Returns
    -------
    bool
        True for a word character, a closing bracket or a literal's quote.
    """
    return last.isalnum() or last in _OPERAND_END


# The closer each bracket opened in a return type is matched by. Bracket kinds
# are tracked rather than a shared depth, so a `>` that is a shift
# (`[u8; 4 >> 1]`) closes no generic that was never opened, and a `]` closes
# the array it belongs to even when an ambiguous `<` sits inside it.
_RETURN_TYPE_CLOSERS: typ.Final = {"(": ")", "[": "]", "<": ">"}


def _body_start(masked: str, after: int) -> tuple[int, bool]:
    """Return where the body written after *after* begins, and whether typed.

    The body may be preceded by a return type (`|x: u32| -> Result<(), ()> { .. }`),
    whose commas and parentheses are part of the signature: reading the body as
    the words after the header would end it at the type's first comma and
    leave the rest of the closure unread. The arrow is followed past the type,
    and any whitespace after it is skipped. An arrow inside the type
    (`Result<fn() -> (), ()>`) is a function pointer's, not a generic's closer,
    so the type is read whole rather than ending at its first comma. Each
    bracket is matched with its own kind, so a shift in an array's length
    (`[u8; 4 >> 1]`) is not read as closing the type early. A brace inside the
    type is a const block (`Flag<{ 1 < 2 }>`), and inside it only braces are
    read, so the comparison's `<` opens no generic; the brace at the top level
    is the body.

    Returns
    -------
    tuple[int, bool]
        The offset of the first character of the body, and whether the closure
        declares a return type. A typed closure's block is its whole body; an
        untyped one's block is an expression that further operations can
        follow (`|| { 0 }.max(1)`).
    """
    index = _after_space(masked, after)
    if not masked.startswith("->", index):
        return index, False
    return _type_end(masked, index + 2), True


def _after_space(masked: str, index: int) -> int:
    """Return the offset of the next non-space character at or after *index*.

    Returns
    -------
    int
        The offset, or the text's end when only whitespace follows.
    """
    while index < len(masked) and masked[index].isspace():
        index += 1
    return index


def _type_end(masked: str, index: int) -> int:
    """Return the offset of the body that follows the return type.

    *index* is the offset just past the return arrow, so the type's brackets
    are tracked until the body or the end of the expression.

    Returns
    -------
    int
        The offset of the first body character after the type.
    """
    openers: list[str] = []
    while index < len(masked):
        if masked.startswith("->", index):
            # The `>` of a function-pointer return (`fn() -> ()`) closes no
            # generic, so it must not be counted as one.
            index += 2
            continue
        if not _type_step(masked[index], openers):
            break
        index += 1
    return _after_space(masked, index)


def _type_step(char: str, openers: list[str]) -> bool:
    """Apply one character of a return type to *openers*.

    Returns
    -------
    bool
        False when the character ends the return type.
    """
    if not openers:
        return _type_step_top(char, openers)
    if openers[-1] == "{":
        if char == "}":
            openers.pop()
        return True
    if char == "{":
        openers.append("{")
        return True
    return _type_step_open(char, openers)


def _type_step_top(char: str, openers: list[str]) -> bool:
    """Apply a character outside every type bracket to *openers*.

    Returns
    -------
    bool
        False when the character ends the return type.
    """
    if char in "{,;)]>":
        return False
    if char in _RETURN_TYPE_CLOSERS:
        openers.append(_RETURN_TYPE_CLOSERS[char])
    return True


def _type_step_open(char: str, openers: list[str]) -> bool:
    """Apply a character inside a type bracket to *openers*.

    Returns
    -------
    bool
        True; an unmatched closer is an operator and does not end the type.
    """
    if char in _RETURN_TYPE_CLOSERS:
        openers.append(_RETURN_TYPE_CLOSERS[char])
        return True
    if char in ")]>":
        _close_to(char, openers)
    return True


def _close_to(char: str, openers: list[str]) -> bool:
    """Pop *openers* back to the opener matching *char*.

    Returns
    -------
    bool
        False when no matching opener is open.
    """
    if char not in openers:
        return False
    while openers.pop() != char:
        pass
    return True


def closure_end(masked: str, after: int) -> int:
    """Return the offset just past the body of the closure that starts before it.

    *after* is the offset just past the header's closing `|`. A block body is
    its matched brace pair, so a `,` inside it does not end the closure; an
    expression body ends at the first `,`, `)`, `]`, `}` or `;` outside the
    body's own brackets. An untyped closure's block is an expression like any
    other, so a call, index or `?` written after it (`|| { 0 }.max(1)`) stays
    in the body; a typed closure's block is the whole body, and what follows
    belongs to the closure value. A return type written before the body is
    part of the closure and not of its expression. A turbofish's type
    arguments (`consume::<u8, u16>(..)`) are part of the call, so their commas
    separate types rather than statements and do not end the body. The
    arguments are matched by bracket kind, so the `>` of a shift in an array
    length (`consume::<[u8; 4 >> 1]>(..)`) closes no generic and the call
    stays in the body.

    Returns
    -------
    int
        The offset just past the body, or the end of *masked* when it has none.
    """
    index, typed = _body_start(masked, after)
    if index < len(masked) and masked[index] == "{":
        close = scan_balanced(masked, index)
        if close is None:
            return len(masked)
        if typed:
            return close
        index = close
    return _expression_end(masked, index)


def _expression_end(masked: str, index: int) -> int:
    """Return the offset where the expression beginning at *index* ends.

    The expression ends at the first `,`, `;` or unmatched closer outside its
    own brackets, so a postfix call on a block (`{ 0 }.max(1)`) is read whole.
    A turbofish's type arguments are part of the call, so their commas
    separate types rather than statements.

    Returns
    -------
    int
        The offset just past the expression.
    """
    depth = 0
    generics: list[str] = []
    while index < len(masked):
        if generics:
            index = _generic_advance(masked, index, generics)
            continue
        if masked.startswith("::<", index):
            generics.append("<")
            index += 3
            continue
        char = masked[index]
        depth += _depth_change(char)
        if depth < 0:
            return index
        if char in ",;" and depth == 0:
            return index
        index += 1
    return index


def _generic_advance(masked: str, index: int, generics: list[str]) -> int:
    """Advance one step inside a turbofish's type arguments.

    Returns
    -------
    int
        The next offset.
    """
    if masked.startswith("->", index):
        # A function-pointer return inside a type argument ends a generic with
        # no `>` of its own.
        return index + 2
    _generic_step(masked[index], generics)
    return index + 1


def _generic_step(char: str, generics: list[str]) -> None:
    """Apply one character inside a turbofish's type arguments to *generics*."""
    if char == "<":
        generics.append("<")
    elif char == ">":
        # Only an innermost `<` is a generic that `>` can close; a `[` or `(`
        # opened inside one leaves the `>` to an array length's shift or a
        # comparison.
        if generics[-1] == "<":
            generics.pop()
    elif char in "([{":
        generics.append(_RETURN_TYPE_CLOSERS.get(char, "}"))
    elif char in ")]}":
        _close_to(char, generics)


def _header_close(masked: str, after: int, stop: int) -> int | None:
    """Return the offset of the pipe that closes a header opened before *after*.

    *after* is the offset just past the opening pipe. A parameter may carry a
    grouped or-pattern (`|(Slot::Left(x) | Slot::Right(x)): Slot|`) whose inner
    pipes are not the header's end, so the list is read by bracket depth: only
    a `|` outside every `(`, `[` or `{` closes it, and one inside a generic
    type (`Option<A>`) sits inside the type rather than in the parameter list.

    Returns
    -------
    int | None
        The closing pipe's offset, or ``None`` when the header is not closed
        before *stop*.
    """
    openers: list[str] = []
    index = after
    while index < stop:
        char = masked[index]
        if char == "|" and not openers:
            return index
        opened = _header_step(char, openers)
        if opened is False:
            # A closer that matches nothing open (`Foo<u8>)`) leaves the list
            # unread, because nothing after it can be trusted.
            return None
        index += 1
    return None


def _header_step(char: str, openers: list[str]) -> bool:
    """Apply one character of a closure header to *openers*.

    Returns
    -------
    bool
        False when a closer matches nothing open.
    """
    if char in "([{":
        openers.append(_RETURN_TYPE_CLOSERS.get(char, "}"))
        return True
    if char in ")]}":
        return _close_to(char, openers)
    return True


def _closure_headers(
    masked: str, start: int = 0, end: int | None = None
) -> typ.Iterator[ClosureHeader]:
    """Yield each header in *masked* that really opens a closure.

    A bitwise chain can make an opening pipe pair with the first pipe of a
    later `||` header (`a | b; let f = || ..`), consuming the pipe that really
    opens the closure. A rejected single-pipe match therefore resumes just
    after its own opening pipe, so the second pipe of the `||` is read as a
    header's opener. A rejected `||` resumes after both its pipes, because
    resuming on the second would pair it with the next single `|` and swallow
    the source between them. Bitwise expressions are rejected as before.

    *start* and *end* bound the scan, so a caller asking about one offset does
    not read the headers after it.

    Yields
    ------
    ClosureHeader
        Each header that opens a closure, in source order.
    """
    stop = len(masked) if end is None else min(end, len(masked))
    index = start
    while (found := _next_header(masked, index, stop)) is not None:
        opened, close = found
        yield ClosureHeader(opened.start(), close + 1, masked[opened.end() : close])
        index = close + 1


def _next_header(
    masked: str, start: int, stop: int
) -> tuple[re.Match[str], int] | None:
    """Return the next pipe pair that opens a closure, and its closing pipe.

    A rejected single-pipe match resumes just after its own opening pipe, so
    the second pipe of a later `||` is read as a header's opener. A rejected
    `||` resumes after both its pipes, because resuming on the second would
    pair it with the next single `|` and swallow the source between them.

    Returns
    -------
    tuple[re.Match[str], int] | None
        The opening pipe's match and the closing pipe's offset, or None when
        no closed header follows.
    """
    index = start
    while True:
        opened = CLOSURE_OPEN.search(masked, index, stop)
        if opened is None:
            return None
        if _opens_a_closure(masked, opened):
            close = _header_close(masked, opened.end(), stop)
            return None if close is None else (opened, close)
        opening = opened.end() - 1
        index = opening + (2 if masked.startswith("||", opening) else 1)


def closure_pairs(masked: str) -> typ.Iterator[ClosureHeader]:
    """Yield every pipe pair in *masked*, whether or not it opens a closure.

    A caller asking only whether a name appears in some `|..|` list (`|mut
    target|`) must not overlook a list that `_opens_a_closure` rejects: a
    closure whose header follows a `)` or a name's `_` is still a header for
    the purpose of binding a name. The pair's close is found by depth, so a
    grouped or-pattern's inner pipes do not end it.

    Yields
    ------
    ClosureHeader
        Each pipe pair, in source order.
    """
    index = 0
    while True:
        opened = CLOSURE_OPEN.search(masked, index)
        if opened is None:
            return
        close = _header_close(masked, opened.end(), len(masked))
        if close is None:
            return
        yield ClosureHeader(opened.start(), close + 1, masked[opened.end() : close])
        index = close + 1


def closure_spans(masked: str) -> list[tuple[int, int]]:
    """Return the span of every closure written in *masked*.

    A closure's body runs only when the closure is called, however it captures
    the command (`|| command.arg("build")` binds no parameter of that name).
    The span runs from the header's opening `|` through the end of the body,
    so blanking it leaves the calls written beside the closure readable.

    Returns
    -------
    list[tuple[int, int]]
        The half-open spans of each closure, in source order.
    """
    return [
        (header.start, closure_end(masked, header.end))
        for header in _closure_headers(masked)
    ]


def inside_closure(masked: str, start: int, at: int) -> bool:
    """Report whether *at* lies inside a closure written after *start*.

    A closure body runs when the closure is called, not where it is written,
    so a call inside one is not the handoff it looks like. Only a header
    before *at* can hold it, so the headers after *at* are not read.

    Returns
    -------
    bool
        True when a closure's header and body hold *at*.
    """
    return any(
        closure_end(masked, header.end) > at
        for header in _closure_headers(masked, start, at)
    )
