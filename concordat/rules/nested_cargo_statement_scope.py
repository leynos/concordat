"""Decide which statements still reach the command, and where its name moves.

A command's name can be rebound by a declaration, a loop pattern or an
assignment; the pattern here finds that move and tells which statement still
calls the command rather than another receiver. A short circuit before a launch
is asked whether its operand still holds the launch, so a launch after a comma,
a closing bracket or a finished control-flow condition is unconditional. A call
is checked for a short circuit only back to its own bracket or statement
boundary; an earlier call's balanced argument list on the same chain is skipped
whole, so an enclosing operator still reaches a later call while an operator in
a header or an earlier argument does not guard it.
"""

from __future__ import annotations

import re

from .nested_cargo_receivers import (
    _matching_opener,
    _opens_a_group,
    call_chains,
    owns_chain,
    reaches_through,
)
from .nested_cargo_window import SHORT_CIRCUIT
from .rust_source import _depth_change


def _owns_statement(masked: str, start: int, end: int, name: str | None) -> bool:
    """Report whether the statement from *start* to *end* calls the command.

    A statement may mention another command first
    (`(other.get_program(), command.arg(..))`), so every chain in it is
    checked rather than only the one it opens with: the second element still
    runs. A statement that only calls another receiver owns none of them.

    Returns
    -------
    bool
        True when one of the statement's own chains is called on the command.
    """
    return any(owns_chain(chain, name) for chain in call_chains(masked, start, end))


def _rebinding(name: str | None) -> re.Pattern[str] | None:
    """Return the pattern that moves *name* to another value, if it is bound.

    A `let`, a loop variable or a plain assignment to the command's name gives
    it a new value: the caller's command is no longer what the name denotes. A
    destructuring pattern binds the name without writing `let name`
    (`let (mut cmd,) = (other,)`), so it is read as the declaration it is, and
    a loop's pattern is read the same way
    (`for (mut command,) in [(other,)]`). A binding that borrows the value
    (`let ref command = ..`) denotes the borrowed value, so it moves the name
    in the same way. A declaration only moves the name inside the block that
    declares it, a loop's binding only inside the loop body, while an
    assignment moves it for everything that follows, wherever it sits, because
    the block it runs in may have been entered. The declaration and the loop
    are therefore kept in their own groups, which is how the reader tells them
    from the assignment that ends its read. An unbound command has no name to
    move.

    A closure's own parameter is not read here: it shadows the name only
    inside the closure body, and :meth:`_StatementRead.feed` blanks that span
    before the statement is read, so the pattern never sees it and the name is
    not moved for everything after it.

    Returns
    -------
    re.Pattern[str] | None
        The declaration, loop or assignment pattern, or None when the command
        is not bound to a name.
    """
    if name is None:
        return None
    identifier = re.escape(name)
    # `ref` and `mut` may each be present before the name a pattern binds, and
    # neither changes which name is bound.
    binding = r"(?:(?:ref\s+)?mut\s+|ref\s+)?"
    return re.compile(
        rf"\blet\s+{binding}{identifier}\b"
        # A loop's own pattern binds the name only inside the loop body, so it
        # is grouped apart from the declarations that shadow their whole block.
        # The pattern may destructure the value without writing the plain form
        # (`for (mut command,) in [(other,)]`), and it runs to the `in`.
        rf"|\bfor\s+(?P<loop>{binding}{identifier}\b"
        rf"|[^;{{}}]*?\b{identifier}\b[^;{{}}]*?\bin\b)"
        # A destructuring pattern binds the name without writing `let name`.
        # The pattern runs to the `=`, so an initializer call on the name is
        # not read as a binding.
        rf"|\blet\b[^=;]*?\b{identifier}\b[^=;]*?="
        # The name must be whole, so `my_command = ..` and `holder.command =
        # ..` move their own value rather than the command's.
        rf"|(?<![\w.])(?P<assign>{identifier})\s*=(?!=)"
    )


def _moved(pattern: re.Pattern[str], masked_statement: str) -> re.Match[str] | None:
    """Return the first binding in the statement that moves the command's name.

    Rust allows whitespace around a field's dot, so `holder . command = ..`
    reaches the same field as `holder.command = ..`. An assignment reached
    through a separator moves the field, not the binding, so it is skipped.
    A declaration or a loop variable is never reached through a separator and
    is returned as it is.

    Returns
    -------
    re.Match[str] | None
        The binding that moves the name, or None when the statement moves
        nothing of the command's.
    """
    for found in pattern.finditer(masked_statement):
        assignment = found.group("assign") is not None
        if assignment and reaches_through(masked_statement, found.start()):
            continue
        return found
    return None


def _entry_depth(masked_statement: str, start_depth: int) -> int:
    """Return the block depth a statement reaches once its leading braces close.

    Statements are split at the previous `;`, so one can begin with the `}` that
    closes a block opened earlier (`} command.arg(..)`). The depth the statement
    is on is that of the text it starts with, not the depth before the brace: a
    shadow declared in the block has ended by the time the statement runs.

    Only braces before the statement's first other character count. A block the
    statement opens itself, and the `}` that closes it later in the statement,
    belong to the statement rather than before it.

    Returns
    -------
    int
        The depth after the leading closing braces.
    """
    depth = start_depth
    for char in masked_statement:
        if char.isspace():
            continue
        if char != "}":
            break
        depth -= 1
    return depth


