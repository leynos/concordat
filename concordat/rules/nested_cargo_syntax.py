"""Read a Rust signature and body by bracket depth, without a parser.

The nested-cargo spawn reader finds a helper's parameters and body in text, so
it has to tell `,`, `;` and brackets that structure the item from the same
characters inside a type. Generics hold commas (`Result<A, B, E>`), arrays hold
semicolons (`[u8; 4]`), const blocks hold comparisons (`Flag<{ 1 < 2 }>`), and
a return arrow's `>` closes no generic. Each question here is answered against
one depth scan (:func:`_depths`) that counts the openers still unclosed, so `>`
closes only a `<` and a brace at the top level is the item's own body.

A brace inside a const block is read as depth and not as structure, and inside
a block only braces are read, because the scan's callers only ever look at a
signature or an item's first delimiter.

A parameter that is a pattern rather than a plain `name: Type` is read for the
names it binds, because `fn run((configure,): ..)` binds `configure` in the
caller's scope just as a `let` does. A struct pattern's field colon
(`Callbacks { setup: configure }: ..`) is not the delimiter before the type,
and a pattern's own commas do not split the parameter from its neighbour.

A closure's header and body are located here too, because the scan reads the
same span in three places: the statement reader blanks every closure, since its
body runs only when the closure is called, whether it names a parameter or
captures the command (`|| command.arg("build")`); the handoff reader declines a
helper call written inside such a body for the same reason; and a closure's own
parameter of the command's name hides the name only inside that span. A `|`
that follows an operand is bitwise or rather than a header, so
`a | command.arg("build") | b` holds no closure, and a `?` ends its operand, so
`ready()? || { .. }` is a boolean operator rather than a header; an `async`
qualifier stands where an expression begins even though it ends in a letter, so
`async || { .. }` is a header just as `move ||` is. A header's closing pipe is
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

from .rust_source import scan_balanced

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


# A `self` receiver makes the parameter the command reaches ambiguous, so a
# helper's own list is declined rather than guessed. A caller's list is still
# read past it, because a later parameter can shadow a helper name.
SELF_RECEIVER: typ.Final = re.compile(r"\s*(?:&\s*(?:'\w+\s*)?)?(?:mut\s+)?self\b")
# Only a plain `[mut] name: Type` parameter names a value the helper can use.
PARAMETER: typ.Final = re.compile(
    r"\s*(?:mut\s+)?(?P<name>[A-Za-z_]\w*)\s*:\s*\S[\s\S]*"
)


_OPENER: typ.Final = {")": "(", "]": "["}
# `pub(crate)` is a parenthesis that holds no parameter, so it is not the list.
_VISIBILITY: typ.Final = re.compile(r"\bpub\s*$")


def _depths(
    masked: str, start: int, *, enter_braces: bool = False
) -> typ.Iterator[tuple[int, int | None]]:
    """Yield each offset from *start* with the number of openers before it.

    A const block (`Tag<{ 1 + 1 }>`) counts as one level, and inside it only
    braces are read, so a `<` there is a comparison and not a generic opener.
    A brace at the top level is the item's own body and is reported at depth
    zero rather than entered, unless *enter_braces* asks for it: in a parameter
    list a brace is a struct pattern or a const block, never a body, so its
    field commas must stay inside the parameter. A return arrow is skipped
    whole.

    A `>` closes a `<` only when the `<` is still the innermost opener, so the
    `>` of an array length's shift (`[u8; 4 >> 1]`, and `Option<[u8; 4 >> 1]>`
    around it) is an operator rather than a closer. A `)` or `]` that opens
    nothing ends the scan with an unknown depth, because nothing after it can
    be trusted.

    Yields
    ------
    tuple[int, int | None]
        Each offset, with the openers still unclosed before it, or ``None``
        when a closer matched nothing.
    """
    openers: list[str] = []
    index = start
    while index < len(masked):
        yield index, len(openers)
        char = masked[index]
        if masked.startswith("->", index):
            index += 2
            continue
        inside_brace = bool(openers) and openers[-1] == "{"
        if char == "{":
            if openers or enter_braces:
                openers.append("{")
        elif char == "}":
            if inside_brace:
                openers.pop()
        elif char in "([<" and not inside_brace:
            openers.append(char)
        elif char == ">" and not inside_brace:
            # Only an innermost `<` is a generic that `>` can close. A `[` or
            # `(` opened inside one is still open here, so the `>` belongs to a
            # shift in an array length or a comparison, not to a type.
            if openers and openers[-1] == "<":
                openers.pop()
        elif char in ")]" and not inside_brace:
            opened = _OPENER[char]
            if opened in openers:
                while openers[-1] != opened:
                    openers.pop()
                openers.pop()
            else:
                yield index, None
                return
        index += 1


def top_level_item(masked: str, start: int) -> tuple[int, str] | None:
    """Return the first `{` or `;` after *start* that sits outside any bracket.

    A signature can hold a `;` inside an array length (`[u8; 4]`), and generics
    can hold a brace in a const argument (`Tag<{ 1 + 1 }>`), so only a
    delimiter at depth zero ends the item. A stray closing bracket or the end
    of the file leaves the item unfinished.

    Returns
    -------
    tuple[int, str] | None
        The offset and the character found, or None when the item does not
        close cleanly.
    """
    for index, depth in _depths(masked, start):
        if depth is None:
            return None
        if depth:
            continue
        match masked[index]:
            case "{" | ";":
                return index, masked[index]
            case "}":
                return None
    return None


# A `return` ends the path it sits on, so a call after it is conditional.
_RETURN: typ.Final = re.compile(r"\breturn\b")


def _returns_unconditionally(piece: str, at: int) -> bool:
    """Report whether the `return` at *at* runs on every path through *piece*.

    Each piece is split at the helper body's own depth, so its brackets balance
    and a `return` with none opened before it in the piece sits at the helper's
    top level. A `return` inside a block (`if flag { return; }`) ends only that
    path, so it leaves the statements after the block reachable.

    Returns
    -------
    bool
        True when no bracket opened before the `return` still holds it.
    """
    depth = 0
    for char in piece[:at]:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
    return depth == 0


def _next_at_depth_zero(
    masked: str, start: int, pattern: re.Pattern[str]
) -> re.Match[str] | None:
    """Return the first match of *pattern* written outside every bracket.

    A constructor nested inside the command's own argument
    (`command.arg(Command::new("git")..)`) is that argument's value, not a new
    command, so the window must not end there. Only a match at the window's own
    bracket depth begins another command.

    Returns
    -------
    re.Match[str] | None
        The first match at depth zero, or None when none is written.
    """
    depth = 0
    index = start
    while index < len(masked):
        if depth == 0:
            found = pattern.match(masked, index)
            if found is not None:
                return found
        char = masked[index]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(depth - 1, 0)
        index += 1
    return None


def _blanked_return(masked: str) -> str:
    """Return *masked* with the `return` keyword replaced by spaces.

    The blanked text keeps its length, so an offset taken from it still names
    the same character in the text as written.

    Returns
    -------
    str
        The text with every `return` blanked.
    """
    return _RETURN.sub(lambda found: " " * len(found[0]), masked)


def _parameter_open(masked: str, start: int) -> int | None:
    """Return the offset of the `(` that opens a parameter list after *start*.

    Generics may hold their own parentheses (`F: Fn()`) and return arrows
    (`F: Fn() -> ()`), so only a `(` at bracket depth zero opens the parameter
    list, and the `>` of an arrow does not close a generic. A restricted
    visibility (`pub(crate) fn run(..)`) is a parenthesis of its own, so the
    one after `pub` is skipped rather than read as the parameter list.

    Returns
    -------
    int | None
        The offset of the `(`, or None when none follows at depth zero.
    """
    for index, depth in _depths(masked, start):
        if depth is None:
            return None
        if masked[index] != "(" or depth:
            continue
        if _VISIBILITY.search(masked, start, index) is None:
            return index
    return None


def _parameter_close(masked: str, open_at: int) -> int | None:
    """Return the offset of the `)` that closes the parameter list at *open_at*.

    Returns
    -------
    int | None
        The offset of the closing `)`, or None when the list never closes.
    """
    depth = 0
    for index in range(open_at, len(masked)):
        match masked[index]:
            case "(":
                depth += 1
            case ")":
                depth -= 1
                if depth == 0:
                    return index
    return None


def _split_parameters(parameters: str) -> list[str]:
    """Split a parameter list on the commas that sit outside brackets.

    A generic type (`Result<A, B, E>`), an array length (`[u8; 4]`), a
    function-pointer return (`fn() -> ()`) or a struct pattern
    (`Pair { first, command: other }`) keeps its commas, so a position still
    indexes the parameter the caller passed. The `>` of a return arrow is not a
    generic closer, a comparison inside a const block (`Flag<{ 1 < 2 }>`) is
    not a generic opener, and the `>>` of an array length (`[u8; 4 >> 1]`) is a
    shift, not a closer.

    Returns
    -------
    list[str]
        The parameters in order; an empty trailing entry is kept so positions
        do not shift.
    """
    parts: list[str] = []
    start = 0
    for index, depth in _depths(parameters, 0, enter_braces=True):
        if parameters[index] == "," and depth == 0:
            parts.append(parameters[start:index])
            start = index + 1
    parts.append(parameters[start:])
    return parts


def _parameter_at(
    masked: str, definition_end: int, position: int
) -> tuple[str, int] | None:
    """Return the parameter at *position* and the offset closing its list.

    Only a plain `[mut] name: Type` parameter names the command the helper
    receives. A `self` receiver or a more elaborate parameter hides which
    value the command reaches, so the callee is declined instead of guessed.

    Returns
    -------
    tuple[str, int] | None
        The parameter's name and the offset of the closing `)`, or None when
        the list cannot be read or the position holds no simple parameter.
    """
    open_at = _parameter_open(masked, definition_end)
    if open_at is None:
        return None
    close_at = _parameter_close(masked, open_at)
    if close_at is None:
        return None
    parameters = masked[open_at + 1 : close_at]
    if SELF_RECEIVER.match(parameters):
        return None
    parts = _split_parameters(parameters)
    if position >= len(parts):
        return None
    found = PARAMETER.fullmatch(parts[position])
    return None if found is None else (found["name"], close_at)


def _body_span(
    masked: str, closers: dict[int, int], start: int
) -> tuple[int, int] | None:
    """Return the body offsets of a function whose signature ends at *start*.

    The body is the matched brace pair, so a `;` in the signature or a brace
    in a nested item cannot end it early.

    Returns
    -------
    tuple[int, int] | None
        The offsets just inside the braces, or None for a declaration (`fn
        f(..);`) or an unbalanced body.
    """
    item = top_level_item(masked, start)
    if item is None or item[1] != "{":
        return None
    end = closers.get(item[0])
    return None if end is None else (item[0] + 1, end - 1)


def _binding_pattern(part: str) -> str:
    """Return the binding a parameter writes before its type delimiter.

    A struct pattern's first colon belongs to a field
    (`Callbacks { setup: configure }: Callbacks`), so the delimiter is the
    first `:` that no bracket holds. A `::` is a path separator, not the
    delimiter, however it is spaced.

    Returns
    -------
    str
        The parameter's binding text, or the whole parameter when it holds no
        delimiter.
    """
    depth = 0
    for index, char in enumerate(part):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(depth - 1, 0)
        elif char == ":" and depth == 0:
            before = part[index - 1] if index else ""
            after = part[index + 1] if index + 1 < len(part) else ""
            if before != ":" and after != ":":
                return part[:index]
    return part


def pattern_binds(masked: str, start: int, name: str) -> bool:
    """Report whether a parameter pattern binds *name*.

    A tuple or struct pattern (`fn run((configure,): (fn(&mut Command),))`)
    binds names the plain reader cannot see. When one of them is a helper's
    name, the caller's scope is uncertain and the handoff is declined rather
    than attributed to a same-file function. Only the text before the
    parameter's type delimiter is a binding pattern; the type after it names no
    value, and a struct pattern's field colon is not that delimiter.

    Returns
    -------
    bool
        True when the list can be read and a non-plain parameter's pattern
        mentions *name*.
    """
    open_at = _parameter_open(masked, start)
    if open_at is None:
        return False
    close_at = _parameter_close(masked, open_at)
    if close_at is None:
        return False
    parameters = masked[open_at + 1 : close_at]
    parts = _split_parameters(parameters)
    if SELF_RECEIVER.match(parameters):
        parts = parts[1:]
    bound = re.compile(rf"\b{re.escape(name)}\b")
    for part in parts:
        if not part.strip() or PARAMETER.fullmatch(part) is not None:
            continue
        if bound.search(_binding_pattern(part)) is not None:
            return True
    return False


def parameter_names(masked: str, start: int) -> list[str]:
    """Return the plain `name: Type` parameters of the function after *start*.

    A caller's own parameter shadows a free function of the same name, so the
    caller's list is read at the call site. A `self` receiver names the value
    the method is called on, not a callback, so it is skipped rather than
    ending the list; a named parameter after it still shadows a helper.

    Returns
    -------
    list[str]
        The names of the plain parameters, in order; empty when the list cannot
        be read or holds only a receiver.
    """
    open_at = _parameter_open(masked, start)
    if open_at is None:
        return []
    close_at = _parameter_close(masked, open_at)
    if close_at is None:
        return []
    parameters = masked[open_at + 1 : close_at]
    parts = _split_parameters(parameters)
    if SELF_RECEIVER.match(parameters):
        parts = parts[1:]
    names: list[str] = []
    for part in parts:
        found = PARAMETER.fullmatch(part)
        if found is not None:
            names.append(found["name"])
    return names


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
    before = masked[: found.start()].rstrip()
    if not before:
        return True
    if re.search(r"(?<!\w)async$", before) is not None:
        return True
    if re.search(r"(?<!\w)(?:return|break)(?:\s+'[A-Za-z_]\w*)?$", before) is not None:
        return True
    last = before[-1]
    return last != "_" and not (last.isalnum() or last in _OPERAND_END)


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
    index = after
    while index < len(masked) and masked[index].isspace():
        index += 1
    if not masked.startswith("->", index):
        return index, False
    index += 2
    openers: list[str] = []
    while index < len(masked):
        if masked.startswith("->", index):
            # The `>` of a function-pointer return (`fn() -> ()`) closes no
            # generic, so it must not be counted as one.
            index += 2
            continue
        char = masked[index]
        inside_brace = bool(openers) and openers[-1] == "{"
        if char == "{":
            if not openers:
                break
            openers.append("{")
        elif inside_brace:
            if char == "}":
                openers.pop()
        elif char in _RETURN_TYPE_CLOSERS:
            openers.append(_RETURN_TYPE_CLOSERS[char])
        elif char in ")]>":
            if not openers:
                break
            # A closer with no matching opener (`4 >> 1`'s comparison inside
            # an array's length) is an operator; one that matches an opener
            # further down closes that bracket and anything still open inside
            # it, such as an ambiguous `<` in `[u8; N < 4]`.
            if char in openers:
                while openers.pop() != char:
                    pass
        elif not openers and char in ",;":
            break
        index += 1
    while index < len(masked) and masked[index].isspace():
        index += 1
    return index, True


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
            if masked.startswith("->", index):
                # A function-pointer return inside a type argument ends a
                # generic with no `>` of its own.
                index += 2
                continue
            char = masked[index]
            if char == "<":
                generics.append("<")
            elif char == ">":
                # Only an innermost `<` is a generic that `>` can close; a `[`
                # or `(` opened inside one leaves the `>` to an array length's
                # shift or a comparison.
                if generics[-1] == "<":
                    generics.pop()
            elif char in "([{":
                generics.append(_RETURN_TYPE_CLOSERS.get(char, "}"))
            elif char in ")]}" and char in generics:
                while generics.pop() != char:
                    pass
            index += 1
            continue
        if masked.startswith("::<", index):
            generics.append("<")
            index += 3
            continue
        char = masked[index]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            if depth == 0:
                return index
            depth -= 1
        elif char in ",;" and depth == 0:
            return index
        index += 1
    return index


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
        if char in "([{":
            openers.append(_RETURN_TYPE_CLOSERS.get(char, "}"))
        elif char in ")]}":
            # A closer that matches nothing open (`Foo<u8>)`) leaves the list
            # unread, because nothing after it can be trusted.
            if char not in openers:
                return None
            while openers.pop() != char:
                pass
        elif char == "|" and not openers:
            return index
        index += 1
    return None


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
    while True:
        opened = CLOSURE_OPEN.search(masked, index, stop)
        if opened is None:
            return
        opening = opened.end() - 1
        if not _opens_a_closure(masked, opened):
            index = opening + (2 if masked.startswith("||", opening) else 1)
            continue
        close = _header_close(masked, opened.end(), stop)
        if close is None:
            return
        yield ClosureHeader(opened.start(), close + 1, masked[opened.end() : close])
        index = close + 1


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
