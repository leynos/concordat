"""Read a helper function's body for statements that use the command parameter.

A command bound to a name and handed to a helper is read against that helper's
body. The helper's receiving parameter is rewritten to the caller's binding, its
statements are split at their own depth, and a statement that binds the name
again ends the attribution. A call inside a closure body or a match arm that
binds the parameter is declined, because it runs on the closure's or arm's
value rather than the caller's command. Tail handling after a `return` comes
from :mod:`concordat.rules.nested_cargo_returns`.
"""

from __future__ import annotations

import re
import typing as typ

from .nested_cargo_closures import closure_pairs, inside_closure
from .nested_cargo_constructions import _constructor_chain, spans_outside
from .nested_cargo_match import match_arm_binds
from .nested_cargo_receivers import reaches_through
from .nested_cargo_returns import _returning_tail
from .nested_cargo_statement_scope import _guards_the_call
from .nested_cargo_syntax import _RETURN, initializer_equals
from .nested_cargo_window import RustFile, Window

_BRACES_AND_ARMS: typ.Final = re.compile(r"\belse\s+if\b|\belse\b|\breturn\b|[{}]")
# A shadowing initializer keeps the branch structure around it, while calls
# after the new binding are not the caller's and are dropped.
_SHADOW_MARKERS: typ.Final = re.compile(r"\belse\s+if\b|\belse\b|[{}]")


_BRACKET_DELTAS: typ.Final = {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}


class _Helper(typ.NamedTuple):
    """The helper's receiving parameter and the pattern that finds its calls.

    Attributes
    ----------
    parameter:
        The parameter's name in the helper's body.
    receiver:
        The caller's binding the parameter is rewritten to.
    own:
        The pattern that matches a call on the parameter's name.
    """

    parameter: str
    receiver: str
    own: re.Pattern[str]


def _helper(parameter: str, receiver: str) -> _Helper:
    """Return the helper facts for *parameter* rewritten to *receiver*.

    Returns
    -------
    _Helper
        The helper's parameter, the caller's binding and the call pattern.
    """
    name = _identifier(re.escape(parameter))
    return _Helper(parameter, receiver, re.compile(rf"{name}\s*\."))


class _Statement(typ.NamedTuple):
    """One masked statement of a helper's body and where it sits.

    Attributes
    ----------
    text:
        The statement's masked text.
    offset:
        The offset in the helper's body where the statement begins.
    """

    text: str
    offset: int


def _identifier(pattern: str) -> str:
    """Return *pattern* anchored so it cannot begin inside a longer word."""
    return rf"(?<![\w]){pattern}"


def _closure_shadows(statement: str, name: str, own: re.Pattern[str]) -> bool:
    """Report whether a closure header before the call binds *name*.

    A closure may name the command parameter in any position
    (`|_: (), target: &mut Command| target.arg(..)`), not only first, so the
    whole header is read. The closure's own arguments are not the caller's
    command, so a later call inside it must not be spliced into the caller's
    window.

    Returns
    -------
    bool
        True when a `|..|` header before the call names the parameter.
    """
    found = own.search(statement)
    limit = len(statement) if found is None else found.start()
    return any(
        re.search(rf"\b{re.escape(name)}\b", header.params) is not None
        for header in closure_pairs(statement[:limit])
    )


def _hidden_use(masked: str, start: int, piece: _Statement, helper: _Helper) -> bool:
    """Report whether a use of the parameter cannot be attributed to the call.

    A call written inside a closure body runs only when the closure is called,
    even when the header names no parameter (`|| { target.arg("build") }`), and
    a call inside a match arm whose pattern binds the parameter's name reaches
    the arm's value rather than the caller's command. Neither is the caller's
    work, so the statement that holds such a use ends the read.

    Returns
    -------
    bool
        True when a use of the parameter is neither the caller's nor on a path
        the caller reaches.
    """
    return any(
        inside_closure(masked, start, piece.offset + use.start())
        or match_arm_binds(masked, helper.parameter, start, piece.offset + use.start())
        for use in helper.own.finditer(piece.text)
    )


