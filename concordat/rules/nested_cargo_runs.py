"""Record where each run of the command begins, and what surrounds it.

:mod:`concordat.rules.nested_cargo_statements` decides whether a statement is
the command's at all. This module takes the statements that are and records
them: where the launch was reached, which blocks are open at the statement's
start and at that launch, and so which run the statement belongs to. A run
restarts the command's argument list, so the boundary between one run and the
next is what makes a word unconditional or conditional.

A block is identified by the offset of its opening brace rather than by its
depth, so two sibling blocks that both closed before the launch are told
apart. That identity also decides whether a closing brace reaches the launch's
branch or merely closes a nested block, so an `else` inside the launched block
is code after the run rather than another path. A statement that begins by
closing a block (`} command.arg("-v")`) is judged by the depth its first kept
character is reached at, so its argument is on every path that reaches it
rather than only inside the block it leaves.

A statement that opens the branch its launch runs in (`if cond {`, `} else {`)
is recorded as two: the text before the branch's brace, which runs on every
path that reaches the choice, and the arm itself. The condition's arguments are
then inherited by the run of every arm, as they are at run time, rather than
being attributed to whichever arm happened to be read first. The arm keeps the
blocks the launch was reached with, so a block the statement closed before the
branch (`} else {` closes the arm beside it) is not left open at the arm and
the branch's own brace is. When one arm of an `if`/`else` returns, the other
arm is the surviving path, and its statements join the run that launches.
"""

from __future__ import annotations

import typing as typ
from itertools import pairwise

from .rust_source import blank_comments, scan_balanced

if typ.TYPE_CHECKING:
    from .nested_cargo_window import Window

# Nested `if` expressions are bounded so a long chain declines instead of
# exhausting Python's recursion limit.
_MAX_IF_DEPTH: typ.Final = 64


def _depth_at(masked_statement: str, at: int, start_depth: int) -> int:
    """Return the block depth the text at *at* is reached at.

    The block it sits in may have been opened by the statement itself or by an
    earlier statement (`if metadata {`), so the depth the statement starts at
    is counted with the braces that precede *at*. A launch and a `return` are
    both judged by the depth they sit at rather than by the depth their
    statement starts or ends at.

    Returns
    -------
    int
        The number of blocks still open at *at*.
    """
    opened = start_depth + masked_statement.count("{", 0, at)
    return opened - masked_statement.count("}", 0, at)


class Statement(typ.NamedTuple):
    """One statement that adds to the command, and the blocks around it.

    *text* is the statement as written, so a flag inside a string stays
    readable, and *masked* is the same with comments and literal bodies
    blanked. *blocks* holds the opening braces still open where the statement
    begins, identified by their offset in the window rather than by depth so
    that sibling blocks are told apart; *launch_blocks* is the same at the
    statement's launch, or None when it does not launch. *start_depth* is the
    number of blocks open where the statement begins.
    """

    text: str
    masked: str
    start: int
    start_depth: int
    blocks: tuple[int, ...]
    launch_blocks: tuple[int, ...] | None


class ArmChoices(typ.NamedTuple):
    """The `else` arms the read saw, so a choice between paths can be walked.

    *next_arm* maps the offset of an arm's opening brace to the brace of the
    `else` arm beside it, and *exhaustive* holds the arms whose `else` carries
    no condition, which is what makes the chain cover both paths.
    """

    next_arm: dict[int, int]
    exhaustive: frozenset[int]


class Run(typ.NamedTuple):
    """One run of the command, and the arm whose return spares its path.

    *statements* are the statements that give the command its arguments before
    it launches. *survivor* is the brace of the arm every launching path
    entered because the arm beside it returned, or None when both arms can
    reach the launch; a word given inside that arm is then on every path, so
    its block is struck out before the words are read.
    """

    statements: list[Statement]
    survivor: int | None


