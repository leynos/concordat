"""Make a helper's statements after a `return` conditional for its caller.

A helper's body is spliced into the caller's window, so a `return` inside it
must not become the caller's. The code after a `return` runs only when the
return was skipped, so it is wrapped in a block of its own and the keyword is
blanked in the masked form (same length, so the two forms still index each
other). The caller's own statements after the call then stay in the run the
returning path reached.

A `return` is read where it is written, whether it shares a piece with code
after it or sits in a piece of its own. Code after the statement that holds
the return is guarded too, because the helper's path has ended by then:
`if skip { target.arg("main.rs"); return; } target.arg("--version")` puts the
probe after the return on the path that skipped the block, so the caller's
launch must not treat that path as compiling `main.rs`. Calls inside the
return's own expression stay unconditional, because they run before control
leaves.

An unconditional `return` -- one with no block open before it in its piece --
ends every path through the helper, so the statements after it are dropped
rather than guarded: nothing after such a return runs. A later conditional
return is still read after an earlier one, because the earlier one ends only
its own path; an unconditional return written after it still ends the rest.

:mod:`concordat.rules.nested_cargo_handoffs` splices the pieces these functions
return into the caller's window.
"""

from __future__ import annotations

import re

from .nested_cargo_receivers import CommandTarget, launch_at
from .nested_cargo_syntax import _RETURN, _blanked_return, _returns_unconditionally

_ELSE = re.compile(r"\belse\b")


def _returning_tail(
    pieces: list[str], masked_pieces: list[str], name: str
) -> tuple[list[str], list[str]]:
    """Make a helper's statements after a `return` conditional for the caller.

    A `return` ends the helper's path where it is written, and the statements
    after it run only when the return was skipped. Left as they are, the masked
    form would make the caller's reader start a new run at them and lose the
    caller's own continuation from the returning path. Blanking the keyword in
    the masked form (same length, so the two forms still index each other) and
    wrapping only the statements after it in one block keeps them conditional,
    while the return statement itself runs whenever control reaches it: a call
    that is the return's own expression executes before control leaves, so it
    is not made conditional by the return that follows it. The caller's
    statements after the call stay in the run they belong to. The wrapper
    braces are added to both forms at the same offsets, so a literal in a
    guarded statement is still read from the text it was written in.

    A `return` inside a block ends only that path, and the code after the
    statement that holds it is guarded even when it shares the return's piece
    (`if skip { target.arg("main.rs"); return; } target.arg("--version")`),
    because the return ends the helper's path before the later call runs. The
    guard opens after the block the return sits in and any `else` arm written
    beside it, so the arm still pairs with its `if`.

    A `return` with no block open before it in its piece ends every path
    through the helper, so the statements after it are dropped rather than
    guarded: nothing after an unconditional return runs. A later conditional
    return is still found after an earlier one, so an unconditional return
    written after it still ends the rest of the helper.

    A launch is the command's own only when it is made on *name*, so a call on
    another receiver (`other.output()`) does not change the guard.

    Returns
    -------
    tuple[list[str], list[str]]
        The statements as written and masked, with the returning path's tail in
        a block of its own, or dropped when it is unreachable.
    """
    kept_text: list[str] = []
    kept_masked: list[str] = []
    opening: tuple[int, int] | None = None
    for index, (piece, masked_piece) in enumerate(
        zip(pieces, masked_pieces, strict=True)
    ):
        for found in _RETURN.finditer(masked_piece):
            if _returns_unconditionally(masked_piece, found.start()):
                # Nothing after this return runs, so the piece is cut at the
                # end of the return's own expression and every later piece is
                # dropped.
                stop = _return_expression_end(masked_piece, found.end())
                kept_text.append(piece[:stop])
                kept_masked.append(_blanked_return(masked_piece[:stop]))
                return _guarded(kept_text, kept_masked, opening)
            if opening is None and _may_wrap(masked_pieces, index, name, found.start()):
                opening = _guard_opening(masked_piece, found, index)
        kept_text.append(piece)
        kept_masked.append(_blanked_return(masked_piece))
    return _guarded(kept_text, kept_masked, opening)


