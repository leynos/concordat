"""Find timed tests that compile although the crate declares its preparation.

A crate can prepare its nested builds and still pay for one inside a timed test
in two ways this module reads:

- a test takes `CARGO_TARGET_DIR` away from a child process and never asks the
  gate whether the folder the child then builds into was prepared (NC-010,
  leynos/rstest-bdd issue 1072);
- a test source runs a compiling `cargo` command under its own fixed wall-clock
  limit, which also counts the wait for a compile slot (NC-015, issue 1087).

Both are text readers: they report the shape, and the policy decides how much
certainty it carries.
"""

from __future__ import annotations

import dataclasses
import operator
import re
import typing as typ

from .nested_cargo_preparation import owning_crate
from .nested_cargo_source import brace_pairs
from .nested_cargo_spawn import TEST_PATH

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .nested_cargo_gates import Gates
    from .nested_cargo_source import RustSource

_FUNCTION: typ.Final = re.compile(r"\bfn\s+(?P<name>[A-Za-z_]\w*)")
_TEST_ATTRIBUTE: typ.Final = re.compile(
    r"#\[\s*(?:\w+::)*(?:test|rstest|test_case|scenario)\b"
)
_TARGET_REMOVED: typ.Final = re.compile(
    r'(?:env_remove|remove_var)\s*\(\s*"CARGO_TARGET_DIR"'
    r'|!=\s*(?:OsStr::new\()?"CARGO_TARGET_DIR"'
    r"|\b\w*without_target_dir\w*\s*\("
)
_RUNS_CHILD: typ.Final = re.compile(r"\.\s*(?:output|status|spawn)\s*\(\s*\)")
_COMPILE_ARGUMENT: typ.Final = re.compile(
    r'\.args?\(\s*(?:\[\s*)?"(?:build|check|test|clippy|nextest)"'
    r'|\["(?:build|check|test)",'
)
_CARGO_COMMAND: typ.Final = re.compile(
    r'Command::new\(\s*(?:"cargo"|env!\("CARGO"\)|cargo\w*\b)'
    r'|\bcargo_command\s*\(|var(?:_os)?\("CARGO"\)'
)
_FIXED_LIMIT: typ.Final = re.compile(
    r"\b(?:\w*TIMEOUT\w*\s*:\s*(?:std::time::)?Duration\s*="
    r"|wait_timeout\s*\(\s*(?:std::time::)?Duration::from_"
    r"|\.timeout\(\s*(?:std::time::)?Duration::from_)"
)
# Evidence that a test makes Cargo compile again whatever preparation built:
# it moves a source time forward, cleans, or builds into a fresh directory.
_FORCES_REBUILD: typ.Final = re.compile(
    r'\bset_(?:modified|times|file_mtime)\s*\(|"clean"|\btempdir_in\s*\('
)
_TEST_GROUP: typ.Final = re.compile(r"(?P<group>.*?(?:^|/)tests/[^/]+?)(?:\.rs$|/)")


class DetachedFact(typ.TypedDict):
    """Store one test that leaves the prepared build folder without the gate."""

    path: str
    line: int
    test: str


class BoundedFact(typ.TypedDict):
    """Store one fixed limit on a test source that compiles."""

    path: str
    line: int
    compiles_in: str


@dataclasses.dataclass(frozen=True, slots=True)
class _Function:
    """One function with a body: its name, first line, text and test marker."""

    name: str
    line: int
    body: str
    is_test: bool


def _functions(source: RustSource) -> list[_Function]:
    """Return every function with a body, cut from the source by line.

    Masking keeps line breaks but not offsets within a line, so bodies are
    taken from the text as whole lines.

    Returns
    -------
    list[_Function]
        The functions in source order.
    """
    masked = source.masked
    lines = source.text.split("\n")
    pairs = sorted(brace_pairs(masked))
    found: list[_Function] = []
    for match in _FUNCTION.finditer(masked):
        block = next((pair for pair in pairs if pair[0] >= match.end()), None)
        if block is None or ";" in masked[match.end() : block[0]]:
            continue
        first = masked.count("\n", 0, match.start())
        last = masked.count("\n", 0, block[1])
        boundary = max(
            masked.rfind("}", 0, match.start()), masked.rfind(";", 0, match.start())
        )
        found.append(
            _Function(
                match["name"],
                first + 1,
                "\n".join(lines[first : last + 1]),
                _TEST_ATTRIBUTE.search(masked, boundary + 1, match.start()) is not None,
            )
        )
    return found


