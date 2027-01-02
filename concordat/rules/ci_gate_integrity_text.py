"""Strip the parts of shell, Make and YAML text that run nothing of their own."""

from __future__ import annotations

import re
import typing as typ

# Bash's `$'...'` allows an escaped quote inside; a plain single quote does not.
_QUOTED: typ.Final = re.compile(r"\$'(?:\\.|[^'\\])*'|'[^']*'|\"(?:\\.|[^\"\\])*\"")
# The expansion writes `$$`, a literal dollar, as a NUL.
_SUBSTITUTION: typ.Final = re.compile(r"[$\x00]\(")


def blank_quoted(text: str) -> str:
    """Replace each quoted string, which holds no command of the line's own.

    Returns
    -------
    str
        The text with each quoted string written as `Q`.
    """
    return _QUOTED.sub("Q", text)


def _closing(text: str, opening: int) -> int:
    """Return the index of the parenthesis closing the one at *opening*."""
    depth = 0
    for index in range(opening, len(text)):
        depth += {"(": 1, ")": -1}.get(text[index], 0)
        if not depth:
            return index
    return len(text) - 1


def without_substitutions(text: str) -> str:
    """Blank `$(shell ...)` and `$$(...)`, whose statuses are their own.

    Returns
    -------
    str
        The text with each substitution written as `V`.
    """
    while match := _SUBSTITUTION.search(text):
        end = _closing(text, match.end() - 1)
        text = f"{text[: match.start()]}V{text[end + 1 :]}"
    return text


def _comment_start(line: str) -> int:
    """Return where a line's `#` comment starts, or the line's length.

    A `#` opens a comment at the start of a word outside quotes, as the shell,
    Make and YAML read it.

    Returns
    -------
    int
        The index of the `#`, or the line's length.
    """
    # Quoted text is masked one character for one, so the index still holds.
    masked = _QUOTED.sub(lambda match: "Q" * len(match.group()), line)
    found = re.search(r"(?:^|(?<=[ \t;]))#", masked)
    return found.start() if found else len(line)


def without_comments(text: str) -> str:
    """Return *text* with its comments removed, so they prove nothing.

    Returns
    -------
    str
        Each line up to its comment.
    """
    return "\n".join(line[: _comment_start(line)] for line in text.splitlines())
