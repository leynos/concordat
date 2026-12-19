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
"""

from __future__ import annotations

import re
import typing as typ

from .rust_source import _depth_change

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
# The opener each closing bracket matches inside a turbofish's type arguments.
# A `>` only closes an innermost `<`, so the shift in an array length
# (`[u8; 4 >> 1]`) or a comparison in a const block is not a generic closer.
_GENERIC_OPENERS: typ.Final = {")": "(", "]": "[", "}": "{", ">": "<"}
# Rust allows whitespace between the `::` and `<` of a turbofish, so the
# opening bracket is found by its token pair rather than as the exact `::<`.
TURBOFISH: typ.Final = re.compile(r"::\s*<")


def generic_arguments_end(masked: str, after: int) -> int | None:
    """Return the offset just past the `>` closing a turbofish's arguments.

    *after* is the offset just past the opening `<` of a `::<` path. The type
    arguments are matched by bracket kind, so commas and arrows inside them
    belong to the types rather than the surrounding expression. A return arrow
    inside a function-pointer type (`fn() -> ()`) closes no generic, and inside
    a const block (`Flag<{ 1 < 2 }>`) only braces are read, so the comparison's
    `<` opens nothing.

    Nested generic arguments (`Vec<&str>`) keep their own `<` and `>` open, so
    only the outer turbofish's `>` ends the list.

    Returns
    -------
    int | None
        The offset just past the outer `>`, or None when it never closes.
    """
    openers: list[str] = ["<"]
    index = after
    while index < len(masked):
        if masked.startswith("->", index):
            index += 2
            continue
        if _generic_closed(openers, masked[index]):
            return index + 1
        index += 1
    return None


def _generic_closed(openers: list[str], char: str) -> bool:
    """Apply one character inside type arguments to *openers*.

    Returns
    -------
    bool
        True when the character closes the turbofish's outermost `<`.
    """
    if openers[-1] == "{":
        _const_brace_step(openers, char)
        return False
    if char in "([{<":
        openers.append(char)
        return False
    if char not in _GENERIC_OPENERS or openers[-1] != _GENERIC_OPENERS[char]:
        return False
    openers.pop()
    return char == ">" and not openers


def _const_brace_step(openers: list[str], char: str) -> None:
    """Apply one character inside a const block to *openers*."""
    match char:
        case "{":
            openers.append("{")
        case "}":
            openers.pop()


def initializer_equals(masked: str, after: int, end: int) -> int | None:
    """Return the offset of the first top-level `=` between *after* and *end*.

    An assignment operator (`==`, `=>`) is not the initializer's `=`, and a
    bracket holds a type or pattern rather than the definition.

    Returns
    -------
    int | None
        The offset of the `=`, or None when none is written before *end*.
    """
    depth = 0
    for index in range(after, min(end, len(masked))):
        char = masked[index]
        if _is_initializer_equals(masked, index, depth):
            return index
        depth = _bracket_depth_after(char, depth)
    return None


def _is_initializer_equals(masked: str, index: int, depth: int) -> bool:
    """Report whether the character at *index* is a top-level assignment `=`.

    Returns
    -------
    bool
        True for an assignment `=` outside every bracket.
    """
    if depth or masked[index] != "=":
        return False
    return _is_assignment_equals(masked, index)


def _is_assignment_equals(masked: str, index: int) -> bool:
    """Report whether the `=` at *index* is an assignment rather than an operator.

    Returns
    -------
    bool
        True when the `=` is not part of `==`, `=>`, `!=`, `<=` or `>=`.
    """
    following = masked[index + 1 : index + 2]
    previous = masked[index - 1 : index] if index else ""
    return following not in "=>" and previous not in "=!<>"


def _bracket_depth_after(char: str, depth: int) -> int:
    """Return the bracket depth after reading *char*.

    Returns
    -------
    int
        One deeper for an opener, one shallower for a closer, unchanged
        otherwise.
    """
    if char in "([{":
        return depth + 1
    if char in ")]}":
        return max(depth - 1, 0)
    return depth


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
        following = _depth_after(masked, index, openers, enter_braces=enter_braces)
        if following is None:
            yield index, None
            return
        index = following


def _depth_after(
    masked: str, index: int, openers: list[str], *, enter_braces: bool
) -> int | None:
    """Apply one character of *masked* to *openers*.

    Returns
    -------
    int | None
        The next index, or None when a closer matched nothing.
    """
    if masked.startswith("->", index):
        return index + 2
    char = masked[index]
    inside_brace = bool(openers) and openers[-1] == "{"
    if inside_brace:
        _brace_step(char, openers)
        return index + 1
    return _top_step(char, index, openers, enter_braces=enter_braces)


def _brace_step(char: str, openers: list[str]) -> None:
    """Apply a character inside a brace to *openers*, in place."""
    match char:
        case "{":
            openers.append("{")
        case "}":
            openers.pop()


def _top_step(
    char: str, index: int, openers: list[str], *, enter_braces: bool
) -> int | None:
    """Apply a character outside braces to *openers*.

    Returns
    -------
    int | None
        The next index, or None when a closer matched nothing.
    """
    if char in ")]":
        return index + 1 if _close_bracket(char, openers) else None
    if char in "([<":
        openers.append(char)
    elif char == "{":
        _open_brace_in(openers, enter_braces=enter_braces)
    elif char == ">":
        _close_generic_in(openers)
    return index + 1


def _open_brace_in(openers: list[str], *, enter_braces: bool) -> None:
    """Open a brace in *openers* when the scan enters braces."""
    if openers or enter_braces:
        openers.append("{")


def _close_generic_in(openers: list[str]) -> None:
    """Close an innermost generic opener in *openers*."""
    if openers and openers[-1] == "<":
        openers.pop()


def _close_bracket(char: str, openers: list[str]) -> bool:
    """Pop *openers* back to the opener matching *char*, reporting success.

    Returns
    -------
    bool
        False when no matching opener is open.
    """
    opened = _OPENER[char]
    if opened not in openers:
        return False
    while openers[-1] != opened:
        openers.pop()
    openers.pop()
    return True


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
        depth = max(depth + _depth_change(masked[index]), 0)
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
        if depth == 0 and _is_parameter_paren(masked, start, index):
            return index
    return None


def _is_parameter_paren(masked: str, start: int, index: int) -> bool:
    """Report whether the `(` at *index* is a parameter list's opener.

    Returns
    -------
    bool
        True for a `(` that is not a restricted-visibility parenthesis.
    """
    if masked[index] != "(":
        return False
    return _VISIBILITY.search(masked, start, index) is None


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


def _read_parameters(masked: str, start: int) -> tuple[str, int, list[str]] | None:
    """Return a function's parameter text, list end and split parameters.

    Returns
    -------
    tuple[str, int, list[str]] | None
        The text inside the parentheses, the offset of the closing `)`, and
        the parameters in order; None when the list cannot be read.
    """
    open_at = _parameter_open(masked, start)
    if open_at is None:
        return None
    close_at = _parameter_close(masked, open_at)
    if close_at is None:
        return None
    parameters = masked[open_at + 1 : close_at]
    return parameters, close_at, _split_parameters(parameters)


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
    read = _read_parameters(masked, definition_end)
    if read is None:
        return None
    parameters, close_at, parts = read
    if SELF_RECEIVER.match(parameters):
        return None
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
        depth = _part_depth(char, depth)
        if _type_delimiter_at(part, index, char, depth):
            return part[:index]
    return part


def _part_depth(char: str, depth: int) -> int:
    """Return the bracket depth after reading *char* within a parameter.

    Returns
    -------
    int
        The updated depth.
    """
    if char in "([{":
        return depth + 1
    if char in ")]}":
        return max(depth - 1, 0)
    return depth


def _type_delimiter_at(part: str, index: int, char: str, depth: int) -> bool:
    """Report whether the colon at *index* separates a binding from its type.

    Returns
    -------
    bool
        True for a single `:` outside every bracket.
    """
    if char != ":" or depth:
        return False
    before = part[index - 1] if index else ""
    if before == ":":
        return False
    after = part[index + 1] if index + 1 < len(part) else ""
    return after != ":"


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
    read = _read_parameters(masked, start)
    if read is None:
        return False
    parameters, _close_at, parts = read
    if SELF_RECEIVER.match(parameters):
        parts = parts[1:]
    bound = re.compile(rf"\b{re.escape(name)}\b")
    return any(_pattern_mentions(part, bound) for part in parts)


def _pattern_mentions(part: str, bound: re.Pattern[str]) -> bool:
    """Report whether a parameter's binding pattern mentions the name.

    Returns
    -------
    bool
        True for a patterned parameter whose binding names the name.
    """
    if not part.strip():
        return False
    if PARAMETER.fullmatch(part) is not None:
        return False
    return bound.search(_binding_pattern(part)) is not None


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
    read = _read_parameters(masked, start)
    if read is None:
        return []
    parameters, _close_at, parts = read
    if SELF_RECEIVER.match(parameters):
        parts = parts[1:]
    names: list[str] = []
    for part in parts:
        found = PARAMETER.fullmatch(part)
        if found is not None:
            names.append(found["name"])
    return names
