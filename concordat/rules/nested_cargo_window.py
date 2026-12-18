"""Text windows over a Rust source, and the command binding they carry.

A command's arguments are read from the statement that constructs it to the
next constructor or function item. :class:`Window` holds such a slice in its
original and masked forms, and :class:`RustFile` holds the whole file with the
structure read once from it. The binding is read from the masked source so a
comment between `=` and the constructor does not hide the name, and a short
circuit is recognised wherever the readers split a statement.
"""

from __future__ import annotations

import re
import typing as typ

if typ.TYPE_CHECKING:
    from .nested_cargo_shadows import FileIndex


SHORT_CIRCUIT: typ.Final = re.compile(r"&&|\|\|")


BINDING: typ.Final = re.compile(
    r"let[ \t]+(?:mut[ \t]+)?(?P<name>\w+)[ \t]*(?::[^=;]+)?=\s*"
    r"(?:[A-Za-z_]\w*[ \t]*::[ \t]*)*$"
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

    Returns
    -------
    str | None
        The bound name, or None when the constructor is not bound.
    """
    bound = BINDING.search(masked[max(0, start - 120) : start])
    return None if bound is None else bound["name"]
