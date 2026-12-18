"""Find the Rust tests that spawn `cargo` or `rustc`, conservatively.

The nextest configuration rule (NC-004, NC-005) asks whether tests that start a
compiler are bounded. To ask it of the right repositories, this module scans
Rust test sources for a child process that compiles. The scan is textual and
deliberately narrow, because a false positive here would demand configuration
from a repository that needs none.

- Only test sources count: a file under a test directory (`tests/`,
  `test_support/`, `testing/`, `ui/`, or named `*_test(s).rs`), or the text of
  another `.rs` file inside an item marked `#[cfg(test)]`, for that item's
  braces only. The item's first `{` or `;` is read at bracket depth zero, so a
  `;` inside a signature (`[u8; 4]`, a parenthesised type) does not end it
  early. `build.rs` and `xtask` are not tests.
- A `cargo` spawn counts only with a compiling subcommand in the arguments of
  that same command (`build`, `check`, `test`, `run`, `package`, ...);
  arguments are read with comments blanked and literal contents kept, so a
  flag in a comment is not an argument while a `//` inside a string does not
  hide the rest of the line;
  `cargo metadata` or `cargo config` do no compilation. The arguments are read
  from the spawn to the next `Command::new` or the next function, and only up
  to the command's first launch, so a compiling argument elsewhere in the file
  (a production `cargo build`, say) or one added after the command has run
  does not turn a test's `cargo metadata` into compiler work. A `rustc` spawn
  counts unless one of its own arguments asks who the compiler is (`--version`,
  `-V`, `-vV`) or for a table that needs no compile (`--print` of `sysroot`,
  `cfg`, `target-list`, ...): those compile nothing. `--print=link-args` and
  `--print=native-static-libs` build the crate, so they still count. A flag
  added on only some paths, behind a `&&`/`||` short circuit or inside a block
  that may not run, does not make the command a probe. A command must reach a
  launch inside its read to count at all, for `cargo` and `rustc` alike: a
  command that is built and given words but never run starts no child process,
  and a launch beyond the read is declined rather than guessed at.
- A command bound to a name and handed to a helper is read against the
  helper's body, so
  `let mut command = Command::new(cargo); add_build(&mut command)` sees
  `add_build`'s `arg("build")`. The call may span lines. Only statements on
  the parameter that receives the command count, so another command built in
  the helper does not contribute; those statements are read at the call site,
  and the parameter's name is taken to be the caller's binding. A launch in
  the helper or the caller therefore ends the arguments in the order they run,
  and a version flag added through a renamed parameter still probes the
  caller's command. Each argument and launch is attributed to the receiver it
  is called on, so `other.arg("build")` and `command.env("P", other.output())`
  are not this command's. A helper read that stops inside a block is closed
  before it is spliced, so a block the helper leaves open cannot hide a later
  unconditional flag. The helper must be defined exactly once in the file and
  receive the command at a position whose parameter is a plain `name: Type`;
  a binding in the caller's function (its own parameters included, even a
  method's after its receiver) that shadows the helper's name, a call written
  as a path or method (`support::configure(..)`, however it is spaced around
  the separator), a reassignment of the parameter (`command = other`), a later
  declaration of its name inside the helper, or a loop pattern in the helper
  that rebinds the parameter (`for (target,) in [(other,)] { .. }`), declines
  the handoff rather than guessing; a `match` arm whose pattern binds the
  parameter's name (`Ok(target) => target.arg("build")`) declines it too, and
  an arm's binding holds through the whole arm expression, so a call after an
  earlier call has closed (`configure => noop() + configure(..)`) is still the
  bound value's rather than the free function's. The
  caller's binding is found in the masked source, so a comment between its `=`
  and the constructor is whitespace, as Rust treats it. A `CARGO` lookup passed
  to `Command::new(..)` is read as that constructor's argument, not as the
  start of a new window, so the chain's own `.arg` and `.status` are still
  read. Compiler work in a declined shape can be missed.
- Python tests that spawn `cargo` are outside the scan: pytest, not nextest,
  bounds them.
- A file must name `Command`, so `env!("CARGO")` read for a path alone is not a
  spawn.

A test binary is a top-level `tests/<stem>.rs`; its test functions are the
`fn` items of that file. Helpers under `src/` or `tests/support/` are judged
at repository level only.

This module decides which files spawn a compiler; what each command does with
its arguments is read in :mod:`concordat.rules.nested_cargo_arguments`.
"""

