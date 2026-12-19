"""Read the statements that add to one command.

The nested-cargo scan finds a spawn, then asks what the statements around it
add to that command. This module decides which statements are the command's,
and how a path through a choice is followed; where each run begins and which
blocks surround each word is recorded in
:mod:`concordat.rules.nested_cargo_runs`, and what the words mean is decided in
:mod:`concordat.rules.nested_cargo_arguments`.

A launch reached at the top level ends the read, so an argument added to a
reused command does not count as the first run's work, unless a `&&` or `||`
before it may skip it: the path that skips the launch continues, and the next
statement begins a run of its own. The operator skips only its right operand,
so a comma at the operator's own level
(`(first || second, command.arg(..).status())`) puts the launch in another
operand, which runs either way, and the read ends there. An operator whose
expression has already ended before the launch is passed over rather than
ending the question, because an outer one still governs it
(`a && (b || c, command.arg(..).status())`). A launch inside a
block ends only that branch, and a `return` inside a block ends its path, so
the command is read once for each path it runs on.

A statement that moves the command's name to another value is not the
command's, and neither is anything after it on that path: a declaration
shadows the name inside its block, whether it writes the name after `let` or
binds it in a destructuring pattern (`let (mut command,) = (other,)`), and
attribution resumes once that block closes, while an assignment ends the read
because the block that ran it may have been entered. The declaration's own
initializer runs before the new value is bound, so a call written there is
still the caller's command's and is read before the name moves
(`let command = command.arg("build").status().unwrap();`). A field assignment
(`holder . command = ..`) moves the field rather than the binding, so it does
not end the read. A closure is
deferred work: its body runs only when the closure is called, so the closure's
whole span is blanked before the statement is read, whether the body calls a
parameter of the command's name or captures the command
(`let deferred = || command.arg("build").status();`). The rest of the statement
is still the command's, wherever in the `|..|` list a parameter sits. A launch
beside the closure is therefore read
(`(|command: &mut Command| {}, command.arg("build").status())`), while a launch
inside the body is not. The body outlives a `;` written inside it, and the
statement reader splits there, so the span may begin before the statement; the
statements after the body closes are the command's again. The body's braces
are deferred work as well, so a blanked brace neither opens nor closes a block
around the statements that follow: a launch beside the closure's remainder in a
later statement is at the caller's own depth and ends the read
(`let _ = (|| { noop(); }, command.arg(..).status());`). The window's closures
are located and blanked once, so reading a statement does not rescan the text
before it.

The identity of the open braces pairs an `else` arm with the `if` arm beside
it -- inline (`let _ = if c { .. } else { .. };`) as well as across statements
-- which is what lets a probe given in every arm cover both paths. When a
`return` ends one arm of an `if`/`else`, the other arm is the only path that
reaches the launch, so that arm's statements are read as given on every path.
An `else if` is an arm of its own rather than the pair's second arm, so the arm
beside it is not the only path; the chain is read whole, though, so when every
other arm returns, the one arm that does not is the only path and its words
are read as given, while two arms that reach the launch promote neither.
A `;` inside a block argument of the command's own call does not end the
statement, so the chain's launch is still read
(`command.arg({ let flag = "--quiet"; flag }).status()`).

:mod:`concordat.rules.nested_cargo_handoffs` finds the window and splices in a
helper's body; this module reads the statements that window holds.
"""

from __future__ import annotations

import re
import typing as typ

from .nested_cargo_closures import closure_spans
from .nested_cargo_constructions import _constructor_chain, spans_outside
from .nested_cargo_handoffs import _bound_name
from .nested_cargo_receivers import CommandTarget, launch_at
from .nested_cargo_runs import (
    ArmChoices,
    CommandRead,
    Statement,
    _block_at,
    _depth_at,
    _else_body_brace,
    _Placement,
    _record_statement,
    _starts_a_run,
    _track,
)
from .nested_cargo_shadows import _loop_body_open
from .nested_cargo_statement_ends import _statement_ends
from .nested_cargo_statement_scope import (
    _end_shadows,
    _may_skip,
    _moved,
    _owns_statement,
    _rebinding,
)
from .nested_cargo_window import Window