def _statements(masked: str, start: int, end: int) -> typ.Iterator[tuple[int, str]]:
    """Yield the statements between *start* and *end* with their offsets.

    A statement ends at a `;` at the helper body's own depth. A `;` inside
    brackets belongs to the expression that holds it, and a method chain may
    pass a block argument that holds statements of its own
    (`target.arg("build").arg({ let flag = "--quiet"; flag }).status()`), so
    splitting at every `;` would cut the chain and lose the call on the
    command.

    Yields
    ------
    tuple[int, str]
        The statement's offset in *masked* and its text.
    """
    depth = 0
    opening = start
    for index in range(start, end):
        char = masked[index]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(depth - 1, 0)
        elif char == ";" and depth == 0:
            yield opening, masked[opening:index]
            opening = index + 1
    if masked[opening:end].strip():
        yield opening, masked[opening:end]


def _rebinds_the_parameter(
    statement: str, shadow: re.Pattern[str], helper: _Helper
) -> bool:
    """Report whether *statement* stops the parameter denoting the command.

    A declaration of the name or a closure header that binds it gives the name
    a new meaning, and an assignment moves the value. Only an assignment to the
    parameter itself moves it; one reached through a separator
    (`holder.target = ..`) moves that field instead, so it ends nothing.

    Returns
    -------
    bool
        True when the statements after *statement* are not the command's.
    """
    if shadow.search(statement):
        return True
    if _closure_shadows(statement, helper.parameter, helper.own):
        return True
    moved = re.search(
        rf"{_identifier(re.escape(helper.parameter))}\s*=(?![=>])", statement
    )
    return moved is not None and not reaches_through(statement, moved.start())


def _rebinding_pattern(parameter: str) -> re.Pattern[str]:
    """Return the pattern matching a declaration or closure binding *parameter*.

    Returns
    -------
    re.Pattern[str]
        The pattern for a `for` pattern, a `let` declaration or a closure
        header that binds the parameter's name.
    """
    name = re.escape(parameter)
    return re.compile(
        rf"\bfor\b[^;]*?\b{name}\b[^;]*?\bin\b"
        rf"|\blet\b[^=;]*\b{name}\b"
        rf"|\|\s*(?:mut\s+)?{name}\s*(?:\||:)"
    )