from __future__ import annotations

import os
import pathlib
import re
import typing as typ

from .nested_cargo_arguments import compiles, is_probe, launches
from .nested_cargo_handoffs import command_window
from .nested_cargo_shadows import file_index
from .nested_cargo_source import brace_pairs
from .nested_cargo_syntax import top_level_item
from .nested_cargo_window import RustFile
from .rust_source import mask_literals

TEST_PATH: typ.Final = re.compile(
    r"(^|/)(tests?|test_support|test-support|testing|ui)/|_tests?\.rs$"
)
SKIPPED_FILES: typ.Final = ("build.rs",)
SKIPPED_DIRECTORIES: typ.Final = frozenset({
    "node_modules",
    "target",
    "venv",
    "build",
    "dist",
    "vendor",
    "xtask",
})
# A `CARGO` lookup is a constructor argument rather than a spawn of its own, so
# the alternative that carries it inside `Command::new(` must match first: a
# window that starts at the lookup cannot resolve the chain's `.arg` and
# `.status` calls, and the compile would go unread.
CARGO_SPAWN: typ.Final = re.compile(
    r'Command::new\(\s*(?:"cargo"|&?cargo(?:_binary|_path|_exe)?\b|env!\("CARGO"\)'
    r'|(?:[A-Za-z_]\w*\s*::\s*)*env\s*::\s*var(?:_os)?\(\s*"CARGO"\s*\))'
    r"|env!\(\"CARGO\"\)|env\s*::\s*var(?:_os)?\(\s*\"CARGO\"\s*\)"
)
RUSTC_SPAWN: typ.Final = re.compile(
    r'Command::new\(\s*(?:"rustc"|&?\w*rustc\w*\b|env!\("RUSTC"\))'
)
CFG_TEST: typ.Final = re.compile(r"#\[cfg\(test\)\]")
BINARY: typ.Final = re.compile(r"(^|/)tests/([^/]+)\.rs$")
FUNCTION: typ.Final = re.compile(r"fn\s+(\w+)\s*\(")
MAX_BYTES: typ.Final = 1_048_576


class Spawner(typ.TypedDict):
    """Store one test source that spawns a compiler.

    Attributes
    ----------
    path:
        The file's path relative to the checkout, in POSIX form.
    kind:
        `rustc` for a direct compiler spawn, else `cargo`.
    binary:
        The test binary's name for a top-level `tests/<stem>.rs`, else None.
    test_functions:
        The `fn` names in the file, which a nextest filter may name.
    """

    path: str
    kind: str
    binary: str | None
    test_functions: list[str]


def _marked_block(
    masked: str, marker: re.Match[str], closers: dict[int, int]
) -> tuple[int, int] | None:
    """Return the braced block a `#[cfg(test)]` marker applies to, if it has one.

    The item's first `{` or `;` is read at bracket depth zero, so a `;` inside
    a signature (`fn marked(len: [u8; 4])`) does not end the item early. A
    marker on a semicolon-only item (`mod tests;`, `use ..;`) scopes nothing.

    Returns
    -------
    tuple[int, int] | None
        The block as `(start, end)`, or None for a marked item with no braces
        (`mod tests;`, `use ..;`) or with unbalanced ones.
    """
    item = top_level_item(masked, marker.end())
    if item is None or item[1] != "{":
        return None
    end = closers.get(item[0])
    return None if end is None else (marker.start(), end)