class CommandRead(typ.NamedTuple):
    """The statements that add to one command, grouped by run.

    Attributes
    ----------
    statements:
        Each statement read for the command.
    starts:
        Where each run begins: the index in *statements* of its first statement
        of its own, the depth of the branch that run leaves, and the brace of
        the surviving arm when a return left only one arm reaching the launch.
        A command launched on more than one path is read once per path, and
        each run restarts the command's argument list.
    arms:
        The `else` arms the read saw, for deciding whether a choice covers
        every path.
    """

    statements: list[Statement]
    starts: list[tuple[int, int, int | None]]
    arms: ArmChoices

    @property
    def runs(self) -> list[Run]:
        """The statements grouped into the runs they describe.

        A run that leaves a branch (`else`) or a block that returned still
        inherits the arguments given before the branch, because they are on
        every path that reaches it. Those statements are the ones that begin
        and end above the branch's depth, so a conditional argument is not
        carried into a run it may not be part of. The arm whose return left
        the other arm as the only path to the launch is carried in whole: its
        statements are on every path that launches, so they join the run with
        their arm's brace named as the surviving one.
        """
        runs: list[Run] = []
        bounds = [*self.starts, (len(self.statements), 0, None)]
        for (first, depth, survivor), (last, _next, _) in pairwise(bounds):
            if first >= last:
                continue
            shared = [
                statement
                for statement in self.statements[:first]
                if _entirely_above(statement, depth)
                or (
                    survivor is not None
                    and (survivor in statement.blocks or _opens(statement, survivor))
                )
            ]
            runs.append(Run([*shared, *self.statements[first:last]], survivor))
        return runs


def _opens(statement: Statement, brace: int) -> bool:
    """Report whether the statement opens the block at *brace*.

    Returns
    -------
    bool
        True when the brace lies inside the statement and opens a block there.
    """
    index = brace - statement.start
    return 0 <= index < len(statement.masked) and statement.masked[index] == "{"


def _entry_depth(statement: Statement) -> int:
    """Return the depth the statement's first kept character sits at.

    A statement that begins by closing a block (`} command.arg("-v")`) starts
    at the depth inside that block but its text runs at the depth outside it.
    The leading braces are applied before anything is read, so the rest of the
    statement is judged by where it is reached rather than where its leading
    `}` was written.

    Returns
    -------
    int
        The number of blocks still open once the leading braces close.
    """
    leading = 0
    for char in statement.masked:
        if char.isspace():
            continue
        if char != "}":
            break
        leading += 1
    return max(statement.start_depth - leading, 0)


def _entirely_above(statement: Statement, depth: int) -> bool:
    """Report whether a statement begins and ends above *depth*.

    A statement that opens a block at *depth* belongs to a branch, so its
    arguments are not on every path through that branch and are not carried
    into the run that leaves it. The statement's entry depth is what tells the
    two apart: a statement that closes the branch's block begins inside it but
    is written outside, so its arguments are on every path that reaches it.

    Returns
    -------
    bool
        True when the statement is wholly above the branch.
    """
    end_depth = (
        statement.start_depth
        + statement.masked.count("{")
        - statement.masked.count("}")
    )
    return _entry_depth(statement) < depth and end_depth < depth


class _Launch(typ.NamedTuple):
    """Where a statement launches the command.

    *block* is the opening brace of the block the launch ran in, or None when
    no block was open, which ends the read: every later statement is a reuse
    and no path continues past it. *depth* is the number of blocks open at the
    launch.
    """

    block: int | None
    depth: int


class _Placement(typ.NamedTuple):
    """Where a statement sits in the window, and the blocks around it.

    Attributes
    ----------
    span:
        The statement's start and end offsets in the window.
    start_depth:
        The number of blocks open where the statement begins.
    blocks:
        The opening braces still open where the statement begins, identified
        by their offset in the window.
    """

    span: tuple[int, int]
    start_depth: int
    blocks: tuple[int, ...]


def _append_statement(
    statements: list[Statement],
    window: Window,
    placement: _Placement,
    launch_blocks: tuple[int, ...] | None,
) -> None:
    """Append one of the command's statements, with its blocks around it.

    The statement is kept as written, so a flag inside a string stays readable,
    and masked, so its braces and the calls on other receivers are read from
    the same offsets. *launch_blocks* is the blocks open at the statement's
    launch, or None when it does not launch.
    """
    start, stop = placement.span
    statements.append(
        Statement(
            blank_comments(window.text[start:stop]),
            window.masked[start:stop],
            start,
            placement.start_depth,
            placement.blocks,
            launch_blocks,
        )
    )