def _receiver_statements(
    file: RustFile, span: tuple[int, int], parameter: str, receiver: str
) -> Window:
    """Return the body statements that add arguments to *parameter*.

    A statement that calls the parameter is that command's argument, wherever
    the call sits (`if enabled { command.arg("build") }` included). Statement
    boundaries come from the masked text, so a `;` inside a string does not
    split a statement, while each statement is also kept as written so a flag
    in a string stays readable. The parameter's name is replaced by the
    caller's binding in both forms, because the probe consumer reads the
    helper's statements as part of the caller's window.

    Every statement's braces are kept, in place, because a later statement's
    block depth decides whether its probe flag is unconditional; a statement
    that follows the closing brace of a block keeps that brace in front of it.
    A later declaration of the parameter's name or a reassignment of it means
    the name no longer denotes the caller's command, so nothing after that
    statement is read. A statement that builds another command keeps its other
    operands: the constructor's own chain is dropped, and a use of the
    parameter beside it is still read. An assignment
    reached through a separator (`holder.target = ..`) moves that field rather
    than the parameter, so it ends nothing. A loop whose pattern binds the
    parameter (`for (target,) in [(other,)] { .. }`) rebinds it to the loop's
    element, so its body's calls are not the caller's either and the read ends
    at the loop. That declines a helper the scan cannot attribute, which can
    miss compiler work rather than invent it.

    A flag behind a short circuit
    (`query && command.arg("--version").get_args().next().is_some()`) is not on
    every path, so a statement with a `&&` or `||` before the call keeps a
    block open around the call; the caller's depth is closed again at the end,
    because the helper has returned by then. A closure parameter that names the
    command parameter (`|_: (), target: &mut Command| ..`) shadows it wherever
    in the header it sits, so nothing after that statement is read.

    A call written inside a closure body runs only when the closure is called,
    even when the header names no parameter (`|| { target.arg("build") }`), and
    a call inside a match arm whose pattern binds the parameter's name reaches
    the arm's value rather than the caller's command. Neither is the caller's
    work, so the body is declined from the statement that holds the call.

    A `return` ends the helper's path there, and the statements after it run
    only when the return was skipped. They are therefore kept conditional, and
    the keyword is blanked in the masked form so the caller's reader does not
    start a new run at them: the caller's own statements after the call run on
    both paths and stay in the run they belong to, which is what keeps a launch
    after the call on the returning path's argument list.

    Rewriting the parameter to the caller's binding is only sound while that
    name means nothing else in the helper. A helper that receives the command
    as `target` and names another of its own parameters `cmd` would, once
    spliced into a caller whose binding is `cmd`, read that other value's calls
    as the command's. The whole body is therefore declined when it mentions the
    caller's binding at all, since the splice cannot tell the two apart.

    Returns
    -------
    Window
        The statements that call the parameter, semicolon-separated, with the
        braces of the statements between them retained.
    """
    start, end = span
    collides = re.compile(rf"\b{re.escape(receiver)}\b")
    if receiver != parameter and collides.search(file.masked, start, end) is not None:
        return Window("", "")
    helper = _helper(parameter, receiver)
    pieces, masked_pieces = _collect_pieces(file, span, helper)
    if not pieces:
        return Window("", "")
    pieces, guarded = _returning_tail(pieces, masked_pieces, receiver)
    # The read may stop inside a block the helper still holds open (a
    # `Command::new` in the block ends it), so the window is closed before it
    # is spliced, and the caller's own depth resumes after the call.
    unclosed = sum(piece.count("{") - piece.count("}") for piece in guarded)
    closers = "}" * max(unclosed, 0)
    return Window(";\n".join([*pieces, closers]), ";\n".join([*guarded, closers]))


class _Collect(typ.NamedTuple):
    """The helper splice being read and its rebinding pattern.

    Attributes
    ----------
    file:
        The file whose helper body is being read.
    start:
        The offset where the helper's body begins.
    shadow:
        The pattern that matches a declaration or closure binding the
        parameter.
    helper:
        The parameter and the caller's binding it is rewritten to.
    """

    file: RustFile
    start: int
    shadow: re.Pattern[str]
    helper: _Helper


def _collect_pieces(
    file: RustFile, span: tuple[int, int], helper: _Helper
) -> tuple[list[str], list[str]]:
    """Return the helper's statements as written and masked, up to a rebinding.

    A declaration of the parameter's name or a reassignment of it ends the
    helper's attribution: nothing after that statement is the caller's command.
    A shadowing `let`'s initializer evaluates before the new binding exists, so
    a launch written there is still the caller's command's and is kept before
    the read stops.

    Returns
    -------
    tuple[list[str], list[str]]
        The kept pieces as written and their masked twins.
    """
    start, end = span
    context = _Collect(file, start, _rebinding_pattern(helper.parameter), helper)
    pieces: list[str] = []
    masked_pieces: list[str] = []
    for offset, statement in _statements(file.masked, start, end):
        candidate, stop = _collect_statement(context, _Statement(statement, offset))
        if candidate is not None:
            raw, kept = _receiver_statement(
                file.text, candidate.offset, candidate.text, helper
            )
            pieces.append(raw)
            masked_pieces.append(kept)
        if stop:
            break
    return pieces, masked_pieces