def _test_spans(masked: str, closers: dict[int, int]) -> list[tuple[int, int]]:
    """Return the offset ranges of the items marked `#[cfg(test)]`.

    A marked item is test code only for its own braces, so production code
    after a closed `mod tests { .. }` is not. The structure is read from the
    masked source (same offsets, comments and literal contents blanked), so a
    marker in a comment or a brace in a string moves nothing.

    Returns
    -------
    list[tuple[int, int]]
        Each marked block as `(start, end)`.
    """
    blocks = (
        _marked_block(masked, found, closers) for found in CFG_TEST.finditer(masked)
    )
    return [block for block in blocks if block is not None]


def _is_test_position(
    relative: str, spans: list[tuple[int, int]], position: int
) -> bool:
    """Report whether a match at *position* sits in test code."""
    if TEST_PATH.search(relative):
        return True
    return any(start <= position < end for start, end in spans)


class _Source(typ.NamedTuple):
    """One Rust file being scanned for a compiler spawn.

    Attributes
    ----------
    relative:
        The file's path relative to the checkout, in POSIX form.
    file:
        The file's text, mask, brace pairs and function index.
    """

    relative: str
    file: RustFile


def _live(masked: str, found: re.Match[str]) -> bool:
    """Report whether a spawn match names code rather than a comment or literal.

    A constructor's literal argument is blanked in the masked form, so the
    patterns are matched against the text as written. The text before that
    argument survives masking only where it is code, so a constructor written
    in a comment or inside a raw string is not a spawn. A pattern with no
    literal keeps its whole text, which is compared as it stands.

    Returns
    -------
    bool
        True when the match's code stands in the masked source too.
    """
    code = found.group().split('"', 1)[0]
    return masked.startswith(code, found.start())


def _spawning_matches(
    source: _Source, pattern: re.Pattern[str], spans: list[tuple[int, int]]
) -> typ.Iterator[re.Match[str]]:
    """Yield the pattern's matches that name live code in test position.

    Yields
    ------
    re.Match[str]
        Each match in source order that is not in a comment or literal and
        sits in a test file or a `#[cfg(test)]` block.
    """
    for found in pattern.finditer(source.file.text):
        if _live(source.file.masked, found) and _is_test_position(
            source.relative, spans, found.start()
        ):
            yield found


def _rustc_spawn(source: _Source, spans: list[tuple[int, int]]) -> bool:
    """Report whether the file spawns `rustc` for compiler work in test code.

    A command that never reaches a launch starts nothing, so its construction
    alone is not a spawn; a probe such as `--version` compiles nothing.

    Returns
    -------
    bool
        True when a live `rustc` spawn reaches a non-probe launch.
    """
    for match in _spawning_matches(source, RUSTC_SPAWN, spans):
        window = command_window(source.file, match.start())
        if launches(source.file.masked, match.start(), window) and not is_probe(
            source.file.masked, match.start(), window
        ):
            return True
    return False


def _cargo_spawn(source: _Source, spans: list[tuple[int, int]]) -> bool:
    """Report whether the file spawns `cargo` for compiler work in test code.

    Returns
    -------
    bool
        True when a live `cargo` spawn compiles.
    """
    return any(
        compiles(source.file, match.start())
        for match in _spawning_matches(source, CARGO_SPAWN, spans)
    )


def _spawn_kind(
    relative: str, text: str, masked: str, closers: dict[int, int]
) -> str | None:
    """Return `rustc` or `cargo` if the file spawns a compiler in test code.

    A command that never reaches a launch starts nothing, so its construction
    alone is not a spawn: its arguments are no evidence of compiler work, and
    guessing that the child process starts somewhere the read cannot see would
    demand configuration a test may not need.

    Returns
    -------
    str | None
        `rustc` or `cargo` when the file spawns that compiler in test code,
        else None.
    """
    if "Command" not in text:
        return None
    source = _Source(relative, RustFile(text, masked, closers, file_index(masked)))
    spans = _test_spans(masked, closers)
    if _rustc_spawn(source, spans):
        return "rustc"
    return "cargo" if _cargo_spawn(source, spans) else None