# An `else` arm is the other path through the `if` beside it. It may open the
# statement (`} else {`) or sit inside one (`let _ = if c { .. } else { .. };`),
# so the `}` that closes the arm is what identifies it, not the statement start.
_ELSE: typ.Final = re.compile(r"\}\s*else\b")
# A `return` ends the path it sits on, so what follows a returning block runs
# only when the return was skipped.
_RETURN: typ.Final = re.compile(r"\breturn\b")
# The `in` that ends a loop's pattern, so the body's brace can be found after
# it: the brace is where the pattern's binding begins.
_FOR_IN: typ.Final = re.compile(r"\bin\b")


def _blank_spans(masked: str, spans: list[tuple[int, int]]) -> str:
    """Return *masked* with every span in *spans* replaced by spaces.

    The text keeps its length, so an offset taken from it still names the same
    character in the window.

    Returns
    -------
    str
        The masked statement with the spans blanked.
    """
    if not spans:
        return masked
    blanked = list(masked)
    for start, stop in spans:
        blanked[start:stop] = " " * (stop - start)
    return "".join(blanked)


class _StatementAt(typ.NamedTuple):
    """One statement and the context it is read in.

    Attributes
    ----------
    masked:
        The statement's masked text.
    start_depth:
        The number of blocks open where the statement begins.
    blocks:
        The opening braces open where the statement begins.
    window:
        The window as the statement should be read.
    length:
        How many characters of the statement the command can read, or None for
        all of it.
    """

    masked: str
    start_depth: int
    blocks: tuple[int, ...]
    window: Window
    length: int | None = None


