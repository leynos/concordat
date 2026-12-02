"""Read the shell lookups and path words a tool-path variable is built from.

A Makefile finds a tool with `$(shell command -v NAME)`, optionally falling back
to a path under `$HOME`, or with `[ -x PATH ] && echo PATH`. Each lookup here is
read only when every value it can print ends in the tool's own name.
"""

from __future__ import annotations

import re
import typing as typ

from .makefile_expansion import EXPANSION_PASSES

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_NAME: typ.Final = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_PATH_WORD: typ.Final = re.compile(r"[A-Za-z0-9_./$()-]+")
_REFERENCE: typ.Final = re.compile(r"\$\(([A-Za-z_][A-Za-z0-9_]*)\)")
# The lookup `command -v NAME` or `which NAME`, then optionally a fallback that
# prints one path under `$HOME`. The path is a literal (letters, digits, `_`,
# `.`, `-` and `/`), so it names a file, not a command, and nothing else prints.
_HOME: typ.Final = r"(?:\$\$HOME|\$\(HOME\))"
_PATH: typ.Final = r"/[\w./-]+"
_HOME_FALLBACK_BODY: typ.Final = re.compile(
    r"(?P<finder>command\s+-v|which)\s+(?P<name>[A-Za-z][A-Za-z0-9_-]*)(?:\s+2>/dev/null)?"
    r"(?:\s+\|\|\s+(?:"
    rf"printf\s+'%s(?P<tail>{_PATH})'\s+\"{_HOME}\""
    rf"|printf\s+'%s'\s+\"{_HOME}(?P<whole>{_PATH})\""
    rf"|echo\s+\"{_HOME}(?P<echoed>{_PATH})\""
    r"))?"
)
_EXECUTABLE_BODY: typ.Final = re.compile(
    r'\[\s+-x\s+"(?P<tested>[^"]+)"\s+\]\s+&&\s+echo\s+"(?P<printed>[^"]+)"'
)


def path_name(text: str, known: cabc.Mapping[str, str]) -> str | None:
    """Return the last component of a path word, or None when it is not one.

    Returns
    -------
    str | None
        The tool name the word ends in. Variables the Makefile assigns are
        substituted first; a reference left in the directory part is data from
        the environment (`$(HOME)`), but one in the last component is not.
    """
    word = text.strip()
    for _ in range(EXPANSION_PASSES):
        updated = _REFERENCE.sub(lambda m: known.get(m.group(1), m.group(0)), word)
        if updated == word:
            break
        word = updated
    if _PATH_WORD.fullmatch(word) is None:
        return None
    directory, _, last = word.rpartition("/")
    if _REFERENCE.sub("", directory).count("$") or "(" in _REFERENCE.sub("", directory):
        return None
    return last if _NAME.fullmatch(last) else None


def _lookup_tool(body: str, *, is_name_only: bool) -> str | None:
    """Return the tool a `command -v`/`which` lookup (with fallback) finds, or None."""
    lookup = _HOME_FALLBACK_BODY.fullmatch(body)
    if lookup is None:
        return None
    # `which` may print nothing for a missing tool, which would leave a command
    # word empty; as part of a target name that is only an absent word.
    if lookup.group("finder") == "which" and not is_name_only:
        return None
    name = lookup.group("name")
    path = lookup.group("tail") or lookup.group("whole") or lookup.group("echoed")
    return name if path is None or path.rpartition("/")[2] == name else None


def _executable_tool(body: str, known: cabc.Mapping[str, str]) -> str | None:
    """Return the tool `[ -x P ] && echo P` prints, or None for any other body."""
    probe = _EXECUTABLE_BODY.fullmatch(body)
    if probe is None or probe.group("tested") != probe.group("printed"):
        return None
    return path_name(probe.group("printed"), known)


def shell_tool(
    body: str, known: cabc.Mapping[str, str], *, is_name_only: bool
) -> str | None:
    """Return the tool a `$(shell ...)` body looks up, or None for any other shell."""
    return _lookup_tool(body, is_name_only=is_name_only) or _executable_tool(
        body, known
    )


def words(text: str) -> list[str]:
    """Split *text* on whitespace outside any parenthesis, as Make's words are."""
    words: list[str] = []
    depth = 0
    current = ""
    for char in text:
        depth += char == "("
        depth -= char == ")"
        if char.isspace() and depth == 0:
            words.extend([current] if current else [])
            current = ""
        else:
            current += char
    return [*words, current] if current else words
