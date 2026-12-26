"""Text windows over a Rust source, and the command binding they carry.

A command's arguments are read from the statement that constructs it to the
next constructor or function item. :class:`Window` holds such a slice in its
original and masked forms, and :class:`RustFile` holds the whole file with the
structure read once from it. The binding is read from the masked source so a
comment between `=` and the constructor does not hide the name, grouping
parentheses around a single chain are accepted while those holding a tuple are
not, and a short circuit is recognised wherever the readers split a statement.
"""

from __future__ import annotations

import re
import typing as typ

from .nested_cargo_syntax import TURBOFISH, generic_arguments_end

if typ.TYPE_CHECKING:
    from .nested_cargo_shadows import FileIndex


SHORT_CIRCUIT: typ.Final = re.compile(r"&&|\|\|")


BINDING: typ.Final = re.compile(
    r"let\s+(?:mut\s+)?(?P<name>\w+)\s*(?::[^=;]+)?=\s*"
    r"(?P<group>(?:\(\s*)*)(?:[A-Za-z_]\w*\s*::\s*)*$"
)


class Window(typ.NamedTuple):
    """A command's statements in original and masked form, offset for offset.

    Attributes
    ----------
    text:
        The statements as written, so a flag inside a string is still readable.
    masked:
        The same statements with comments and literal bodies blanked, so a
        brace or semicolon in a literal neither opens a block nor ends a
        statement.
    base:
        The offset in the file's masked source where *text* begins. A window
        built from a command's constructor starts at that constructor, while a
        spliced helper body or a test window may begin elsewhere; the reader
        uses it to compare a constructor's offset against the command under
        review.
    """

    text: str
    masked: str
    base: int = 0


class RustFile(typ.NamedTuple):
    """A Rust file's text, its masked twin, and the structure read from it.

    Attributes
    ----------
    text:
        The file as written, so a flag inside a string stays readable.
    masked:
        The same text with comments and literal bodies blanked.
    closers:
        Each opening brace's offset mapped to its closing brace.
    index:
        The function definitions and item boundaries, indexed once per file.
    """

    text: str
    masked: str
    closers: dict[int, int]
    index: FileIndex


def _bound_name(masked: str, start: int) -> str | None:
    """Return the name the command built at *start* is bound to, if any.

    The binding is read from the masked source because Rust treats a comment
    between the `=` and the constructor as whitespace: in
    `let mut cmd = /* fixture */ Command::new("rustc")` the raw text hides the
    binding, while the masked text keeps the offsets and leaves only spaces.
    Grouping parentheses may likewise be separated by whitespace or a masked
    comment (`let mut cmd = ( (Command::new("cargo")) )`), so the opener count
    is taken from the parentheses themselves rather than the group's width.

    Returns
    -------
    str | None
        The bound name, or None when the constructor is not bound.
    """
    bound = BINDING.search(masked[max(0, start - 120) : start])
    if bound is None:
        return None
    opens = bound["group"].count("(")
    if opens and not _groups_one_chain(masked, start, opens):
        return None
    return bound["name"]


def _groups_one_chain(masked: str, start: int, opens: int) -> bool:
    """Report whether the grouping parentheses around *start* hold one chain.

    A tuple or a pair written in grouping parentheses
    (`let cmd = (Command::new("cargo"), other);`) binds a value that is not the
    command alone, so only a chain without a top-level comma counts. The scan
    stops when the outermost group closes, and a comma at any depth between the
    chain and that outermost close (`((Command::new("cargo")), other)`) rejects
    the binding too.

    Returns
    -------
    bool
        True when no comma or semicolon sits at or below the chain's own depth
        before the outermost group closes.
    """
    depth = 0
    index = start
    while index < len(masked):
        generic = TURBOFISH.match(masked, index)
        if generic is not None:
            end = generic_arguments_end(masked, generic.end())
            if end is None:
                return False
            index = end
            continue
        char = masked[index]
        if char in ",;" and depth <= 0:
            return False
        depth = _group_depth_after(char, depth)
        if depth == -opens:
            return True
        index += 1
    return False


def _group_depth_after(char: str, depth: int) -> int:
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
        return depth - 1
    return depth