def _record_statement(
    statements: list[Statement],
    window: Window,
    placement: _Placement,
    launch: int | None,
) -> _Launch | None:
    """Append one of the command's statements, ending it at its launch.

    An argument after the launch in the same statement is added to a reused
    command, so only the text before it is kept as the run's argument. The
    statement also keeps the blocks open at its start and at its launch, so a
    flag is placed in the block that launches, not merely at its depth.

    A statement that opens the branch its launch runs in (`if cond {`, `} else
    {`) is recorded as two: the text before the branch's brace, which runs on
    every path that reaches the choice, and the arm itself. The condition's
    arguments are then inherited by the run of every arm, as they are at run
    time, rather than being attributed to whichever arm happened to be read
    first. The arm records the blocks open before its brace as its start depth,
    because its text begins at that brace: an arm nested inside another block
    is read one block down, not at the depth the statement began at, so a later
    run that leaves the block does not inherit the arm's launch.

    Returns
    -------
    _Launch | None
        None when the statement does not launch the command, otherwise where
        the launch was reached.
    """
    start, end = placement.span
    start_depth = placement.start_depth
    blocks = placement.blocks
    stop = end if launch is None else launch
    if launch is None:
        _append_statement(
            statements, window, placement._replace(span=(start, stop)), None
        )
        return None
    launch_blocks = list(blocks)
    _track(launch_blocks, window.masked[start:stop], start)
    branch = launch_blocks[-1] if launch_blocks else None
    depth = _depth_at(window.masked[start:end], launch - start, start_depth)
    if branch is None:
        _append_statement(
            statements, window, placement._replace(span=(start, stop)), ()
        )
        return _Launch(None, depth)
    if start <= branch < stop:
        # The statement opened the branch, so its condition is above the
        # branch and belongs to every run through it.
        _append_statement(
            statements, window, placement._replace(span=(start, branch)), None
        )
        # The arm's own blocks are the ones the launch was reached with: the
        # blocks open at the branch are those before the branch's brace, and
        # the launch sits inside the branch itself. Tracking the arm's text
        # again from the statement's start would lose the blocks the statement
        # closed or opened before the branch (`} else {` closes a block the
        # launch is not in). Its start depth is the number of those blocks,
        # because the arm's text begins at the branch's brace and the launch
        # inside it is that many blocks down whatever the original statement
        # started at; recording the original depth would place the arm's launch
        # at a depth no later run shares and let a run that leaves the branch
        # inherit it.
        arm_blocks = tuple(launch_blocks[:-1])
        _append_statement(
            statements,
            window,
            _Placement((branch, stop), len(arm_blocks), arm_blocks),
            tuple(launch_blocks),
        )
        return _Launch(branch, depth)
    _append_statement(
        statements,
        window,
        placement._replace(span=(start, stop)),
        tuple(launch_blocks),
    )
    return _Launch(branch, depth)


def _starts_a_run(
    masked_statement: str,
    blocks: tuple[int, ...],
    launch: int | None,
    boundary: tuple[int, int],
) -> bool:
    """Report whether a statement begins the next run of the command.

    A statement that reaches the top level again (`}` closing the block the
    launch sat in, or the `else` arm beside it) is on another path, so its
    arguments are a run of their own. A statement still inside the launched
    block is code that runs after the command has already run on that path,
    and an `else` arm nested inside the launched block is the same: it closes
    an inner `if` the run is not in, so only the boundary's identity decides,
    not the word `else`. The blocks are compared by the identity of their
    opening brace, so a sibling block that sits at the same depth as the
    launch's block is another path, while a nested block inside it is not.

    Returns
    -------
    bool
        True when the statement is reached without the boundary block open.
    """
    block, _depth = boundary
    if launch is None:
        return block not in _entry_blocks(blocks, masked_statement)
    return block not in _blocks_at(blocks, masked_statement, launch)


def _entry_blocks(blocks: tuple[int, ...], masked_statement: str) -> list[int]:
    """Return the blocks open once the statement's leading braces close."""
    open_blocks = list(blocks)
    for char in masked_statement:
        if char.isspace():
            continue
        if char != "}":
            break
        if open_blocks:
            open_blocks.pop()
    return open_blocks