def _collect_statement(
    context: _Collect, piece: _Statement
) -> tuple[_Statement | None, bool]:
    """Return the statement to splice and whether the helper read stops.

    Returns
    -------
    tuple[_Statement | None, bool]
        The statement slice to keep, or None when nothing is kept, and whether
        the statements after this one are no longer the caller's.
    """
    if _hidden_use(context.file.masked, context.start, piece, context.helper):
        return None, True
    if _rebinds_the_parameter(piece.text, context.shadow, context.helper):
        return (
            _shadow_initializer(context.file, context.start, piece, context.helper),
            True,
        )
    return piece, False


def _shadow_initializer(
    file: RustFile, start: int, piece: _Statement, helper: _Helper
) -> _Statement | None:
    """Return the shadowing `let`'s initializer with its branch structure.

    The call on the old receiver runs before the new binding comes into scope,
    so it stays the caller's command's, while calls after the initializer now
    run on the new binding and are dropped. The enclosing branches and their
    braces are kept so a conditional initializer stays conditional; the
    declaration itself is blanked, because the new binding is not the caller's
    command. A declaration whose initializer does not call the parameter
    contributes nothing, and a declaration that binds another name is not a
    shadow of the parameter at all.

    Returns
    -------
    _Statement | None
        The masked statement with the initializer and its branches kept, or
        None when no shadowing `let`'s initializer calls the parameter.
    """
    binder = re.compile(rf"\blet\b[^=;]*\b{re.escape(helper.parameter)}\b").search(
        piece.text
    )
    if binder is None:
        return None
    equals = initializer_equals(piece.text, binder.end(), len(piece.text))
    if equals is None:
        return None
    init_start = equals + 1
    init_end = _initializer_end(piece.text, init_start)
    initializer = _Statement(piece.text[init_start:init_end], piece.offset + init_start)
    if helper.own.search(initializer.text) is None or _hidden_use(
        file.masked, start, initializer, helper
    ):
        return None
    return _Statement(
        _shadow_text(piece.text, binder.start(), init_start, init_end), piece.offset
    )


def _initializer_end(masked: str, start: int) -> int:
    """Return the offset just past the initializer starting at *start*.

    The initializer ends at the first `;` outside its brackets or at a closing
    bracket that closes the declaration's enclosing block, so a block
    initializer's own semicolons stay inside it.

    Returns
    -------
    int
        The exclusive end of the initializer expression.
    """
    depth = 0
    for index in range(start, len(masked)):
        char = masked[index]
        depth += _BRACKET_DELTAS.get(char, 0)
        if depth < 0:
            return index
        if char == ";" and depth == 0:
            return index
    return len(masked)


def _shadow_text(masked: str, binder: int, init_start: int, init_end: int) -> str:
    """Return *masked* with the declaration blanked and later calls dropped.

    The returned text has the same length and offsets as *masked*, so the
    original source slice still supplies the raw form; only the initializer
    and the branch structure around it remain.

    Returns
    -------
    str
        The masked text with the binder and post-binding code blanked.
    """
    kept = [" "] * len(masked)
    for index in range(binder):
        kept[index] = masked[index]
    for index in range(init_start, init_end):
        kept[index] = masked[index]
    for token in _SHADOW_MARKERS.finditer(masked, init_end):
        for index in range(token.start(), token.end()):
            kept[index] = masked[index]
    return "".join(kept)


