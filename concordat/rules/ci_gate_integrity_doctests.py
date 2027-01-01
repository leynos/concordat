"""Find Rust doctests that no gate runs.

A repository is reported only when a library crate holds at least one compiled
doctest and no command in the Makefile or the workflows can run one. `cargo
test` runs doctests unless a target selector narrows it; `cargo nextest` never
does. A command the reader cannot settle counts as running them.
"""

from __future__ import annotations

import os
import pathlib
import re
import tomllib
import typing as typ

from .ci_gate_integrity_make import blank_quoted, without_substitutions
from .ci_gate_integrity_workflows import run_commands
from .documentation_rust import RUST_SOURCE_PRUNED_DIRECTORIES
from .makefile_expansion import expand_readings, single_assignments

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .makefile_facts import MakefileFacts

_FENCE: typ.Final = re.compile(r"^\s*(?://[/!])\s?(`{3,}|~{3,})\s*([^`\s]*)")
_COMPILED: typ.Final = re.compile(
    r"^(?:|rust|should_panic|no_run|compile_fail|test_harness|edition\d{4}|E\d{4})$"
)
_SELECTORS: typ.Final = (
    "--lib",
    "--tests",
    "--test",
    "--bins",
    "--bin",
    "--examples",
    "--example",
    "--benches",
    "--bench",
    "--all-targets",
)
_CARGO: typ.Final = re.compile(r"(?:^|/)cargo$|\$[({]CARGO[)}]|\$\{?CARGO\b")
_DOC_FLAGS: typ.Final = re.compile(r"(?<![\w-])--(?:doc|doctests)(?![\w-])")


class Doctests(typ.TypedDict):
    """The first doctest of a library whose doctests nothing runs."""

    manifest: str
    path: str
    line: int


def _compiled_fence(language: str) -> bool:
    """Return whether rustdoc compiles a fence with this info string."""
    return all(_COMPILED.match(part) for part in language.split(","))


def first_doctest(text: str) -> int:
    """Return the line of a source file's first compiled doctest, or zero.

    Returns
    -------
    int
        The one-based line of the opening fence.
    """
    open_fence = ""
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.lstrip().startswith(("///", "//!")):
            open_fence = ""
            continue
        match = _FENCE.match(line)
        if match is None:
            continue
        marker, language = match.groups()
        if open_fence:
            if marker.startswith(open_fence) and not language:
                open_fence = ""
            continue
        open_fence = marker
        if _compiled_fence(language):
            return number
    return 0


def _owned_directories(
    top: pathlib.Path,
) -> cabc.Iterator[tuple[pathlib.Path, list[str]]]:
    """Walk the directories the repository owns, without following links.

    Hidden, vendored and build trees are not entered, so a nested worktree under
    `.claude/` is not read as part of the checkout.

    Yields
    ------
    tuple[pathlib.Path, list[str]]
        A directory and the files in it.
    """
    for current, directories, files in os.walk(top, onerror=_raise):
        directories[:] = sorted(
            name
            for name in directories
            if name not in RUST_SOURCE_PRUNED_DIRECTORIES and not name.startswith(".")
        )
        yield pathlib.Path(current), sorted(files)


def _raise(error: OSError) -> None:
    """Refuse a directory that cannot be listed rather than skip it."""
    raise error


def _library_source(manifest: pathlib.Path) -> pathlib.Path | None:
    """Return the directory of a manifest's library whose doctests are on."""
    try:
        table = tomllib.loads(manifest.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    lib = table.get("lib")
    lib = lib if isinstance(lib, dict) else {}
    if "package" not in table or lib.get("doctest") is False:
        return None
    declared = lib.get("path")
    relative = declared if isinstance(declared, str) else "src/lib.rs"
    root = manifest.parent / relative
    return root.parent if root.is_file() else None


def _crate_doctest(source: pathlib.Path) -> tuple[pathlib.Path, int] | None:
    """Return the first compiled doctest below a library's source directory."""
    for directory, files in _owned_directories(source):
        if "bin" in directory.relative_to(source).parts:
            continue
        for name in files:
            path = directory / name
            if path.suffix != ".rs" or name == "main.rs" or path.is_symlink():
                continue
            if line := first_doctest(path.read_text("utf-8", errors="replace")):
                return path, line
    return None


def library_doctests(checkout: pathlib.Path) -> list[Doctests]:
    """Return the first compiled doctest of each library crate that has one.

    Returns
    -------
    list[Doctests]
        One entry per library crate with a doctest, in path order.
    """
    found: list[Doctests] = []
    for directory, files in _owned_directories(checkout):
        if "Cargo.toml" not in files:
            continue
        manifest = directory / "Cargo.toml"
        source = _library_source(manifest)
        if source is None or (doctest := _crate_doctest(source)) is None:
            continue
        path, line = doctest
        found.append(
            Doctests(
                manifest=manifest.relative_to(checkout).as_posix(),
                path=path.relative_to(checkout).as_posix(),
                line=line,
            )
        )
    return found


def _command_runs_doctests(words: list[str]) -> bool:
    """Return whether one simple command can run doctests."""
    if not _CARGO.search(words[0]):
        return False
    arguments = words[1 : words.index("--") if "--" in words else len(words)]
    if "nextest" in arguments:
        return False
    if "llvm-cov" in arguments:
        return "--doctests" in arguments or "--doc" in arguments
    if "test" not in arguments and "t" not in arguments:
        return False
    if "--doc" in arguments:
        return True
    return not any(word.split("=")[0] in _SELECTORS for word in arguments)


def script_runs_doctests(script: str) -> bool:
    """Return whether a shell script holds a command that can run doctests.

    Returns
    -------
    bool
        Whether any of its commands can.
    """
    if _DOC_FLAGS.search(script):
        return True
    # A quoted value or a substitution can hold spaces and brackets that stop
    # the line lexing, which would hide the `cargo test` after it.
    plain = without_substitutions(blank_quoted(script))
    return any(_command_runs_doctests(words) for words in run_commands(plain))


def makefile_runs_doctests(makefile: pathlib.Path, facts: MakefileFacts) -> bool:
    """Return whether any recipe or variable of the Makefile can run doctests.

    Returns
    -------
    bool
        Whether one can. Any recipe counts, reached or not.
    """
    report = facts.report
    # The parsed rules leave out recipe lines under some conditionals and
    # everything an included file holds, so the text is read as well.
    text = makefile.read_text(encoding="utf-8", errors="replace")
    if report["includes"] or _DOC_FLAGS.search(text):
        return True
    values = single_assignments(report["variables"])
    texts = [
        re.sub(r"\\\n\s*", " ", recipe["text"])
        for rule in report["rules"]
        for recipe in rule["recipes"]
    ]
    return any(
        script_runs_doctests(reading.text)
        for text in texts
        for reading in expand_readings(text, values)
    )


def any_script_runs_doctests(scripts: cabc.Iterable[str]) -> bool:
    """Return whether any of the scripts can run doctests.

    Returns
    -------
    bool
        Whether one can.
    """
    return any(script_runs_doctests(script) for script in scripts)
