"""Resolve Makefile selectors: a variable assignment or a recipe command.

A canonical version is often copied into a Makefile, either as an assignment
that other recipes expand or as a tool word in a command such as
`maturin==1.13.3`. The reader reports the value and the line it came from, and
leaves a value it cannot expand unresolved rather than assuming a match.
"""

from __future__ import annotations

import re
import typing as typ

from .dependency_family_contract import text
from .dependency_family_selector_facts import (
    AMBIGUOUS,
    MISSING,
    RESOLVED,
    UNRESOLVED,
    Selector,
    first_version,
    selector_base,
    single_value,
)
from .interrogate_invocation import lex_segments
from .make_commands import blank_references, command_start, executes_segment
from .makefile_expansion import expand, shown, single_assignments
from .makefile_facts import MakefileFacts, inspect_makefile

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    from .makefile_expansion import Assignments

_TOOL_VERSION: typ.Final = re.compile(
    r"^(?P<tool>[A-Za-z0-9][A-Za-z0-9._-]*)(?:==|@)(?P<version>[^\s]+)$"
)


def _makefile_facts(
    checkout: pathlib.Path, path: str
) -> tuple[MakefileFacts | None, str | None]:
    """Return a Makefile's facts, or why they could not be read.

    The reason names only the path the selector gave, never the absolute
    checkout path, so a fact recorded from a scratch directory carries no
    machine-specific location into the envelope.

    Returns
    -------
    tuple[MakefileFacts | None, str | None]
        The facts, or None and the reason the file could not be read.
    """
    try:
        return inspect_makefile(checkout / path), None
    except Exception as error:  # noqa: BLE001 - a selector fact, not a crash
        detail = str(error).replace(str(checkout), ".").replace(f"{checkout}/", "")
        return None, f"{path} cannot be read: {detail}"


def makefile_variable(checkout: pathlib.Path, table: dict[str, object]) -> Selector:
    """Resolve a variable assignment to its expanded value."""
    path = text(table.get("path")) or "Makefile"
    variable = text(table.get("variable"))
    selector = selector_base("makefile-variable", path)
    if variable is None:
        return {**selector, "reason": "the selector names no variable"}
    facts, error = _makefile_facts(checkout, path)
    if facts is None:
        return {**selector, "status": UNRESOLVED, "reason": error}
    values = single_assignments(facts.report["variables"])
    if variable not in values:
        return {**selector, **_missing_assignment(facts, path, variable)}
    raw = values[variable]
    expansion = expand(raw, values)
    return {
        **selector,
        "status": RESOLVED if expansion.is_resolved else UNRESOLVED,
        "raw": raw,
        "expanded": expansion.text,
        "value": first_version(expansion.text),
        "reason": None if expansion.is_resolved else "the value did not expand",
    }


def _missing_assignment(
    facts: MakefileFacts, path: str, variable: str
) -> dict[str, object]:
    """Return the status and reason for a variable with no single assignment."""
    assigned = any(item.get("name") == variable for item in facts.report["variables"])
    return {
        "status": AMBIGUOUS if assigned else MISSING,
        "reason": (
            f"{variable} has no single unconditional assignment"
            if assigned
            else f"{path} does not assign {variable}"
        ),
    }


class RecipeQuery(typ.NamedTuple):
    """The Makefile, tool and target one recipe selector asks about."""

    path: str
    tool: str
    target: str | None
    values: Assignments


def _rule_selected(rule: dict[str, object], target: str | None) -> bool:
    """Return whether *rule* is the one the selector names, if any."""
    targets = typ.cast("list[str]", rule["targets"])
    return target is None or target in targets


def _segment_versions(
    segments: cabc.Iterable[list[str]], tool: str, where: str
) -> list[tuple[str, str]]:
    """Return the versions *tool* is given in one recipe's shell segments.

    Only a segment that runs its words counts. A diagnostic such as
    `echo maturin==1.13.3` names the pin without installing it, so reading it
    as the project's tool version would report a pin the build never uses.

    Returns
    -------
    list[tuple[str, str]]
        Each version and the recipe line that runs it.
    """
    found: list[tuple[str, str]] = []
    for words in segments:
        if not executes_segment(words):
            continue
        for word in words[command_start(words) :]:
            match = _TOOL_VERSION.match(word)
            if match is not None and match.group("tool") == tool:
                found.append((match.group("version"), where))
    return found


def _recipe_values(
    recipe: dict[str, object], query: RecipeQuery
) -> tuple[list[tuple[str, str]], bool]:
    """Return one recipe's occurrences and whether it failed to expand."""
    expansion = expand(str(recipe["text"]), query.values)
    line = shown(blank_references(expansion.text))
    location = typ.cast("dict[str, object]", recipe["location"])
    where = f"{query.path}:{location['start_line']}"
    found = _segment_versions(lex_segments(line) or [], query.tool, where)
    return found, not expansion.is_resolved


def recipe_occurrences(
    facts: MakefileFacts, query: RecipeQuery
) -> tuple[list[tuple[str, str]], bool]:
    """Return the tool's version occurrences and whether one failed to expand."""
    occurrences: list[tuple[str, str]] = []
    unresolved = False
    rules = typ.cast("list[dict[str, object]]", facts.report["rules"])
    for rule in rules:
        if not _rule_selected(rule, query.target):
            continue
        recipes = typ.cast("list[dict[str, object]]", rule["recipes"])
        for recipe in recipes:
            found, failed = _recipe_values(recipe, query)
            occurrences.extend(found)
            unresolved = unresolved or failed
    return occurrences, unresolved


def makefile_recipe(checkout: pathlib.Path, table: dict[str, object]) -> Selector:
    """Resolve a tool's version as a recipe command states it."""
    path = text(table.get("path")) or "Makefile"
    tool = text(table.get("tool"))
    selector = selector_base("makefile-recipe", path)
    if tool is None:
        return {**selector, "reason": "the selector names no tool"}
    facts, error = _makefile_facts(checkout, path)
    if facts is None:
        return {**selector, "status": UNRESOLVED, "reason": error}
    query = RecipeQuery(
        path,
        tool,
        text(table.get("target")),
        single_assignments(facts.report["variables"]),
    )
    occurrences, unresolved = recipe_occurrences(facts, query)
    resolved = single_value(selector, occurrences)
    if unresolved and resolved["status"] == RESOLVED:
        return {
            **resolved,
            "status": UNRESOLVED,
            "reason": "a recipe value did not expand",
        }
    return resolved
