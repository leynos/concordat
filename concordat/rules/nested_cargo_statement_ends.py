"""Find the `;` offsets that end a statement in a command's window.

A `;` inside a block given to one of the command's own argument calls or to a
builder method on its chain does not end the statement, because the chain
continues after the block closes. A `;` inside square brackets is an array
repeat, not a statement boundary. Every other `;` ends a statement, whether or
not it sits inside parentheses, so a spliced helper's body splits as it would
on its own.
"""

from __future__ import annotations

import re
import typing as typ

from .nested_cargo_words import _ARGUMENT_CALL

# A method call on a chain receiver, such as `.current_dir(..)`, is a builder
# call as much as `.arg(..)` is: a block argument it is given may hold a
# statement of its own without ending the chain.
_METHOD_CALL: typ.Final = re.compile(r"\.\s*[A-Za-z_]\w*\s*\(")


class _EndScan:
    """Track the brackets that decide whether a `;` ends a statement.

    An argument call's block may hold a `;` of its own, and a square bracket
    may hold an array repeat, without ending the statement.
    """

    def __init__(self, argument_parens: set[int]) -> None:
        """Start scanning with the offsets of the command's argument parens."""
        self._argument_parens = argument_parens
        self._enclosing: list[bool] = []
        self._blocks = 0
        self._squares = 0

    def feed(self, at: int, char: str) -> bool:
        """Apply one character and report whether it ends a statement.

        Returns
        -------
        bool
            True when the character is a `;` that ends a statement.
        """
        if char == "(":
            self._enclosing.append(at in self._argument_parens)
        elif char == "[":
            self._squares += 1
            self._enclosing.append(False)
        elif char in ")]":
            self._close(char)
        elif char == "{":
            self._blocks += 1
        elif char == "}":
            self._blocks = max(self._blocks - 1, 0)
        elif char == ";":
            return self._ends_statement()
        return False

    def _close(self, char: str) -> None:
        """Apply a closing bracket to the scan's state."""
        if char == "]":
            self._squares = max(self._squares - 1, 0)
        if self._enclosing:
            self._enclosing.pop()

    def _ends_statement(self) -> bool:
        """Report whether a `;` at the current position ends a statement."""
        if self._squares:
            return False
        return not (self._blocks and any(self._enclosing))


def _statement_ends(masked: str) -> typ.Iterator[int]:
    """Yield the offset of each `;` that ends a statement.

    A `;` inside a block given to one of the command's own argument calls does
    not end the statement, because the chain continues after the block closes
    (`command.arg({ let flag = "--quiet"; flag }).status()`). Ending there
    would leave the rest of the chain with no receiver, and so lose the launch
    and the run it begins. A `;` inside square brackets is an array repeat
    (`[value; count]`), not a statement boundary, so the chain that follows it
    keeps its receiver. Every other `;` ends a statement, whether or not it
    sits inside parentheses, so a spliced helper's body splits as it would on
    its own.

    Yields
    ------
    int
        The offset of a `;` that ends a statement, in source order.
    """
    argument_parens = {found.end() - 1 for found in _ARGUMENT_CALL.finditer(masked)}
    argument_parens.update(found.end() - 1 for found in _METHOD_CALL.finditer(masked))
    scan = _EndScan(argument_parens)
    for at, char in enumerate(masked):
        if scan.feed(at, char):
            yield at