class _StatementRead:
    """Accumulate a command's statements, its runs and the shadows over it.

    The read keeps five facts that only make sense together: the statements
    kept, where the runs begin, the blocks that shadow the command's name, the
    block depth and the launch boundary. They live in one object so each step
    of the read can be a small, named method rather than one long loop.

    A statement that moves the command's name to another value is not the
    command's, and neither is anything after it on that path: a declaration
    shadows the name inside its block, and attribution resumes once that block
    closes, while an assignment ends the read because the block it ran in may
    have been entered.

    Attributes
    ----------
    stopped:
        True once the read has reached a launch at the top level, or a binding
        that moves the name for good.
    """

    def __init__(
        self, window: Window, name: str | None, constructor: int | None
    ) -> None:
        """Start reading *window* for the command bound to *name*."""
        self._window = window
        self._name = name
        self._constructor = constructor
        self._rebinding = _rebinding(name)
        # Every closure in the window, blanked once: each statement then reads
        # its own slice of the blanked text, so reading a statement does not
        # rescan the text before it. No span is computed when no name is bound,
        # because no statement is then read for ownership.
        spans = closure_spans(window.masked) if name is not None else []
        self._masked = _blank_spans(window.masked, spans)
        self._read_window = Window(window.text, self._masked)
        self._statements: list[Statement] = []
        self._starts: list[tuple[int, int, int | None]] = [(0, 0, None)]
        self._shadows: list[int] = []
        self._offset = 0
        self._depth = 0
        # The offsets of the opening braces still open, so a word can be
        # placed in the same block the launch is, not merely at its depth.
        self._blocks: list[int] = []
        # The block the last conditional launch ran in and the depth it sat
        # at, while the statements that follow it on that path are read.
        self._boundary: tuple[int, int] | None = None
        # The depth and block a `return` was met at, until a statement is
        # recorded after it: what follows is the first of the path that
        # skipped the return.
        self._pending: tuple[int, int | None] | None = None
        # The blocks a `return` was met in, so an arm that returns is not read
        # as an arm that reaches the launch.
        self._returns: set[int] = set()
        # The `else` arms seen, keyed by the brace that opens each arm.
        self._arms: dict[int, int] = {}
        self._exhaustive: set[int] = set()
        self.stopped = False

    def feed(self, at: int) -> bool:
        """Read the statement ending at *at*, returning whether the read goes on.

        Returns
        -------
        bool
            False once the read has stopped, so the caller can leave the loop.
        """
        read_masked, read_window = self._statement_text(at)
        # The blanked text is what the statement's braces mean: a closure's
        # body is deferred work, so its braces neither open nor close a block
        # the launch can run in. Counting them would leave the block open for
        # the statements after the body and make a later top-level launch look
        # conditional.
        start_depth = self._depth
        self._depth += read_masked.count("{") - read_masked.count("}")
        blocks = tuple(self._blocks)
        self._note_else(read_masked, blocks)
        _track(self._blocks, read_masked, self._offset)
        moved = self._rebinding_in(read_masked)
        loop_at = self._loop_body_at(moved, read_masked)
        returned = _RETURN.search(read_masked)
        # A declaration's initializer runs before the new binding exists, so a
        # call written there is still the caller's command's and is read before
        # the name is shadowed. A loop's pattern binds the name only inside the
        # body, so only the iterator expression before the body's brace is
        # read.
        self._attribute(
            _StatementAt(read_masked, start_depth, blocks, read_window, loop_at)
        )
        self._apply_moved(moved, read_masked, loop_at, start_depth)
        self._note_return(returned, read_masked, start_depth, blocks)
        self._drop_ended_shadows()
        self._offset = at + 1
        return not self.stopped

    def _statement_text(self, at: int) -> tuple[str, Window]:
        """Return the statement's masked text and the window to read it from.

        A closure's body runs only when the closure is called, and its own
        parameter names its value rather than the caller's command. A call
        beside the closure in the same statement is still the caller's, so the
        closure's header and body are blanked rather than the whole statement
        being declined. The blanking is taken from the whole window, since a
        `;` inside the body ends the statement and leaves the rest of the body
        in a later one; a span that crosses the statement's start hides the
        text it covers here.

        A command built after the binding statement is another command's
        (`command.arg(Command::new("git").status())`). Its chain is blanked in
        both the statement and the window it is read from, so its calls and
        launches are not taken for the command's while the statement's other
        operands keep their place. The binding statement's own constructor
        stays readable. The call on the tracked command inside the other chain
        still runs first (`Command::new(cmd.arg("build").get_program())`), so
        only the spans between its calls are blanked.

        Returns
        -------
        tuple[str, Window]
            The statement's masked text and the window it is read from.
        """
        read_masked = self._masked[self._offset : at]
        read_window = self._read_window
        if self._offset == 0:
            return read_masked, read_window
        chain = _constructor_chain(read_masked)
        if chain is None:
            return read_masked, read_window
        blanks = spans_outside(read_masked, chain, self._name)
        read_masked = _blank_spans(read_masked, blanks)
        offset = self._offset
        window_masked = _blank_spans(
            self._masked,
            [(offset + begin, offset + stop) for begin, stop in blanks],
        )
        return read_masked, Window(self._read_window.text, window_masked)

    def _rebinding_in(self, masked_statement: str) -> re.Match[str] | None:
        """Return the statement's rebinding, or None when it cannot move the name.

        Returns
        -------
        re.Match[str] | None
            The binding that moves the command's name in this statement.
        """
        if self._offset == 0 or self._rebinding is None:
            return None
        return _moved(self._rebinding, masked_statement)

    def _apply_moved(
        self,
        moved: re.Match[str] | None,
        masked_statement: str,
        loop_at: int | None,
        start_depth: int,
    ) -> None:
        """Record the shadow a rebinding opens, or stop the read.

        A loop's binding ends with its body, so the shadow is recorded at the
        depth inside the body and dropped when the body's brace closes. A body
        whose brace is not in the statement cannot be placed, so the rest of
        the read is declined rather than guessed.
        """
        if moved is None:
            return
        if moved.group("loop") is not None:
            if loop_at is None:
                self.stopped = True
                return
            self._shadows.append(_depth_at(masked_statement, loop_at, start_depth) + 1)
            return
        if self._depth == 0 or moved.group("assign") is not None:
            self.stopped = True
            return
        self._shadows.append(self._depth)

    def _note_return(
        self,
        returned: re.Match[str] | None,
        masked_statement: str,
        start_depth: int,
        blocks: tuple[int, ...],
    ) -> None:
        """Record a `return` that ends a path inside a block.

        A `return` at the top level of a helper hands control back to the
        caller, whose statements continue the same run.
        """
        if returned is None:
            return
        depth = _depth_at(masked_statement, returned.start(), start_depth)
        if depth <= 0:
            return
        brace = _block_at(masked_statement, returned.start(), blocks, self._offset)
        self._pending = (depth, brace)
        if brace is not None:
            self._returns.add(brace)

    def _drop_ended_shadows(self) -> None:
        """Drop the shadows whose block has closed before the next statement."""
        while self._shadows and self._depth < self._shadows[-1]:
            self._shadows.pop()

    def _loop_body_at(
        self, moved: re.Match[str] | None, masked_statement: str
    ) -> int | None:
        """Return the offset in the statement of a loop body's opening brace.

        *moved* is the statement's rebinding; only a loop's rebinding is scoped
        to a body. The body is found in the window rather than the statement
        because the statement usually ends at a `;` inside the body, and the
        brace that begins it is what places the binding. A body whose brace
        lies beyond the statement is reported as None, because its depth cannot
        be placed from the statement alone.

        Returns
        -------
        int | None
            The brace's offset within the statement, or None when the statement
            holds no loop body.
        """
        if moved is None or moved.group("loop") is None:
            return None
        inside = _FOR_IN.search(masked_statement, moved.start())
        if inside is None:
            return None
        brace = _loop_body_open(self._masked, self._offset + inside.end())
        if brace is None or brace >= self._offset + len(masked_statement):
            return None
        return brace - self._offset

    def _note_else(self, masked_statement: str, blocks: tuple[int, ...]) -> None:
        """Record the `else` arms a statement holds, wherever they are written.

        An arm is identified by the brace that opens it, so a chain of `else
        if` arms can be walked from the first `if` to an unconditional `else`.
        The arm that closed is found by applying the statement's braces to the
        blocks already open, which pairs an arm opened by an earlier statement
        (`} else {`) and one opened in this statement (an inline `if`/`else`
        expression) alike. Only a pair whose `else` has no condition covers
        both paths.
        """
        open_blocks = list(blocks)
        seen = 0
        for found in _ELSE.finditer(masked_statement):
            # The braces before the arm's closer are walked once for the whole
            # statement rather than once per `else`, so a statement that holds
            # many short `if`/`else` expressions is still read in one pass.
            self._walk_arm_braces(masked_statement, seen, found.start(), open_blocks)
            seen = found.start() + 1
            self._pair_else(masked_statement, found, open_blocks)

    def _walk_arm_braces(
        self,
        masked_statement: str,
        seen: int,
        stop: int,
        open_blocks: list[int],
    ) -> None:
        """Apply the statement's braces from *seen* to *stop*, in place."""
        for index in range(seen, stop):
            char = masked_statement[index]
            if char == "{":
                open_blocks.append(self._offset + index)
            elif char == "}" and open_blocks:
                open_blocks.pop()

    def _pair_else(
        self,
        masked_statement: str,
        found: re.Match[str],
        open_blocks: list[int],
    ) -> None:
        """Record the arm opened by the `else` at *found*, in place.

        A plain `else` opens its body at the next brace, while an `else if`
        writes a condition before its body. The condition may itself hold a
        block, such as `else if ({ b }) { .. }` or `else if { b } { .. }`, so
        the body brace is found after the condition rather than being the
        first brace written. The arm IDs must match the body braces the
        argument reader sees, or an all-probe choice is not recognized.
        """
        if not open_blocks:
            return
        closed = open_blocks.pop()
        rest = masked_statement[found.end() :]
        is_if = re.match(r"\s*if\b", rest) is not None
        brace = _else_body_brace(masked_statement, found.end(), is_if=is_if)
        if brace < 0:
            return
        self._arms[closed] = self._offset + brace
        if not is_if:
            self._exhaustive.add(closed)

    def _attribute(self, statement: _StatementAt) -> None:
        """Keep the statement if it is the command's, and begin its run.

        *statement* is the statement with the window as it should be read, with
        any closure that binds the command's name blanked out of it; its
        *length* bounds the text the command can be read from, for a loop
        statement whose body belongs to the loop's own binding rather than the
        caller's.
        """
        # A statement that begins by closing a block is no longer inside the
        # shadow that block declared, so the shadow ends before the statement
        # is attributed. A trailing `}` still belongs to the shadowed block, so
        # the depth the statement ends at is not used.
        _end_shadows(self._shadows, statement.masked, statement.start_depth)
        offset = self._offset
        end = offset + (
            len(statement.masked) if statement.length is None else statement.length
        )
        owned = self._owns(statement, end)
        launch = (
            launch_at(
                statement.window.masked,
                offset,
                end,
                CommandTarget(self._name, self._constructor),
            )
            if owned
            else None
        )
        if not self._continues_run(statement, launch):
            # The statement is still inside the block the command ran in, so
            # it is that path's code after the run rather than another run.
            return
        if self._boundary is not None:
            self._start(self._boundary[1])
            self._boundary = None
        if not owned:
            return
        self._begin_pending()
        launched = _record_statement(
            self._statements,
            statement.window,
            _Placement((offset, end), statement.start_depth, statement.blocks),
            launch,
        )
        if launched is None:
            return
        if launched.block is None:
            self._end_top_launch(
                launch, launched.depth, statement.window.masked, offset
            )
            return
        self._boundary = (launched.block, launched.depth)

    def _owns(self, statement: _StatementAt, end: int) -> bool:
        """Report whether the statement belongs to the command under study.

        Returns
        -------
        bool
            True when no shadow hides the command and the statement calls it.
        """
        if self._shadows:
            return False
        if self._offset == 0:
            return True
        return _owns_statement(statement.window.masked, self._offset, end, self._name)

    def _continues_run(self, statement: _StatementAt, launch: int | None) -> bool:
        """Report whether the statement is in the run the boundary allows.

        Returns
        -------
        bool
            True when no boundary holds the statement, or it begins a new run.
        """
        if self._boundary is None:
            return True
        return _starts_a_run(
            statement.masked,
            statement.blocks,
            None if launch is None else launch - self._offset,
            self._boundary,
        )

    def _begin_pending(self) -> None:
        """Begin the run after a return that left one arm reaching the launch."""
        if self._pending is None:
            return
        depth, brace = self._pending
        self._start(depth, self._survivor(brace))
        self._pending = None

    def _end_top_launch(
        self, launch: int | None, depth: int, masked: str, offset: int
    ) -> None:
        """End or restart the read after a launch outside every block.

        A `&&` or `||` before the launch may skip it, so the path that skips it
        continues to the next statement. That statement gives the command its
        next run's arguments rather than extending this run's. Otherwise no
        block was open at the launch, so the command is a reuse for everything
        after it and the read ends here.
        """
        if launch is not None and _may_skip(masked, offset, launch):
            self._start(depth)
            return
        self.stopped = True

    def _survivor(self, brace: int | None) -> int | None:
        """Return the arm that is the only path to the launch, or None.

        A `return` inside one arm of an `if`/`else` chain leaves the other arms
        as the paths reaching the launch, so the words given there are given on
        every path that runs the command -- but only when one arm remains. The
        chain is read whole, from its first arm to its last, rather than pair
        by pair: `if a { .. } else if b { return; } else { return; }` leaves
        the first arm as the only path, even though the pair beside the first
        `return` holds two arms. The chain must also cover every path: an
        `else if` with no final `else` leaves a path that enters none of the
        arms, and that path reaches the launch with none of their words.

        Returns
        -------
        int | None
            The brace of the only arm that reaches the launch, or None when
            the chain covers another path or more than one arm survives.
        """
        if brace is None:
            return None
        chain = self._chain(brace)
        if len(chain) < 2 or chain[-2] not in self._exhaustive:
            return None
        survivors = [arm for arm in chain if arm not in self._returns]
        return survivors[0] if len(survivors) == 1 else None

    def _chain(self, brace: int) -> list[int]:
        """Return the `if`/`else` chain that holds *brace*, first arm first.

        An `else if` is an arm of its own, so the chain runs from the first
        `if` through every `else` to the last arm. The arm a `return` sits in
        is anywhere in the chain, so the chain is found by walking back
        through the pairs to the first arm and then forward again.

        Returns
        -------
        list[int]
            The braces of the chain's arms, in source order; one entry when
            *brace* is not part of any `else` pair.
        """
        root = self._first_arm(brace)
        return self._forward_chain(root)

    def _first_arm(self, brace: int) -> int:
        """Return the first arm of the chain that holds *brace*.

        Returns
        -------
        int
            The first arm's brace.
        """
        root = brace
        seen = {root}
        while True:
            previous = next(
                (key for key, arm in self._arms.items() if arm == root), None
            )
            if previous is None or previous in seen:
                return root
            seen.add(previous)
            root = previous

    def _forward_chain(self, root: int) -> list[int]:
        """Return the chain's arms from *root* forward, in source order.

        Returns
        -------
        list[int]
            The braces of the chain's arms.
        """
        chain = [root]
        visited = {root}
        while chain[-1] in self._arms:
            following = self._arms[chain[-1]]
            if following in visited:
                break
            visited.add(following)
            chain.append(following)
        return chain

    def _start(self, depth: int, survivor: int | None = None) -> None:
        """Begin a run at the next statement recorded, leaving branch *depth*.

        *survivor* names the arm every launching path entered, when a return
        closed the arm beside it.
        """
        if self._starts[-1][0] != len(self._statements):
            self._starts.append((len(self._statements), depth, survivor))

    def result(self) -> CommandRead:
        """Return the statements kept and where their runs begin."""
        return CommandRead(
            self._statements,
            self._starts,
            ArmChoices(dict(self._arms), frozenset(self._exhaustive)),
        )