def _reached(start: str, bodies: cabc.Mapping[str, str]) -> set[str]:
    """Return *start* and every function of the same file it calls, transitively."""
    seen: set[str] = set()
    pending = [start]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(
            name
            for name in bodies
            if name not in seen
            and re.search(rf"\b{re.escape(name)}\s*\(", bodies[current])
        )
    return seen


def _runs_a_builder(body: str) -> bool:
    """Report whether *body* runs a child process that may build.

    `cargo metadata` builds nothing, and a re-run of the test binary is not a
    build tool.

    Returns
    -------
    bool
        True when the body runs such a child.
    """
    return (
        _RUNS_CHILD.search(body) is not None
        and '"metadata"' not in body
        and "current_exe" not in body
    )


def _detached_in(source: RustSource, gates: Gates) -> list[DetachedFact]:
    """Return the tests of one source that leave the prepared folder."""
    functions = _functions(source)
    bodies = {function.name: function.body for function in functions}
    found: list[DetachedFact] = []
    for function in functions:
        if not function.is_test or any(
            pattern.search(function.name) for pattern in gates.tests
        ):
            continue
        reached = [bodies[name] for name in _reached(function.name, bodies)]
        closure = "\n".join(reached)
        if (
            _TARGET_REMOVED.search(closure)
            and any(_runs_a_builder(body) for body in reached)
            and not any(
                re.search(rf"\b{re.escape(gate)}\s*\(", closure)
                for gate in gates.functions
            )
        ):
            found.append({
                "path": source.relative.as_posix(),
                "line": function.line,
                "test": function.name,
            })
    return found


def detached_tests(
    sources: cabc.Sequence[RustSource],
    gates: Gates,
    crates: cabc.Mapping[str, str | None],
    declaring: cabc.Container[str],
) -> list[DetachedFact]:
    """Return the tests that leave the prepared folder, in declaring crates.

    Parameters
    ----------
    sources:
        The decoded Rust sources.
    gates:
        The configured gate and preparation-test names.
    crates:
        The crate directories of the checkout.
    declaring:
        The crate directories that declare a preparation gate or test.

    Returns
    -------
    list[DetachedFact]
        One fact per such test.
    """
    return [
        fact
        for source in sources
        if TEST_PATH.search(source.relative.as_posix())
        and owning_crate(source.relative.as_posix(), crates) in declaring
        for fact in _detached_in(source, gates)
    ]


def _group(path: str) -> str:
    """Return the test target a source belongs to, as far as its path says."""
    match = _TEST_GROUP.match(path)
    return match["group"] if match else path


def _is_warmed(members: cabc.Sequence[RustSource], gates: Gates) -> bool:
    """Report whether the target's preparation accounts for its compiles.

    A target that declares a preparation gate or test, and does nothing that
    makes Cargo compile again, finds its build ready when the limit starts.

    Returns
    -------
    bool
        True when the compile is declared to be warm.
    """
    declares = any(
        any(
            function.is_test
            and any(pattern.search(function.name) for pattern in gates.tests)
            for function in _functions(member)
        )
        or any(
            re.search(rf"\b{re.escape(gate)}\s*\(", member.masked)
            for gate in gates.functions
        )
        for member in members
    )
    return declares and not any(
        _FORCES_REBUILD.search(member.text)
        for member in members
        if "preparation" not in member.relative.as_posix()
    )


def bounded_compiles(
    sources: cabc.Sequence[RustSource], gates: Gates
) -> list[BoundedFact]:
    """Return the fixed limits of test targets that run a compiling command.

    The command and the limit often sit in different modules of one test
    target, so they are matched per target. A preparation module or constant
    is where a long compile belongs, and is left out, as is a target whose
    preparation leaves the compile warm.

    Returns
    -------
    list[BoundedFact]
        One fact per fixed limit, in path and line order.
    """
    groups: dict[str, list[RustSource]] = {}
    for source in sources:
        path = source.relative.as_posix()
        if TEST_PATH.search(path):
            groups.setdefault(_group(path), []).append(source)
    found: list[BoundedFact] = []
    for members in groups.values():
        if _is_warmed(members, gates) or not any(
            _CARGO_COMMAND.search(member.text) for member in members
        ):
            continue
        compiles_in = next(
            (
                member.relative.as_posix()
                for member in members
                if _COMPILE_ARGUMENT.search(member.text)
            ),
            None,
        )
        if compiles_in is None:
            continue
        for member in members:
            path = member.relative.as_posix()
            if "preparation" in path:
                continue
            found.extend(
                {"path": path, "line": number, "compiles_in": compiles_in}
                for number, line in enumerate(member.text.split("\n"), 1)
                if _FIXED_LIMIT.search(line) and "PREPARATION" not in line
            )
    return sorted(found, key=operator.itemgetter("path", "line"))