def _blocks_at(blocks: tuple[int, ...], masked_statement: str, at: int) -> list[int]:
    """Return the blocks open where *at* sits in *masked_statement*.

    Only membership is asked of the result, so a brace the statement opens is
    pushed as a placeholder: it is never the boundary block, whose identity is
    an offset in the window.

    Returns
    -------
    list[int]
        The blocks open at *at*, the boundary included when it is still open.
    """
    open_blocks = list(blocks)
    for char in masked_statement[:at]:
        if char == "{":
            open_blocks.append(-1)
        elif char == "}" and open_blocks:
            open_blocks.pop()
    return open_blocks


def _track(blocks: list[int], text: str, base: int) -> None:
    """Apply the braces in *text* to *blocks*, in place.

    Each opening brace is identified by its offset in the window, not its
    depth, so sibling blocks are told apart. *base* is the offset of *text*.
    """
    for index, char in enumerate(text):
        if char == "{":
            blocks.append(base + index)
        elif char == "}" and blocks:
            blocks.pop()


def _block_at(
    masked_statement: str, at: int, blocks: tuple[int, ...], offset: int
) -> int | None:
    """Return the innermost block open at *at*, or None at the top level.

    A `return` names the block it sits in, so the arm it ends is known by the
    brace that opened it rather than by a depth two arms can share.

    Returns
    -------
    int | None
        The offset of the innermost open brace, or None when none is open.
    """
    open_blocks = list(blocks)
    _track(open_blocks, masked_statement[:at], offset)
    return open_blocks[-1] if open_blocks else None


def _else_body_brace(masked: str, after: int, *, is_if: bool) -> int:
    """Return the offset of the brace that opens an `else` arm's body.

    A plain `else` opens its body at the first brace after it. An `else if`
    writes a condition before the body; blocks inside the condition
    (`({ b })`, `{ b } && c`, a call's parentheses) are skipped until the body
    brace is reached.

    Returns
    -------
    int
        The body brace's offset, or -1 when none follows.
    """
    index = _after_space(masked, after)
    if not is_if:
        return masked.find("{", index)
    return _if_body_brace(masked, index + len("if"))


class _ConditionScan(typ.NamedTuple):
    """Where an `if` condition scan is and whether it expects an operand.

    Attributes
    ----------
    index:
        The next offset to read, or a negative offset when a group is
        unclosed.
    expects_operand:
        True when the next token starts an operand rather than ending one.
    """

    index: int
    expects_operand: bool


def _if_body_brace(masked: str, index: int, *, depth: int = 0) -> int:
    """Return the body brace of an `if` condition scanned from *index*.

    A nested `if` expression is read whole, including its `else` branches, so
    its braces and `else` are not mistaken for the enclosing arm's body. A
    block written where an operand is expected is a condition expression; once
    an operand is complete, the next brace opens the body.

    *depth* bounds nested `if` expressions; a nested one is scanned at the next
    depth and declined when the shared budget is exhausted.

    Returns
    -------
    int
        The body brace's offset, or -1 when none follows.
    """
    scan = _ConditionScan(index, expects_operand=True)
    while 0 <= scan.index < len(masked):
        scan, body = _condition_scan_step(masked, scan, depth=depth)
        if body >= 0:
            return body
    return -1


def _condition_scan_step(
    masked: str, scan: _ConditionScan, *, depth: int = 0
) -> tuple[_ConditionScan, int]:
    """Return the scan after one condition token and any body brace found.

    Returns
    -------
    tuple[_ConditionScan, int]
        The updated scan and the body brace's offset, or -1 while the
        condition continues.
    """
    index = scan.index
    char = masked[index]
    if char.isspace():
        return _ConditionScan(index + 1, expects_operand=scan.expects_operand), -1
    if char in "([":
        return _condition_group_end(masked, index), -1
    if char == "{":
        return _condition_brace_step(masked, index, scan)
    if _keyword_at(masked, index, "if"):
        return _nested_if_scan(masked, index, depth=depth + 1), -1
    if _is_word_char(char):
        return _ConditionScan(_identifier_end(masked, index), expects_operand=False), -1
    return _condition_symbol_step(masked, index, scan)