def own_statements(masked: str, start: int, window: Window) -> CommandRead:
    """Return the statements that can add arguments to the command being built.

    A command built in one chain owns only that chain. A command bound to a name
    owns the statements that call it (`command.arg(..)`), plus the binding
    itself, up to its first launch (`.status()`, `.output()`, `.spawn()`); a
    statement that calls another command, or an argument added when the command
    is reused after a launch, is not its argument. A statement is read only as
    far as its own launch, so an argument added after the run is not the run's.

    A launch inside a block does not end the read, because the command runs
    again on the path that skips the block: the statements after the block are
    that run's first arguments, and so are those of an `else` arm. A launch
    reached with no block open ends the read, because everything after it is a
    reuse of the command rather than another run -- unless a `&&` or `||`
    before it may skip it, in which case the skipping path runs the next
    statement and that statement begins a new run. The statements after a
    conditional launch but still inside its block are that path's code after
    the run, so they are not read; a launch in a sibling block that has
    already closed is another path and begins a run of its own. A `return`
    inside a block ends its path in the same way, wherever the `return` was
    written, so a helper that returns early does not hide the caller's later
    run.

    A later declaration of the command's name shadows it inside that block, so
    a statement inside the block is not the command's, and attribution resumes
    after it; a declaration at the command's own level ends the read. An
    assignment to the name ends the read wherever it sits, because the block
    that ran it may have been entered; an assignment to a field of the same
    name moves the field instead.

    Statement boundaries and block depth come from the masked window, so a
    brace in a string literal does not make a later flag look conditional,
    while each statement is also returned with its comments blanked and its
    literals as written, so a flag in a string can still be read. The binding
    is found in *masked* for the same reason: a comment between the `=` and
    the constructor is whitespace to Rust. A `;` inside a block argument of one
    of the command's calls does not end the statement, so the chain's launch is
    still read; any other `;` ends it. The depth a statement starts at is
    counted from its whole text, so a block that closes within it does not lift
    the statements after it.

    Returns
    -------
    CommandRead
        The statements, grouped by the run they belong to.
    """
    # The constructor's offset within the window's own text names the command
    # under review: a nested `Command::new` in its argument starts elsewhere
    # and is another command's chain.
    read = _StatementRead(window, _bound_name(masked, start), start - window.base)
    for at in [*_statement_ends(window.masked), len(window.masked)]:
        if not read.feed(at):
            break
    return read.result()