def _may_wrap(masked_pieces: list[str], index: int, name: str, return_at: int) -> bool:
    """Report whether a guard around the tail would keep its block boundary.

    A launch the command itself makes earlier on the returning path would sit
    in a block the guard's opening brace changes the identity of, and the
    caller's continuation after the call would then be lost to that launch's
    path. A launch on another receiver (`other.output()`) is not the command's
    and does not stand in the way. The returning piece is read only up to the
    `return` at *return_at*, because a launch after the return belongs to the
    guarded tail and cannot block its own guard.

    Returns
    -------
    bool
        True when no earlier piece, and no text before the return in the
        returning piece, launches the command on *name*.
    """
    # The spliced pieces are read for a bound command, so a launch is the
    # command's only when it is called on *name*; no constructor is the
    # caller's own within a helper's body.
    pieces = [*masked_pieces[:index], masked_pieces[index][:return_at]]
    return not any(
        launch_at(before, 0, len(before), CommandTarget(name, None)) is not None
        for before in pieces
    )


def _guard_opening(
    masked_piece: str, returned: re.Match[str], index: int
) -> tuple[int, int]:
    """Return where the guard after the conditional return at *returned* opens.

    The guard opens after the statement that holds the return, past any `else`
    arm written beside the block, because that is where the code that runs only
    when the block was skipped begins. A statement that ends at the piece's
    edge leaves the guard to open at the start of the next piece, which is
    where the tail's statements begin.

    Returns
    -------
    tuple[int, int]
        The piece the guard opens in and the offset within it.
    """
    end = _statement_end(masked_piece, returned.start(), returned.end())
    if masked_piece[end:].strip():
        return index, end
    return index + 1, 0


def _statement_end(masked: str, return_at: int, expression_end: int) -> int:
    """Return the offset just past the statement that holds the return.

    The return sits inside a block, so its statement ends when that block and
    every block enclosing it have closed and no `else` continues the chain. A
    depth-zero `;` ends the statement as well, which keeps the scan inside the
    piece even when a block expression is followed by another statement.

    Returns
    -------
    int
        The offset just past the enclosing statement, or the piece's length
        when no brace closes it.
    """
    depth = masked.count("{", 0, return_at) - masked.count("}", 0, return_at)
    index = expression_end
    while index < len(masked):
        match masked[index]:
            case "{":
                depth += 1
            case "}":
                depth -= 1
                if depth == 0:
                    following = _next_token(masked, index + 1)
                    if _ELSE.match(masked, following) is not None:
                        index = following
                        continue
                    return index + 1
            case ";" if depth == 0:
                return index + 1
        index += 1
    return len(masked)


def _next_token(masked: str, at: int) -> int:
    """Return the offset of the first non-space character at or after *at*."""
    while at < len(masked) and masked[at].isspace():
        at += 1
    return at


def _return_expression_end(masked: str, after: int) -> int:
    """Return the offset just past the expression that follows a `return`.

    The expression ends at a `;` written at its own level or at a closer that
    ends a bracket opened before the `return`. Everything from there is code
    after the return, which runs only when it was skipped; nothing after an
    unconditional return runs at all.

    Returns
    -------
    int
        The offset just past the `;` that ends the expression, or the piece's
        length when the expression runs to its edge.
    """
    depth = 0
    for index in range(after, len(masked)):
        match masked[index]:
            case "(" | "[" | "{":
                depth += 1
            case ")" | "]" | "}":
                depth -= 1
                if depth < 0:
                    return index
            case ";" if depth == 0:
                return index + 1
    return len(masked)


def _guarded(
    kept_text: list[str],
    kept_masked: list[str],
    opening: tuple[int, int] | None,
) -> tuple[list[str], list[str]]:
    """Open a guard at *opening* and close it at the end of the kept pieces.

    Closing at the last kept piece keeps the caller's own continuation after
    the call out of the guard, so it stays in the run the returning path
    reached. An opening that falls past the kept pieces has no tail to guard
    and is left out.

    Returns
    -------
    tuple[list[str], list[str]]
        The kept statements as written and masked, with the guard's braces in
        both forms at the same offsets.
    """
    if opening is None or opening[0] >= len(kept_text):
        return kept_text, kept_masked
    index, offset = opening
    if offset > len(kept_text[index]):
        # The piece was cut at an unconditional return before the guard could
        # open, so there is no tail to guard.
        return kept_text, kept_masked
    kept_text[index] = kept_text[index][:offset] + "{" + kept_text[index][offset:]
    kept_masked[index] = kept_masked[index][:offset] + "{" + kept_masked[index][offset:]
    kept_text[-1] += "}"
    kept_masked[-1] += "}"
    return kept_text, kept_masked
