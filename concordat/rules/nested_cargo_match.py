"""Find the match arms whose patterns bind a name at a call site.

A `match` arm's pattern binds every name it mentions, so
`match callback { configure => configure(..) }` calls the bound value; the
scope ends with the arm's body, and it reaches the arm's guard too, because the
pattern is in scope there (`configure if configure(..) => ..`). The readers
here locate the arms and the blocks that hold a call, and which blocks enclose
the call, because both questions are answered by the same brace walk: which
blocks enclose the call, and which of them is a match; a brace that merely
holds the call in an `if` or a loop is not an arm.

Blocks are identified by the offset of their opening brace rather than by
their depth, so two sibling blocks at the same depth are told apart. A sibling
block that has closed does not enclose the call, which is what keeps its
pattern or item out of the answer.
"""

from __future__ import annotations

import re
import typing as typ

from .nested_cargo_syntax import TURBOFISH, generic_arguments_end, top_level_item
from .rust_source import scan_balanced

# An arm arrow, its guard's `if`, and the brackets that hold a pattern
# together. A pattern's own comma (`(configure, other) =>`) is inside its
# parentheses, so only a comma at the arm's own level ends one. The guard is
# what makes the pattern's bindings visible to the call written in it.
_ARM_TOKENS: typ.Final = re.compile(r"=>|\bif\b|[()\[\]{},]")
# The arm's arrow, possibly followed by whitespace, directly before a brace.
# Only that brace opens the arm's body; a struct literal's brace closes an
# inner expression and leaves the arm's binding in scope.
_ARROW_TAIL: typ.Final = re.compile(r"=>\s*$")
# A pattern that can never match, used when only the arm's state is wanted.
_EMPTY_BOUND: typ.Final = re.compile(r"(?!)")


class _ArmState(typ.NamedTuple):
    """What the arm scan has read so far.

    Attributes
    ----------
    depth:
        The bracket depth at the token.
    body_depth:
        The depth of the arm body's block, or 0 when no body block opened.
    pattern_start:
        The offset where the active arm's pattern begins.
    binds:
        True when the active arm's pattern mentions the name.
    in_body:
        True once the arm's arrow has been read.
    in_guard:
        True once a depth-zero `if` has opened the arm's guard.
    """

    depth: int = 0
    body_depth: int = 0
    pattern_start: int = 0
    binds: bool = False
    in_body: bool = False
    in_guard: bool = False


def _arm_pattern_binds(segment: str, name: str) -> bool:
    """Report whether the arm holding the segment's end binds *name*.

    Only one arm is active at the call, so only the pattern of the arm whose
    body the segment ends in counts; an earlier sibling arm's binding ends
    with that arm. The pattern is the text between the arm's start and its
    `=>`, where an arm at the match's own level ends at a comma, and an arm
    whose body is a block also ends at the block's closing brace, because Rust
    lets that comma be left out; only a brace written directly after the arrow
    opens that body, while a struct literal's brace leaves the binding in
    scope. Only an arrow outside brackets starts an arm
    body; an arrow deeper in one belongs to a match the body holds. A closing
    bracket that is not a block's brace does not end the arm: the binding is in
    scope for the whole expression, so `configure => noop() + configure(..)`
    still holds its arm after `noop()` closes. A guard is part of the arm's
    scope too: `configure if configure(..) => ..` calls the bound value, so a
    depth-zero `if` before the arrow measures the pattern before it and leaves
    the arm active through the guard. A segment that ends inside a pattern
    rather than a body holds no call, so it binds nothing.

    Returns
    -------
    bool
        True when the active arm's pattern mentions *name* as a whole word.
    """
    bound = re.compile(rf"\b{re.escape(name)}\b")
    state = _ArmState()
    for found in _arm_tokens(segment):
        state = _arm_step(segment, found, bound, state)
    return state.binds if (state.in_body or state.in_guard) else False


def _arm_tokens(segment: str) -> typ.Iterator[re.Match[str]]:
    """Yield the arm tokens outside every turbofish's generic arguments.

    A comma between generic arguments (`inspect::<u8, u16>`) separates types,
    not arms, so it must not end the active pattern. Brackets inside the
    generic arguments belong to the types for the same reason.

    Yields
    ------
    re.Match[str]
        Each arm token in source order.
    """
    index = 0
    while index < len(segment):
        found = _ARM_TOKENS.search(segment, index)
        generic = TURBOFISH.search(segment, index)
        if _generic_comes_first(found, generic):
            if generic is None:
                return
            end = generic_arguments_end(segment, generic.end())
            if end is None:
                return
            index = end
            continue
        if found is None:
            return
        yield found
        index = found.end()