def _binary_name(relative: str) -> str | None:
    """Return the test binary a top-level `tests/<stem>.rs` builds, else None.

    `main.rs` and `mod.rs` under `tests/` are modules of other binaries as often
    as binaries, so they are judged at repository level.

    Returns
    -------
    str | None
        The binary's name, or None when the file is not a named test binary.
    """
    match = BINARY.search(relative)
    if match is None or match.group(2) in {"main", "mod"}:
        return None
    return match.group(2)


def _record_problem(problems: list[str], message: str) -> None:
    """Record *message* once, even when two directories fail alike."""
    if message not in problems:
        problems.append(message)


def _rust_files(checkout: pathlib.Path, problems: list[str]) -> list[pathlib.Path]:
    """Return every `.rs` file below the checkout, skipping non-source trees."""

    def unreadable(error: OSError) -> None:
        """Record an unreadable directory as a problem, once per message."""
        _record_problem(
            problems,
            f"cannot scan {error.filename} for Rust tests: {error.strerror}",
        )

    found: list[pathlib.Path] = []
    for directory, subdirectories, files in os.walk(checkout, onerror=unreadable):
        _prune_directories(subdirectories)
        found.extend(
            pathlib.Path(directory) / name for name in files if _is_rust_source(name)
        )
    return sorted(found)


def _prune_directories(subdirectories: list[str]) -> None:
    """Remove generated and hidden trees from the walk, in place."""
    subdirectories[:] = [
        name
        for name in subdirectories
        if not name.startswith(".") and name not in SKIPPED_DIRECTORIES
    ]


def _is_rust_source(name: str) -> bool:
    """Report whether a file in the walk is a Rust source to scan."""
    return name.endswith(".rs") and name not in SKIPPED_FILES


def find_spawners(checkout: pathlib.Path, problems: list[str]) -> list[Spawner]:
    """Return every Rust test source that spawns `cargo build`-like work or `rustc`.

    A file that cannot be read, or is larger than 1 MiB, is a problem fact and
    never a silent skip.

    Returns
    -------
    list[Spawner]
        The spawning sources in path order.
    """
    spawners: list[Spawner] = []
    for path in _rust_files(checkout, problems):
        relative = path.relative_to(checkout).as_posix()
        spawner = _spawner(path, relative, problems)
        if spawner is not None:
            spawners.append(spawner)
    return spawners


def _read_source(path: pathlib.Path, relative: str, problems: list[str]) -> str | None:
    """Return the file's text, recording a problem instead of guessing.

    A file that is larger than the limit or cannot be decoded is reported as a
    problem fact and skipped, never treated as free of spawns.

    Returns
    -------
    str | None
        The decoded text, or None when the file is unreadable or too large.
    """
    try:
        if path.stat().st_size > MAX_BYTES:
            _record_problem(problems, f"{relative} is larger than {MAX_BYTES} bytes")
            return None
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        _record_problem(problems, f"{relative} cannot be read: {error}")
        return None


def _spawner(path: pathlib.Path, relative: str, problems: list[str]) -> Spawner | None:
    """Return the spawn fact for one source file, or None when it is no spawn.

    Returns
    -------
    Spawner | None
        The spawn fact, or None when the file does not spawn a compiler.
    """
    text = _read_source(path, relative, problems)
    if text is None or "Command" not in text:
        return None
    masked = mask_literals(text)
    closers = dict(brace_pairs(masked))
    kind = _spawn_kind(relative, text, masked, closers)
    if kind is None:
        return None
    return {
        "path": relative,
        "kind": kind,
        "binary": _binary_name(relative),
        "test_functions": sorted(set(FUNCTION.findall(text))),
    }
