"""Read the test and lint commands a Makefile and its includes run.

Every recipe line of every rule is read, not only those the `test` and `lint`
goals reach: CI calls targets by name, so a serial `test-foo` target costs
wall-clock time whether or not `make test` runs it.

Variables are resolved statically. `=`, `:=`, `::=` and `?=` set a value (`?=`
only when none is set yet), `+=` appends, and the value is expanded by the
shared Make expansion, so `$(PYTEST_XDIST_ARGS)` resolves to its `-n` flags. A
variable assigned under a Make condition, by `!=`, or in a `define` block has
no one value, so a reference to it stays unresolved and the command that holds
it is reported as such rather than guessed.

`include` and `-include` lines are followed when they name a file inside the
checkout; one that cannot be followed is a problem fact.
"""

from __future__ import annotations

import operator
import re
import typing as typ

from .interrogate_invocation import lex_segments
from .make_commands import blank_references
from .makefile_expansion import Assignments, expand_readings, joined
from .test_parallelism_commands import RUNS_TESTS, Config, Use, uses_in

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    from .makefile_facts import MakefileInspector, MakeutilReport, MakeVariable

MAX_INCLUDE_DEPTH: typ.Final = 4
_COMMENT: typ.Final = re.compile(r"(?<!\\)#.*$")
_INCLUDE: typ.Final = re.compile(r"^\s*-?(?:include|sinclude)\s+(?P<names>.+?)\s*$")


class _Source(typ.NamedTuple):
    """One parsed Makefile: its path, its report and the files it includes.

    Each child is paired with the line of the `include` that read it, so the
    variables can be folded in the order Make reads them.
    """

    path: str
    report: MakeutilReport
    children: tuple[tuple[int, _Source], ...] = ()