def _generic_comes_first(
    found: re.Match[str] | None, generic: re.Match[str] | None
) -> bool:
    """Report whether a turbofish begins before the next arm token.

    Returns
    -------
    bool
        True when a generic argument list starts before *found*, or no token
        was found at all.
    """
    if generic is None:
        return False
    return found is None or generic.start() < found.start()


def _arm_step(
    segment: str,
    found: re.Match[str],
    bound: re.Pattern[str],
    state: _ArmState,
) -> _ArmState:
    """Return the arm-scan state after the token at *found*.

    Returns
    -------
    _ArmState
        The updated state.
    """
    mark = found.group()
    if mark in "([{":
        return _open_bracket_step(segment, mark, found.start(), state)
    if mark in ")]}":
        return _close_bracket_step(mark, found.end(), state)
    if state.depth:
        return state
    return _plain_arm_token(segment, found, bound, state)


def _open_bracket_step(segment: str, mark: str, at: int, state: _ArmState) -> _ArmState:
    """Return the state after an opening bracket at *at*.

    Returns
    -------
    _ArmState
        The updated state.
    """
    depth = state.depth + 1
    if _arrow_opens_body(segment, mark, at, in_body=state.in_body):
        return state._replace(depth=depth, body_depth=depth)
    return state._replace(depth=depth)


def _close_bracket_step(mark: str, end: int, state: _ArmState) -> _ArmState:
    """Return the state after a closing bracket ending at *end*.

    Returns
    -------
    _ArmState
        The updated state.
    """
    depth = max(state.depth - 1, 0)
    if _arm_body_closes(
        mark, depth, in_body=state.in_body, body_depth=state.body_depth
    ):
        # The arm body's block has ended, so the next arm's pattern begins
        # after its closing brace.
        return state._replace(
            depth=depth, in_body=False, body_depth=0, pattern_start=end
        )
    return state._replace(depth=depth)


def _plain_arm_token(
    segment: str,
    found: re.Match[str],
    bound: re.Pattern[str],
    state: _ArmState,
) -> _ArmState:
    """Return the state after an unbracketed arm token.

    Returns
    -------
    _ArmState
        The updated state.
    """
    mark = found.group()
    if mark == "if":
        return _guard_start(segment, found.start(), bound, state)
    if mark == "=>":
        return _arrow_step(segment, found.start(), bound, state)
    return state._replace(in_body=False, in_guard=False, pattern_start=found.end())


def _guard_start(
    segment: str, at: int, bound: re.Pattern[str], state: _ArmState
) -> _ArmState:
    """Return the state after an arm's guard `if` at *at*.

    Returns
    -------
    _ArmState
        The updated state, unchanged when the `if` is inside the body or guard.
    """
    if state.in_body or state.in_guard:
        # The body's or the guard's own `if` decides nothing about the arm;
        # only the first one, before the arrow, opens the guard.
        return state
    # The pattern's bindings are in scope in the guard, so the arm is active
    # from here to the arrow even though the arrow is still to come.
    pattern = segment[state.pattern_start : at]
    return state._replace(binds=bound.search(pattern) is not None, in_guard=True)


def _arrow_step(
    segment: str, at: int, bound: re.Pattern[str], state: _ArmState
) -> _ArmState:
    """Return the state after an arm's arrow at *at*.

    Returns
    -------
    _ArmState
        The updated state.
    """
    binds = state.binds
    if not state.in_guard:
        binds = bound.search(segment[state.pattern_start : at]) is not None
    return state._replace(binds=binds, in_guard=False, in_body=True)


def _arrow_opens_body(segment: str, mark: str, at: int, *, in_body: bool) -> bool:
    """Report whether a brace at *at* opens the arm's body block.

    Only a brace written directly after the arm's arrow opens the arm body; a
    struct literal (`Value { n: 0 }`) closes an inner expression and leaves the
    binding in scope.

    Returns
    -------
    bool
        True when the brace directly follows the arm's arrow.
    """
    if mark != "{" or not in_body:
        return False
    return _ARROW_TAIL.search(segment, 0, at) is not None


def _arm_body_closes(mark: str, depth: int, *, in_body: bool, body_depth: int) -> bool:
    """Report whether a closing brace ends the arm's body block.

    Returns
    -------
    bool
        True when the brace closes the block the arm's arrow opened.
    """
    if not in_body or not body_depth:
        return False
    return mark == "}" and depth == 0