def _condition_brace_step(
    masked: str, index: int, scan: _ConditionScan
) -> tuple[_ConditionScan, int]:
    """Return the scan after a depth-zero brace in a condition.

    A brace in operand position opens a block expression; a brace after a
    completed operand opens the condition's own body.

    Returns
    -------
    tuple[_ConditionScan, int]
        The updated scan and the body brace's offset, or -1 while the
        condition continues.
    """
    if scan.expects_operand:
        return _condition_group_end(masked, index), -1
    return scan, index


def _nested_if_scan(masked: str, index: int, *, depth: int = 0) -> _ConditionScan:
    """Return a completed-operand scan after the nested `if` at *index*.

    Returns
    -------
    _ConditionScan
        The scan past the whole `if` expression, or an unclosed marker when a
        branch cannot be read.
    """
    end = _nested_if_end(masked, index, depth=depth)
    return _ConditionScan(-1 if end is None else end, expects_operand=False)


def _condition_symbol_step(
    masked: str, index: int, scan: _ConditionScan
) -> tuple[_ConditionScan, int]:
    """Return the scan after an operator or other single character.

    Returns
    -------
    tuple[_ConditionScan, int]
        The updated scan and -1, since a symbol never opens the body directly.
    """
    operator = _condition_operator(masked, index)
    if operator:
        return _ConditionScan(index + len(operator), expects_operand=True), -1
    return _ConditionScan(index + 1, expects_operand=scan.expects_operand), -1


def _condition_group_end(masked: str, index: int) -> _ConditionScan:
    """Return a completed operand scan after the bracket group at *index*.

    A brace group is only read here when it is a block operand; a completed
    operand sets the scan to expect an operator or the body brace.

    Returns
    -------
    _ConditionScan
        The scan after the group, or an unclosed marker when it never closes.
    """
    close = scan_balanced(masked, index)
    return _ConditionScan(-1 if close is None else close, expects_operand=False)


def _is_word_char(char: str) -> bool:
    """Report whether *char* continues an identifier or number.

    Returns
    -------
    bool
        True for letters, digits and the underscore.
    """
    return char.isalnum() or char == "_"


def _identifier_end(masked: str, index: int) -> int:
    """Return the offset just past the word or number at *index*.

    Returns
    -------
    int
        The first offset that is no longer an identifier or number character.
    """
    end = index + 1
    while end < len(masked) and _is_word_char(masked[end]):
        end += 1
    return end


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
    return not (_is_word_char(before) or _is_word_char(following))


def _condition_operator(masked: str, index: int) -> str:
    """Return the condition operator at *index*, if one starts there.

    Returns
    -------
    str
        The operator text, or an empty string when none starts at *index*.
    """
    for operator in ("&&", "||", "==", "!=", "<=", ">=", "<<", ">>"):
        if masked.startswith(operator, index):
            return operator
    char = masked[index]
    return char if char in "<>+-*/%^&|=!" else ""


def _nested_if_end(masked: str, index: int, *, depth: int = 0) -> int | None:
    """Return the offset just past the `if` expression ending at *index*.

    Nested condition `if`s and `else if` tails share *depth*; past the budget
    this declines so a long chain cannot exhaust Python's recursion limit.

    Returns
    -------
    int | None
        The offset after the whole `if` expression and its `else` tail, or
        None when a branch cannot be read.
    """
    if depth > _MAX_IF_DEPTH:
        return None
    body = _if_body_brace(masked, index + len("if"), depth=depth)
    if body < 0:
        return None
    close = scan_balanced(masked, body)
    if close is None:
        return None
    return _else_tail_end(masked, close, depth=depth)


def _else_tail_end(masked: str, after: int, *, depth: int = 0) -> int | None:
    """Return the offset after an `if` expression's optional `else` tail.

    Returns
    -------
    int | None
        The offset after the tail, or None when an `else` branch cannot be
        read.
    """
    following = _after_space(masked, after)
    if not _keyword_at(masked, following, "else"):
        return after
    start = _after_space(masked, following + len("else"))
    if _keyword_at(masked, start, "if"):
        return _nested_if_end(masked, start, depth=depth + 1)
    if start >= len(masked) or masked[start] != "{":
        return None
    return scan_balanced(masked, start)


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
