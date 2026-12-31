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
from .makefile_expansion import Assignments, expand, expand_readings, joined
from .test_parallelism_commands import RUNS_TESTS, Config, Use, Where, uses_in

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


class Reader(typ.NamedTuple):
    """What reading a checkout's Makefiles needs: where, how, and the problem log."""

    checkout: pathlib.Path
    root: pathlib.Path
    inspect: MakefileInspector
    problems: list[str]


class _Include(typ.NamedTuple):
    """One include directive: its line, the file it names, and if optional."""

    line: int
    name: str
    is_optional: bool


def _included(reader: Reader, path: str, report: MakeutilReport) -> list[_Include]:
    """Return each file *report* includes."""
    names: list[_Include] = []
    for number, text in _include_lines(reader.checkout, path, report):
        matched = _INCLUDE.match(_COMMENT.sub("", text))
        if matched is None:
            reader.problems.append(
                f"{path}: cannot read the include line {text.strip()!r}"
            )
            continue
        is_optional = text.lstrip().startswith(("-", "s"))
        names.extend(
            _Include(number, name, is_optional)
            for name in matched.group("names").split()
        )
    return names


def _unfollowable(reader: Reader, name: str, target: pathlib.Path) -> bool:
    """Return whether the include of *name* cannot be followed statically."""
    has_wildcard = "$" in name or "*" in name
    return has_wildcard or not _inside(reader.root, target)


def _target_of(reader: Reader, path: str, include: _Include) -> pathlib.Path | None:
    """Return the file *include* names, or ``None`` after recording why not."""
    target = reader.checkout / include.name
    if _unfollowable(reader, include.name, target):
        reader.problems.append(f"{path}: cannot follow `include {include.name}`")
    elif target.is_file():
        return target
    elif not include.is_optional:
        reader.problems.append(f"{path}: `include {include.name}` names no file")
    return None


def _child(
    reader: Reader, path: str, include: _Include, depth: int
) -> tuple[int, _Source] | None:
    """Return the included file as a source beneath *path*, if it can be read."""
    target = _target_of(reader, path, include)
    if target is None:
        return None
    if depth >= MAX_INCLUDE_DEPTH:
        reader.problems.append(
            f"{path}: `include {include.name}` is past the depth limit of "
            f"{MAX_INCLUDE_DEPTH}, so its commands are not read"
        )
        return None
    relative = target.relative_to(reader.checkout).as_posix()
    return include.line, _load(reader, relative, depth + 1)


def _load(reader: Reader, path: str, depth: int = 0) -> _Source:
    """Return the Makefile at *path* with every file it includes beneath it."""
    parsed = reader.inspect(reader.checkout / path).report
    found = (
        _child(reader, path, include, depth)
        for include in _included(reader, path, parsed)
    )
    return _Source(path, parsed, tuple(child for child in found if child is not None))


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


def _assign_immediate(
    values: dict[str, str], unknown: set[str], name: str, raw: str
) -> None:
    """Freeze the value before any following assignment can affect it."""
    known = {key: value for key, value in values.items() if key not in unknown}
    frozen = expand(raw, known)
    if frozen.is_resolved:
        values[name] = frozen.text
        unknown.discard(name)
    else:
        unknown.add(name)


def _assign(values: dict[str, str], unknown: set[str], variable: MakeVariable) -> None:
    """Fold one assignment into *values*, or mark its name as having no value."""
    name = str(variable.get("name", ""))
    operator_ = str(variable.get("operator", "="))
    raw = joined(str(variable.get("raw_value", ""))).replace("\\#", "#")
    if _is_conditional(variable) or operator_ == "!=":
        unknown.add(name)
    elif operator_ in {":=", "::="}:
        _assign_immediate(values, unknown, name, raw)
    elif operator_ == "?=":
        values.setdefault(name, raw)
    elif operator_ == "+=":
        values[name] = f"{values[name]} {raw}".strip() if name in values else raw
    else:
        values[name] = raw
        unknown.discard(name)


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
        assigned.append(str(variable.get("name", "")))
        _assign(values, unknown, variable)
    for name in unknown:
        values.pop(name, None)
    return Assignments(values, assigned)


class _Reading(typ.NamedTuple):
    """What turns a recipe line into uses: variable values, tool config, problems."""

    values: Assignments
    config: Config
    problems: list[str]


def _line_uses(text: str, where: Where, reading: _Reading) -> list[Use]:
    """Return the uses in one recipe line, in each reading its variables allow."""
    found: list[Use] = []
    # makeutil omits the final newline on a continuation into a blank line.
    if text.endswith((" \\", "\t\\")):
        text = text[:-1]
    for expanded in expand_readings(text, reading.values):
        segments = lex_segments(
            blank_references(joined(expanded.text)), paired_quotes=True
        )
        if segments is None:
            message = f"{where.source}: cannot read the recipe line {text.strip()!r}"
            if RUNS_TESTS.search(text) and message not in reading.problems:
                reading.problems.append(message)
            continue
        found.extend(uses_in(segments, where, reading.config))
    return found


def _target_uses(source: _Source, reading: _Reading) -> list[Use]:
    """Return the uses in every recipe line of one parsed file."""
    found: list[Use] = []
    for rule in source.report["rules"]:
        for recipe in rule["recipes"]:
            line = recipe["location"]["start_line"]
            for target in rule["targets"]:
                where = Where(f"{source.path}:{target}", f"{source.path}:{line}")
                found.extend(_line_uses(recipe["text"], where, reading))
    return found


def makefile_uses(reader: Reader, config: Config) -> list[Use]:
    """Return the test and lint commands the root Makefile and its includes run.

    Returns
    -------
    list[Use]
        One entry per recognised command, deduplicated.
    """
    tree = _load(reader, "Makefile")
    values = resolve_variables(_in_make_order(tree))
    reading = _Reading(values, config, reader.problems)
    return distinct([
        use for source in _flatten(tree) for use in _target_uses(source, reading)
    ])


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