# Only a `match` writes arms, so only the brace it opens holds patterns. An
# `if` beside the call (`if flag {}`) would otherwise be read as an arm guard
# whose condition is a pattern.
_MATCH: typ.Final = re.compile(r"\bmatch\b")
# Keywords that can prefix a block expression used directly as a scrutinee.
_SCRUTINEE_BLOCK_PREFIX: typ.Final = re.compile(
    r"^\s*(?:async(?:\s+move)?|unsafe|const|loop)\s*$"
)


def _opens_a_match(masked: str, base: int, brace: int) -> bool:
    """Report whether the brace at *brace* opens a `match` body.

    A `match` keyword's own item is the first brace or `;` at its level, so the
    body brace is confirmed by reading the scrutinee from the keyword to it:
    `match (a, b) { .. }` holds brackets before its body, and each is matched
    rather than mistaken for the boundary. A scrutinee that is itself a block
    (`match { hook() } { .. }`) or a keyword-prefixed block
    (`match unsafe { hook() } { .. }`) is skipped whole, so the arm list is the
    brace after it rather than the scrutinee's own brace.

    Returns
    -------
    bool
        True when a `match` written between *base* and *brace* opens the block
        at *brace*.
    """
    for found in _MATCH.finditer(masked, base, brace):
        item = top_level_item(masked, found.end())
        if _arm_brace_of(masked, found.end(), item, brace):
            return True
    return False


def _arm_brace_of(
    masked: str,
    after: int,
    item: tuple[int, str] | None,
    brace: int,
) -> bool:
    """Report whether the match's first item opens the block at *brace*.

    A scrutinee that is itself a block (`match { hook() } { .. }`) or a
    keyword-prefixed block (`match unsafe { hook() } { .. }`) begins before
    the arm list, so that brace is skipped whole and the arm list is the brace
    after it. Any other first brace is the arm list itself: an earlier match's
    body (`match flag { .. } if flag { .. }`) must not be skipped as though it
    were this match's scrutinee.

    Returns
    -------
    bool
        True when the item's brace, after a leading scrutinee block, is
        *brace*.
    """
    if item is None:
        return False
    index, char = item
    if char != "{":
        return False
    prefix = masked[after:index]
    if not prefix.strip() or _SCRUTINEE_BLOCK_PREFIX.match(prefix):
        close = scan_balanced(masked, index)
        if close is None:
            return False
        item = top_level_item(masked, close)
    return item == (brace, "{")


def match_arm_binds(masked: str, name: str, start: int, at: int) -> bool:
    """Report whether the match arm holding *at* binds *name*.

    A pattern binds every name it mentions, so a call written with that name
    reaches the bound value rather than the free function:
    `match callback { configure => configure(&mut command) }` calls the
    callback. The blocks open at the call are read from the innermost out,
    because the arm's body may be a block of its own: the match brace is the
    one whose text holds the arm's `=>`. Only a brace confirmed to open a
    `match` body is read, because an ordinary `if` condition is not an arm's
    guard and its names are not bindings.

    Returns
    -------
    bool
        True when an arm pattern enclosing *at* mentions *name*.
    """
    blocks = open_braces(masked, start, at)
    return any(
        _arm_pattern_binds(masked[brace + 1 : at], name)
        for brace in reversed(blocks)
        if _opens_a_match(masked, start, brace)
    )


def open_braces(masked: str, base: int, at: int) -> list[int]:
    """Return the offsets of the braces open at *at*, scanning from *base*.

    The offsets identify the blocks rather than their depth, so two sibling
    blocks that sit at the same depth are told apart.

    Returns
    -------
    list[int]
        The opening braces still unclosed at *at*, outermost first.
    """
    openers: list[int] = []
    for index in range(base, min(at, len(masked))):
        char = masked[index]
        if char == "{":
            openers.append(index)
        elif char == "}" and openers:
            openers.pop()
    return openers


def in_match_pattern(masked: str, at: int) -> bool:
    """Report whether *at* lies in a match arm's pattern before its `=>`.

    A leading or grouped or-pattern writes a `|` where an expression can begin,
    so it can look like a closure header. The innermost enclosing match body is
    found and its arm state is read up to *at*: a separator inside a pattern is
    not a closure, while a `|` after an arrow or in an arm's guard is an
    expression and may open one.

    Returns
    -------
    bool
        True when *at* is in an arm's pattern rather than its body or guard.
    """
    for brace in reversed(open_braces(masked, 0, at)):
        if not _opens_a_match(masked, 0, brace):
            continue
        segment = masked[brace + 1 : at]
        state = _ArmState()
        for found in _arm_tokens(segment):
            state = _arm_step(segment, found, _EMPTY_BOUND, state)
        return not state.in_body and not state.in_guard
    return False
