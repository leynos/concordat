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
import itertools
import operator
import re
import typing as typ

from .nested_cargo_preparation import owning_crate
from .nested_cargo_source import brace_pairs
from .nested_cargo_spawn import TEST_PATH
from .rust_source import blank_comments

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
_SUBCOMMAND: typ.Final = r'"(?:build|check|test|clippy|nextest)"'
_COMPILE_ARGUMENT: typ.Final = re.compile(
    rf"\.args?\(\s*(?:&?\s*\[\s*)?{_SUBCOMMAND}"
    rf"|(?<![\w\])])\[\s*{_SUBCOMMAND}\s*[,\]]"
)
# A command, with its program when that is written as a literal.
_COMMAND: typ.Final = re.compile(r'Command::new\(\s*(?:"(?P<program>[^"]*)"\s*\))?')
# Programs known not to build. Any other may: a CLI can run Cargo itself.
_NEVER_BUILDS: typ.Final = frozenset({
    "cat",
    "echo",
    "false",
    "git",
    "ls",
    "printf",
    "sleep",
    "true",
})
# A command built for a named program other than Cargo.
_OTHER_PROGRAM: typ.Final = re.compile(r'Command::new\(\s*"(?!cargo")[^"]*"')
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
    """One function with a body: its name, first line and test marker.

    `code` is the body with comments blanked; `masked` also blanks literals.
    """

    name: str
    line: int
    code: str
    masked: str
    is_test: bool


def _functions(source: RustSource) -> list[_Function]:
    """Return every function with a body, cut from the source by line.

    Returns
    -------
    list[_Function]
        The functions in source order.
    """
    masked = source.masked
    code_lines = blank_comments(source.text).split("\n")
    masked_lines = masked.split("\n")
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
                "\n".join(code_lines[first : last + 1]),
                "\n".join(masked_lines[first : last + 1]),
                _TEST_ATTRIBUTE.search(masked, boundary + 1, match.start()) is not None,
            )
        )
    return found


def _calls_gate(masked: str, gates: Gates) -> bool:
    """Report whether masked text calls a gate; defining one is not a call."""
    return any(
        match["keyword"] is None
        for gate in gates.functions
        for match in re.finditer(
            rf"(?<!\w)(?P<keyword>fn\s+)?{re.escape(gate)}\s*\(", masked
        )
    )


def _is_preparation_test(function: _Function, gates: Gates) -> bool:
    """Report whether *function* is a configured preparation test."""
    return function.is_test and any(
        pattern.search(function.name) for pattern in gates.tests
    )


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


def _may_build(code: str) -> bool:
    """Report whether any command in *code* could compile something."""
    programs = [match["program"] for match in _COMMAND.finditer(code)]
    return not programs or any(
        program is None or program.rsplit("/", 1)[-1] not in _NEVER_BUILDS
        for program in programs
    )


def _runs_a_builder(code: str) -> bool:
    """Report whether *code* runs a child process that may build.

    `cargo metadata` builds nothing, a re-run of the test binary is not a
    build tool, and neither is a literal program known not to build. Any
    other program, a computed one or a command built elsewhere may be one.

    Returns
    -------
    bool
        True when the body runs such a child.
    """
    return (
        _RUNS_CHILD.search(code) is not None
        and '"metadata"' not in code
        and "current_exe" not in code
        and _may_build(code)
    )


def _leaves_the_folder(reached: cabc.Sequence[_Function], gates: Gates) -> bool:
    """Report whether these functions build elsewhere without asking a gate."""
    return (
        any(_TARGET_REMOVED.search(function.code) for function in reached)
        and any(_runs_a_builder(function.code) for function in reached)
        and not _calls_gate("\n".join(function.masked for function in reached), gates)
    )


def _detached_in(source: RustSource, gates: Gates) -> list[DetachedFact]:
    """Return the tests of one source that leave the prepared folder."""
    functions = {function.name: function for function in _functions(source)}
    masked = {name: function.masked for name, function in functions.items()}
    return [
        {
            "path": source.relative.as_posix(),
            "line": test.line,
            "test": test.name,
        }
        for test in functions.values()
        if test.is_test
        and not _is_preparation_test(test, gates)
        and _leaves_the_folder(
            [functions[name] for name in _reached(test.name, masked)], gates
        )
    ]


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


def _is_preparation(path: str) -> bool:
    """Report whether a source is a preparation module of its test target."""
    return "preparation" in path.split("tests/", 1)[-1]


def _declares_preparation(member: RustSource, gates: Gates) -> bool:
    """Report whether a source declares a preparation test or calls a gate."""
    return _calls_gate(member.masked, gates) or any(
        _is_preparation_test(function, gates) for function in _functions(member)
    )


def _is_warmed(
    members: cabc.Sequence[RustSource], code: cabc.Mapping[str, str], gates: Gates
) -> bool:
    """Report whether the target's preparation accounts for its compiles.

    A target that declares a preparation gate or test, and does nothing that
    makes Cargo compile again, finds its build ready when the limit starts.

    Returns
    -------
    bool
        True when the compile is declared to be warm.
    """
    return any(_declares_preparation(member, gates) for member in members) and not any(
        _FORCES_REBUILD.search(text)
        for path, text in code.items()
        if not _is_preparation(path)
    )


def _compiles(code: str) -> bool:
    """Report whether *code* passes a compiling subcommand to Cargo.

    An argument of a command built in the same statement for another program
    is that program's, not Cargo's.

    Returns
    -------
    bool
        True when such an argument is present.
    """
    return any(
        _OTHER_PROGRAM.search(
            code,
            max(code.rfind(";", 0, match.start()), code.rfind("{", 0, match.start()))
            + 1,
            match.start(),
        )
        is None
        for match in _COMPILE_ARGUMENT.finditer(code)
    )


def _compiling_source(code: cabc.Mapping[str, str]) -> str | None:
    """Return the source that compiles, when the target also runs Cargo."""
    if not any(_CARGO_COMMAND.search(text) for text in code.values()):
        return None
    return next((path for path, text in code.items() if _compiles(text)), None)


def _fixed_limits(
    code: cabc.Mapping[str, str], compiles_in: str
) -> cabc.Iterator[BoundedFact]:
    """Return the fixed limits of a target's sources outside preparation."""
    lines = (
        (path, number, line)
        for path, text in code.items()
        if not _is_preparation(path)
        for number, line in enumerate(text.split("\n"), 1)
    )
    return (
        {"path": path, "line": number, "compiles_in": compiles_in}
        for path, number, line in lines
        if _FIXED_LIMIT.search(line) and "PREPARATION" not in line
    )


def _target_limits(
    members: cabc.Sequence[RustSource], gates: Gates
) -> cabc.Iterator[BoundedFact]:
    """Yield the limits of one test target that may count a cold compile."""
    code = {
        member.relative.as_posix(): blank_comments(member.text) for member in members
    }
    compiles_in = _compiling_source(code)
    if compiles_in is not None and not _is_warmed(members, code, gates):
        yield from _fixed_limits(code, compiles_in)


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
    limits = (_target_limits(members, gates) for members in groups.values())
    return sorted(
        itertools.chain.from_iterable(limits),
        key=operator.itemgetter("path", "line"),
    )