def _receiver_statement(
    text: str, offset: int, statement: str, helper: _Helper
) -> tuple[str, str]:
    """Return one helper statement's piece, without another command's chain.

    The statement is taken as written and masked, so a literal stays readable
    while its structure comes from the mask. A constructor written beside a use
    of the parameter is another command's, so its own chain is dropped from
    both forms while the rest of the statement keeps its order.

    Returns
    -------
    tuple[str, str]
        The statement as written and its masked twin, ready for the caller.
    """
    raw = text[offset : offset + len(statement)]
    chain = _constructor_chain(statement)
    if chain is not None:
        # The other command's chain is dropped, but a call the parameter makes
        # inside it still runs first
        # (`Command::new(target.arg("build").get_program())`), so those calls
        # are kept while the rest of the chain goes.
        for begin, stop in sorted(
            spans_outside(statement, chain, helper.parameter), reverse=True
        ):
            blank = " " * (stop - begin)
            raw = raw[:begin] + blank + raw[stop:]
            statement = statement[:begin] + blank + statement[stop:]
    return _receiver_piece(raw, statement, helper)


def _receiver_piece(raw: str, statement: str, helper: _Helper) -> tuple[str, str]:
    """Return one helper statement as written and masked, for the caller.

    A statement that calls the parameter is kept with its argument, rewritten to
    the caller's binding. Every use in the statement is rewritten, because a
    statement can read the parameter once and then add to it
    (`if target.get_program() != "x" { target.arg("build") }`). Any other
    statement keeps only its braces, because they move the block depth a later
    statement is judged at. A call behind `&&` or `||` may not run, so it is
    wrapped in a block of its own. A call after a `return` in the same
    statement is wrapped too, because the return ends the helper's path there;
    a call that is the return's own expression is not, because it runs before
    control leaves.

    Returns
    -------
    tuple[str, str]
        The statement as written and its masked twin, both with the braces that
        place it in the caller's depth.
    """
    found = helper.own.search(statement)
    if found is None:
        # The braces place the statement in the caller's depth. They are kept
        # in the order they were written, with the `else` (and any `if` that
        # qualifies it) beside them, because a `else` written between them is
        # what pairs the arms of a choice; dropping it makes the arms read as
        # code that runs one after the other. A `return` is kept where it is
        # written, because it ends the helper's path there: after the block it
        # would end every path, and the caller would read the block's code as
        # unconditional.
        marker = "".join(token[0] for token in _BRACES_AND_ARMS.finditer(statement))
        return marker, marker
    piece = raw
    masked_piece = statement
    if helper.receiver != helper.parameter:
        # The uses are found in the masked statement and spliced into both
        # forms at the same offsets, so the two stay the same length and the
        # reader can still index one by the other.
        for use in reversed(list(helper.own.finditer(masked_piece))):
            piece = f"{piece[: use.start()]}{helper.receiver}.{piece[use.end() :]}"
            masked_piece = (
                f"{masked_piece[: use.start()]}{helper.receiver}."
                f"{masked_piece[use.end() :]}"
            )
    if _guards_the_call(masked_piece, found.start()):
        return "{" + piece + "}", "{" + masked_piece + "}"
    returned = _RETURN.search(masked_piece, 0, found.start())
    if returned is not None and _return_is_complete(
        masked_piece, returned.end(), found.start()
    ):
        # A `return` before the call ends the helper's path, so the flag is
        # given only to the caller's path that reaches it. A call that is the
        # return's own expression runs before control leaves, so it stays
        # unconditional: whitespace or an opening bracket between the two is
        # the expression (`return (target.arg(..))`), not a finished return.
        return "{" + piece + "}", "{" + masked_piece + "}"
    return piece, masked_piece


def _return_is_complete(masked: str, after: int, before: int) -> bool:
    """Report whether the `return` ending at *after* has left its expression.

    A `return` whose expression runs past *before* returns the call's value, so
    the call runs before control leaves and is unconditional. The expression
    ends at a `;` written at its own level or at a closer that ends a bracket
    opened before the `return`; either means the call after it is a later
    statement of the helper's path and runs only when the return was skipped.

    Returns
    -------
    bool
        True when the return's expression has ended before *before*.
    """
    depth = 0
    for char in masked[after:before]:
        if char == ";" and depth == 0:
            return True
        depth += _BRACKET_DELTAS.get(char, 0)
        if depth < 0:
            return True
    return False