def _end_shadows(shadows: list[int], masked_statement: str, start_depth: int) -> None:
    """Drop the shadows the statement's leading braces have closed.

    A shadow records that the command's name denotes another value inside a
    block. A statement that begins by closing that block is outside it, so the
    shadow ends before the statement is attributed and the command's name is
    read again.
    """
    entry = _entry_depth(masked_statement, start_depth)
    while shadows and entry < shadows[-1]:
        shadows.pop()


def _may_skip(masked: str, start: int, launch: int) -> bool:
    """Report whether a `&&` or `||` may skip the launch at *launch*.

    A short circuit skips its right operand, not everything after it on the
    statement. The operator's own expression ends at a comma written at the
    expression's level (`(first || second, command.arg(..).status())`: the
    comma separates the tuple's elements) or at a closer that ends an
    expression the operator sat inside (`(first || second) && launch`). Either
    means the launch is in another operand, which runs whether or not the
    operator short-circuits. The nearest operator before the launch is read
    first, and an operator whose expression has ended before the launch is
    passed over: an outer operator still encloses the launch
    (`a && (b || c, launch)` may skip it when `a` is false).

    Returns
    -------
    bool
        True when a preceding short circuit still has the launch in its right
        operand.
    """
    for governing in reversed(list(SHORT_CIRCUIT.finditer(masked, start, launch))):
        if _still_operand(masked, governing.end(), launch):
            return True
    return False


def _still_operand(masked: str, after: int, launch: int) -> bool:
    """Report whether a short circuit's operand still holds *launch*.

    The operand ends at a comma or closer at the operator's own level: a comma
    separates tuple elements, and a closer ends an expression the operator sat
    inside. It also ends when the balanced block of a control-flow condition
    closes before the launch (`if a && b {} cmd.arg(..)`): the `if` statement
    has ended, so the launch runs whether or not the operand was evaluated.

    Returns
    -------
    bool
        True when the launch is still within the operator's right operand.
    """
    depth = 0
    for index in range(after, launch):
        depth += _depth_change(masked[index])
        if _operand_stopped(masked, index, depth):
            return False
    return True


def _operand_stopped(masked: str, index: int, depth: int) -> bool:
    """Report whether an operand has ended at *index* at bracket *depth*.

    Returns
    -------
    bool
        True at an unmatched closer, a top-level comma, or a closed block that
        is not followed by something continuing the expression.
    """
    if depth < 0:
        return True
    char = masked[index]
    if char == "," and depth == 0:
        return True
    if char != "}" or depth != 0:
        return False
    following = _after_space(masked, index + 1)
    return following >= len(masked) or not _continues_expression(masked, following)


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


def _continues_expression(masked: str, index: int) -> bool:
    """Report whether the token at *index* continues an expression.

    A block may be followed by a postfix call or a binary operator, which keeps
    the operand going; a statement or an enclosing block after it ends the
    operand.

    Returns
    -------
    bool
        True when the token can continue the expression the block ended.
    """
    char = masked[index]
    if char in ".?[{&|+-*/%^<>=!":
        return True
    return re.match(r"(?:as|else)\b", masked[index:]) is not None


def _guards_the_call(masked: str, call: int) -> bool:
    """Report whether the call at *call* is a short-circuit operand.

    The scan walks back from the call's name at its own bracket depth and stops
    at any bracket or statement boundary, so a `&&` or `||` in an `if`/`while`
    header does not reach a call in the body (`if a && b { setup(..) }`), nor
    does one inside another call's argument or a tuple. A grouping parenthesis
    around the operand (`query && (target.arg(..))`) is transparent, while an
    earlier call's own argument list is skipped whole, so a later call on the
    same chain still finds the operator that encloses it
    (`ready && cmd.env(..).arg(..)`), while an operator inside an earlier
    argument does not leak out of that argument. A `;` inside the call's own
    argument list sits after the call's name and is never crossed, so
    `ready() && setup(&mut cmd, { let x = a; x })` still finds its operator.

    Returns
    -------
    bool
        True when a short circuit at the call's own depth precedes the call.
    """
    index = call - 1
    while index >= 0:
        if masked.startswith(("&&", "||"), index):
            return True
        index = _guard_skip(masked, index)
        if index is None:
            return False
    return False


def _guard_skip(masked: str, index: int) -> int | None:
    """Return the next offset backwards for the guard scan, or None to stop.

    A balanced earlier call argument or grouping parenthesis is skipped whole;
    a statement boundary or unmatched closer stops the scan.

    Returns
    -------
    int | None
        The next offset to inspect, or None when the scan must stop.
    """
    char = masked[index]
    if char in ")]":
        opener = _matching_opener(masked, index)
        return None if opener is None else opener - 1
    if char == "(" and _opens_a_group(masked, index):
        return index - 1
    if char in ";,{}()[]=":
        return None
    return index - 1