def _include_lines(
    checkout: pathlib.Path, path: str, report: MakeutilReport
) -> list[tuple[int, str]]:
    """Return the line number and text of each include of the file at *path*."""
    try:
        lines = (checkout / path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    found: list[tuple[int, str]] = []
    for include in report["includes"]:
        number = include.get("location", {}).get("start_line", 0)
        if 0 < number <= len(lines):
            found.append((number, lines[number - 1]))
    return found


def _included(
    checkout: pathlib.Path,
    path: str,
    report: MakeutilReport,
    problems: list[str],
) -> list[tuple[int, str, bool]]:
    """Return the line, name and optionality of each file *report* includes."""
    names: list[tuple[int, str, bool]] = []
    for number, text in _include_lines(checkout, path, report):
        matched = _INCLUDE.match(_COMMENT.sub("", text))
        if matched is None:
            problems.append(f"{path}: cannot read the include line {text.strip()!r}")
            continue
        is_optional = text.lstrip().startswith(("-", "s"))
        names.extend(
            (number, name, is_optional) for name in matched.group("names").split()
        )
    return names


def _load(
    checkout: pathlib.Path,
    root: pathlib.Path,
    inspect: MakefileInspector,
    path: str,
    problems: list[str],
    depth: int = 0,
) -> _Source:
    """Return the Makefile at *path* with every file it includes beneath it."""
    parsed = inspect(checkout / path).report
    children: list[tuple[int, _Source]] = []
    for number, name, is_optional in _included(checkout, path, parsed, problems):
        target = checkout / name
        if "$" in name or "*" in name or not _inside(root, target):
            problems.append(f"{path}: cannot follow `include {name}`")
            continue
        if not target.is_file():
            if not is_optional:
                problems.append(f"{path}: `include {name}` names no file")
            continue
        if depth >= MAX_INCLUDE_DEPTH:
            problems.append(
                f"{path}: `include {name}` is past the depth limit of "
                f"{MAX_INCLUDE_DEPTH}, so its commands are not read"
            )
            continue
        relative = target.relative_to(checkout).as_posix()
        child = _load(checkout, root, inspect, relative, problems, depth + 1)
        children.append((number, child))
    return _Source(path, parsed, tuple(children))


def _flatten(source: _Source) -> list[_Source]:
    """Return *source* and every file beneath it, parent first."""
    flat = [source]
    for _, child in source.children:
        flat.extend(_flatten(child))
    return flat


def _in_make_order(source: _Source) -> list[MakeVariable]:
    """Return every variable under *source* in the order Make reads them.

    An included file's assignments take effect at its `include` line, so a
    parent's later assignment overrides them and an earlier one does not.

    Returns
    -------
    list[MakeVariable]
        The variables, each file's at its own position.
    """
    entries: list[tuple[int, int, list[MakeVariable]]] = []
    for variable in source.report["variables"]:
        line = variable.get("location", {}).get("start_line", 0)
        entries.append((line, 1, [variable]))
    entries.extend(
        (number, 0, _in_make_order(child)) for number, child in source.children
    )
    entries.sort(key=operator.itemgetter(slice(2)))
    return [variable for _, _, group in entries for variable in group]


def _inside(root: pathlib.Path, target: pathlib.Path) -> bool:
    """Return whether *target* resolves inside the checkout."""
    try:
        target.resolve().relative_to(root)
    except (OSError, ValueError):
        return False
    return True


def _is_conditional(variable: MakeVariable) -> bool:
    """Return whether Make state decides whether *variable* is assigned."""
    conditions = variable.get("conditions", [])
    return bool(conditions) or bool(variable.get("define_block", False))


def resolve_variables(variables: cabc.Iterable[MakeVariable]) -> Assignments:
    """Fold the assignments, in the order given, into one value per variable.

    Returns
    -------
    Assignments
        The statically known values, remembering every name assigned.
    """
    values: dict[str, str] = {}
    unknown: set[str] = set()
    assigned: list[str] = []
    for variable in variables:
        name = str(variable.get("name", ""))
        assigned.append(name)
        operator = str(variable.get("operator", "="))
        raw = joined(str(variable.get("raw_value", ""))).replace("\\#", "#")
        if _is_conditional(variable) or operator == "!=":
            unknown.add(name)
        elif operator == "?=":
            values.setdefault(name, raw)
        elif operator == "+=":
            values[name] = f"{values[name]} {raw}".strip() if name in values else raw
        else:
            values[name] = raw
    for name in unknown:
        values.pop(name, None)
    return Assignments(values, assigned)


def _target_uses(
    path: str,
    report: MakeutilReport,
    values: Assignments,
    config: Config,
    problems: list[str],
) -> list[Use]:
    """Return the uses in every recipe line of one parsed file."""
    found: list[Use] = []
    for rule in report["rules"]:
        for recipe in rule["recipes"]:
            line = recipe["location"]["start_line"]
            for target in rule["targets"]:
                found.extend(
                    _line_uses(
                        recipe["text"],
                        f"{path}:{target}",
                        f"{path}:{line}",
                        values,
                        config,
                        problems,
                    )
                )
    return found


def _line_uses(
    text: str,
    site: str,
    source: str,
    values: Assignments,
    config: Config,
    problems: list[str],
) -> list[Use]:
    """Return the uses in one recipe line, in each reading its variables allow."""
    found: list[Use] = []
    for reading in expand_readings(text, values):
        segments = lex_segments(blank_references(joined(reading.text)))
        if segments is None:
            message = f"{source}: cannot read the recipe line {text.strip()!r}"
            if RUNS_TESTS.search(text) and message not in problems:
                problems.append(message)
            continue
        found.extend(uses_in(segments, site=site, source=source, config=config))
    return found


def makefile_uses(
    checkout: pathlib.Path,
    root: pathlib.Path,
    inspect: MakefileInspector,
    config: Config,
    problems: list[str],
) -> list[Use]:
    """Return the test and lint commands the root Makefile and its includes run.

    Returns
    -------
    list[Use]
        One entry per recognised command, deduplicated.
    """
    tree = _load(checkout, root, inspect, "Makefile", problems)
    values = resolve_variables(_in_make_order(tree))
    found: list[Use] = []
    for source in _flatten(tree):
        found.extend(_target_uses(source.path, source.report, values, config, problems))
    return distinct(found)


def distinct(uses: list[Use]) -> list[Use]:
    """Drop repeats of one use, keeping the first of each.

    Returns
    -------
    list[Use]
        The uses without duplicates, in their original order.
    """
    seen: set[tuple[str, ...]] = set()
    kept: list[Use] = []
    for use in uses:
        key = (use["kind"], use["site"], use["source"], use["command"], use["state"])
        if key not in seen:
            seen.add(key)
            kept.append(use)
    return kept
