"""Read a tool-path variable: every alternative ends in the tool's own name.

A Makefile often finds a tool by searching, then falling back:

    CARGO ?= $(or $(shell command -v cargo 2>/dev/null),$(HOME)/.cargo/bin/cargo)
    UV ?= $(if $(wildcard $(HOME)/.local/bin/uv),$(HOME)/.local/bin/uv,uv)

The expansion cannot follow `$(shell ...)` or `$(wildcard ...)`, so `$(CARGO)
test` stays unresolved. But when every alternative the value can take names the
same tool (the last path component of each is `cargo`), then whichever one Make
picks, the recipe runs `cargo`, and the variable can be read as that name.

The reading is deliberately narrow. The variable must be named for the tool
(`CARGO` for `cargo`), and its value must be a search built from:

* a path word (letters, digits, `_`, `.`, `/`, `-`, plain `$(NAME)` references
  in its directory part, no glob characters) whose last component is the name;
* `$(shell command -v NAME)`, optionally with `2>/dev/null` and optionally
  followed by `|| printf '%s/DIR/NAME' "$$HOME"` (or
  `printf '%s' "$$HOME/DIR/NAME"`, or `echo "$(HOME)/DIR/NAME"`), a fallback
  that prints one path ending in NAME; no other shell but
  `$(shell [ -x "PATH" ] && echo "PATH")`, which prints the one path word it
  tests or nothing;
* `$(wildcard PATH)` with a path word as its argument;
* `$(or ...)` over qualifying alternatives;
* `$(firstword ...)` over qualifying words (`$(firstword $(wildcard P) NAME)`);
* `$(if COND,THEN,ELSE)` over qualifying branches, whose condition is a
  `$(wildcard PATH)` or text free of side effects.

Anything else (another shell command, a glob, a branch that is empty, an `if`
without an else, alternatives naming different tools) leaves the variable
unresolved, which is the safe reading.
"""

from __future__ import annotations

import re
import typing as typ

from .makefile_expansion import (
    Assignments,
    close_of,
    is_pure,
    top_level_commas,
)
from .makefile_tool_lookups import path_name, shell_tool, words

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_CALL: typ.Final = re.compile(r"\$\((or|if|shell|wildcard|firstword)\s+")


def _call_body(text: str) -> tuple[str, str] | None:
    """Return the function and body of *text* when it is one whole call."""
    match = _CALL.match(text)
    if match is None or close_of(text, 1) != len(text) - 1:
        return None
    return match.group(1), text[match.end() : -1]


def _single(names: list[str | None]) -> str | None:
    """Return the one name every alternative agrees on, or None."""
    if names and None not in names and len(set(names)) == 1:
        return names[0]
    return None


def _condition_is_safe(condition: str, known: Assignments) -> bool:
    """Return whether an `if` condition only tests text or file existence."""
    call = _call_body(condition.strip())
    if call is not None and call[0] == "wildcard":
        return path_name(call[1], known) is not None
    return is_pure(condition, known, known.assigned)


def _arguments(body: str) -> list[str]:
    """Split a call's body on its top-level commas."""
    commas = top_level_commas(body)
    return [
        body[start:end]
        for start, end in zip(
            [0, *(i + 1 for i in commas)], [*commas, len(body)], strict=True
        )
    ]


def _if_alternative(body: str, known: Assignments) -> str | None:
    """Return the tool both branches of `$(if COND,THEN,ELSE)` name, or None."""
    parts = _arguments(body)
    if len(parts) != 3 or not _condition_is_safe(parts[0], known):
        return None
    return _single([_alternative(part, known) for part in parts[1:]])


def _firstword_alternative(body: str, known: Assignments) -> str | None:
    """Return the tool `$(firstword ...)` names when its last word is a literal."""
    found = words(body)
    if not found or not _is_never_empty(found[-1]):
        return None
    return _single([_alternative(word, known) for word in found])


def _call_alternative(function: str, body: str, known: Assignments) -> str | None:
    """Return the tool a search call names, or None for any call not read."""
    match function:
        case "or":
            return _single([_alternative(part, known) for part in _arguments(body)])
        case "if":
            return _if_alternative(body, known)
        case "firstword":
            return _firstword_alternative(body, known)
        case "shell":
            return shell_tool(body.strip(), known)
        case "wildcard":
            return path_name(body, known)
        case _:
            return None


def _alternative(text: str, known: Assignments) -> str | None:
    """Return the tool name every value *text* can take ends in, or None."""
    text = text.strip()
    call = _call_body(text)
    if call is None:
        return path_name(text, known)
    return _call_alternative(*call, known)


def _read(name: str, value: str, known: Assignments) -> str:
    """Return the tool name a variable called *name* reads as, or its own value.

    Only a search (a call) is read, and only for a variable named for the tool
    it finds (`CARGO` for `cargo`): a plain path variable keeps its path, which
    a recipe may use as a path.

    Returns
    -------
    str
        The tool name, or *value* unchanged.
    """
    if _call_body(value.strip()) is None:
        return value
    tool = _alternative(value, known)
    return tool if tool is not None and tool == name.lower() else value


def read_tool_paths(values: Assignments) -> Assignments:
    """Return *values* with each tool-path variable replaced by its tool name.

    Returns
    -------
    Assignments
        The same assignments, where a variable named for a tool, whose value
        searches and whose every alternative ends in that tool's name, now
        holds the name. Other variables are unchanged.
    """
    resolved = {name: _read(name, value, values) for name, value in values.items()}
    return Assignments(resolved, values.assigned)


def _is_never_empty(text: str) -> bool:
    """Return whether a search value always yields at least one word."""
    call = _call_body(text.strip())
    if call is None:
        return True
    function, body = call
    parts = _arguments(body)
    match function:
        case "or":
            return any(_is_never_empty(part) for part in parts)
        case "if":
            return len(parts) == 3 and all(_is_never_empty(p) for p in parts[1:])
        case "firstword":
            return bool(words(body)) and _is_never_empty(words(body)[-1])
        case "shell":
            return "||" in body
        case _:
            return False


def read_search_names(values: cabc.Mapping[str, str]) -> Assignments:
    """Return *values* with every tool search read as its tool name, whatever its name.

    `read_tool_paths` reads only a variable named for its tool, because a recipe
    may use any other as a path. A target name is not a path: whichever file a
    search finds, the word Make reads is that file's name, which cannot be a
    special target such as `.ONESHELL` when it ends in the tool's own name. A
    caller must use this only for a word that is nothing but the reference,
    since a search that finds nothing leaves an empty word, which would join
    the text beside it.

    Returns
    -------
    Assignments
        The same assignments, where each value that searches for one tool now
        holds the tool's name.
    """
    known = Assignments(values, getattr(values, "assigned", ()))
    resolved = {}
    for name, value in known.items():
        tool = _alternative(value, known) if _call_body(value.strip()) else None
        resolved[name] = value if tool is None else tool
    return Assignments(resolved, known.assigned)
