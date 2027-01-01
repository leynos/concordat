"""Read which workspace members a gate command selects.

`gate-workspace-coverage` holds four tools to one standard: `cargo clippy`,
`cargo nextest run`, `cargo test` (with and without `--doc`) and Whitaker. Each
takes Cargo's package selection, and each narrows silently: in a workspace with
a root package a bare command lints the root package alone, and
`workspace.default-members` or a `-p` list narrows it further. This module is
the shell-aware half. It reads one lexed simple command and, when it runs one
of the tools, records what the command selects: whether it spells out the whole
workspace, which packages it names, which it excludes, and which manifest or
directory it runs against. The policy decides what that means for the
workspace.

Cargo spells the whole workspace `--workspace` or its alias `--all`. Whitaker
takes its own options (`--all`, `--lib NAME`) before `--` and forwards the rest
of both halves to Cargo; its `--all` selects lint libraries, not packages, so
only `--workspace` counts as the whole workspace, on either side of `--`.

A command the reader cannot place is recorded unresolved, never guessed: an
unresolved word that could be part of the package selection, a command run in
another directory, or a wrapper script whose contents the audit does not read.
"""

from __future__ import annotations

import pathlib
import posixpath
import re
import typing as typ

from .gate_scope_shell import FRESH_SHELL, UNKNOWN_ARM, Frames, ShellState, runnable
from .make_commands import command_start
from .makefile_expansion import SHELL_DOLLAR, UNRESOLVED_MARK

__all__ = [
    "FRESH_SHELL",
    "TOOLS",
    "Invocation",
    "ShellState",
    "Tagged",
    "invocations_in",
    "read_commands",
    "runner_group",
    "settle",
    "without_keywords",
]

TOOLS: typ.Final = ("clippy", "nextest", "test", "test-doc", "whitaker")
_WORKSPACE_FLAGS: typ.Final = frozenset({"--workspace", "--all"})
_PACKAGE_FLAGS: typ.Final = frozenset({"-p", "--package"})
# `cargo` options that take the next word as a value, so it is not the subcommand.
_CARGO_VALUE_FLAGS: typ.Final = frozenset({
    "-Z",
    "-C",
    "--config",
    "--color",
    "--manifest-path",
    "--target-dir",
})
# `cargo llvm-cov` subcommands that run no tests, so select no packages.
_LLVM_COV_REPORTING: typ.Final = frozenset({
    "report",
    "clean",
    "show-env",
    "run",
    "html",
    "json",
    "lcov",
    "cobertura",
})
_WRAPPER_SUFFIXES: typ.Final = (".py", ".sh", ".bash")
# A script runs a gate tool when it is named for running it: `run_whitaker`,
# `clippy_runner`, or the tool's own name. `check_serial_nextest_matrix` checks
# a file and `install_whitaker` installs a tool, so neither is a wrapper.
_WRAPPER_STEM: typ.Final = re.compile(
    r"^(?:(?:run|exec|invoke|wrap|lint)[_-])?(?P<tool>whitaker|clippy|nextest)"
    r"(?:[_-](?:run|runner|wrapper))?$|^(?:run|exec|invoke|wrap|lint)[_-].*?"
    r"(?P<named>whitaker|clippy|nextest)$"
)
# Spellings of the root manifest, which `--manifest-path` may name without
# leaving the root workspace.
_ROOT_MANIFESTS: typ.Final = frozenset({"Cargo.toml", "./Cargo.toml"})
_UNRESOLVED_WORD: typ.Final = (UNRESOLVED_MARK, SHELL_DOLLAR, "$")
_HIDDEN_WHY: typ.Final = "a word the audit could not resolve may select packages"
_SEPARATOR_WHY: typ.Final = (
    "Whitaker was given options for Cargo and no `--`, a form measured to check "
    "nothing for `--workspace`, so what it selects is not judged"
)
_INFORMATION_FLAGS: typ.Final = frozenset({"--version", "-V", "--help", "-h"})
_SHELL_KEYWORDS: typ.Final = frozenset({
    "if",
    "then",
    "else",
    "elif",
    "do",
    "while",
    "until",
    "!",
})


class Invocation(typ.TypedDict):
    """One command that runs a gate tool, and what it selects.

    `resolved` is false when the reader cannot say which members the command
    selects; `why` then says what stopped it. `changes_directory` is true when
    the command runs after a `cd` in the same line, or against a manifest other
    than the root one, so the root workspace's shape does not describe it.
    `directory` is then the checkout-relative directory a literal `cd` names,
    or the manifest a `--manifest-path` names.
    """

    tool: str
    source: str
    command: str
    resolved: bool
    why: str
    workspace_flag: bool
    packages: list[str]
    excludes: list[str]
    changes_directory: bool
    directory: typ.NotRequired[str | None]


def _is_unresolved(word: str) -> bool:
    """Return whether *word* holds a reference the reader could not settle."""
    return any(mark in word for mark in _UNRESOLVED_WORD)


def _spec_name(spec: str) -> str:
    """Return the package name of a Cargo package spec such as `name@1.2.3`.

    The selector may be a glob pattern; the policy matches it against the
    member names, so only the version is dropped here.

    Returns
    -------
    str
        The spec without its version.
    """
    return spec.partition("@")[0] or spec


def _selection(arguments: list[str]) -> tuple[list[str], list[str], str | None]:
    """Return the packages, exclusions and manifest path named in *arguments*."""
    packages: list[str] = []
    excludes: list[str] = []
    manifest: str | None = None
    for index, word in enumerate(arguments):
        following = arguments[index + 1] if index + 1 < len(arguments) else None
        flag, _, inline = word.partition("=")
        value = inline if "=" in word else following
        if value is None:
            continue
        if flag in _PACKAGE_FLAGS or word.startswith("--package="):
            packages.append(_spec_name(value))
        elif flag == "--exclude":
            excludes.append(_spec_name(value))
        elif flag == "--manifest-path":
            manifest = value
    return packages, excludes, manifest


def _hides_selection(arguments: list[str]) -> bool:
    """Return whether an unresolved word could change which packages are chosen.

    A word the expansion left may stand for any arguments, `--exclude b` among
    them, so it hides the selection even beside a spelled-out `--workspace`
    and even after an option such as `--profile` or `--color`. A Make
    reference is substituted as text before the shell splits it, and an
    unquoted shell variable splits into words, so neither is one value.

    Returns
    -------
    bool
        Whether the selection cannot be read.
    """
    return any(_is_unresolved(word) for word in arguments)


def split_cargo_subcommand(arguments: list[str]) -> tuple[str | None, list[str]]:
    """Return Cargo's subcommand and the arguments after it.

    The subcommand is read past Cargo's global options, so
    `cargo +nightly --color always doc -p a` gives `doc` and `["-p", "a"]`.

    Returns
    -------
    tuple[str | None, list[str]]
        The subcommand word, or ``None`` when only options were given, and the
        words after it.
    """
    iterator = iter(enumerate(arguments))
    for index, word in iterator:
        if word in _CARGO_VALUE_FLAGS:
            next(iterator, None)
        elif not word.startswith(("-", "+")):
            return word, arguments[index + 1 :]
    return None, []


def cargo_subcommand_word(arguments: list[str]) -> str | None:
    """Return the word `cargo` takes as its subcommand, past its global options.

    `cargo +nightly -C dir "$RUNNER" -p b` has `"$RUNNER"` there, so a caller
    that must say whether the subcommand is known reads it from here and not
    from the word after `cargo`.

    Returns
    -------
    str | None
        The subcommand word, or ``None`` when only options were given.
    """
    return split_cargo_subcommand(arguments)[0]


def _cargo_changes_directory(arguments: list[str], rest: list[str]) -> bool:
    """Return whether Cargo's global `-C` precedes the subcommand.

    *rest* is what follows the subcommand, so what *arguments* holds before it
    is the global options. `-C` there moves the whole command to another
    directory, so the root workspace's shape does not describe it.

    Returns
    -------
    bool
        Whether a global `-C` is present.
    """
    globals_ = arguments[: len(arguments) - len(rest)]
    return "-C" in globals_


def _cargo_tool(
    subcommand: str | None, rest: list[str]
) -> tuple[str | None, list[str]]:
    """Return the gate tool a Cargo subcommand runs, and its own arguments."""
    own = rest[: rest.index("--")] if "--" in rest else rest
    # `--no-run` compiles the tests and runs none, so it covers no member's tests.
    is_compile_only = "--no-run" in own and subcommand in {
        "test",
        "nextest",
        "llvm-cov",
    }
    if is_compile_only:
        return None, []
    match subcommand:
        case "clippy":
            return "clippy", rest
        case "test":
            return ("test-doc" if "--doc" in own else "test"), rest
        case "nextest" if rest[:1] == ["run"]:
            return "nextest", rest[1:]
        case "dylint":
            return "whitaker", rest
        case "llvm-cov":
            if rest[:1] == ["nextest"]:
                return "nextest", rest[1:]
            if rest[:1] and rest[0] in _LLVM_COV_REPORTING:
                return None, []
            # `cargo llvm-cov --doc` measures the doctests alone.
            return ("test-doc" if "--doc" in own else "test"), rest
        case _:
            return None, []


def _wrapper_tool(word: str) -> str | None:
    """Return the gate tool a wrapper script's name claims to run."""
    path = pathlib.PurePosixPath(word)
    if path.suffix not in _WRAPPER_SUFFIXES:
        return None
    match = _WRAPPER_STEM.match(path.stem)
    return match and (match.group("tool") or match.group("named"))


def _whitaker_own(arguments: list[str]) -> list[str]:
    """Return the words before Whitaker's `--` that are not its own options.

    Whitaker's `--all` selects lint libraries, and `--lib NAME` names one, so
    neither selects packages. Every other word before the separator is forwarded
    to Cargo, which measurement confirms for `--workspace` and `-p`.

    Returns
    -------
    list[str]
        The words before `--` that may select packages.
    """
    kept: list[str] = []
    after_lib = False
    for word in arguments:
        if after_lib:
            after_lib = False
            if _is_unresolved(word):
                # An unquoted value can hold more words: `LIB='suite -p app'`.
                kept.append(word)
        elif word == "--lib":
            after_lib = True
        elif word != "--all":
            kept.append(word)
    return kept


def _cargo_half(tool: str, arguments: list[str]) -> list[str]:
    """Return the arguments that reach Cargo's package selection.

    Whitaker's own options (`--all`, `--lib NAME`) are not package selection,
    but the words around them are Cargo's whichever side of `--` they stand on,
    so `whitaker --all --workspace -- --all-targets` selects the workspace.
    Cargo's tools stop at `--`: what follows goes to the test harness or to
    Clippy's lints.

    Returns
    -------
    list[str]
        The words to scan for `-p`, `--exclude` and the workspace flags.
    """
    boundary = arguments.index("--") if "--" in arguments else None
    if tool == "whitaker":
        if boundary is None:
            return []
        return [*_whitaker_own(arguments[:boundary]), *arguments[boundary + 1 :]]
    return arguments if boundary is None else arguments[:boundary]


def _may_supply_separator(tool: str, arguments: list[str]) -> bool:
    """Return whether an unresolved word may be Whitaker's `--` and what follows.

    With no `--` in sight an unresolved word may supply the separator, and with
    it the whole Cargo half: `whitaker $FLAGS` can be `whitaker --all --
    --workspace`.

    Returns
    -------
    bool
        Whether the Cargo half may be hidden in a word.
    """
    return (
        tool == "whitaker"
        and "--" not in arguments
        and any(_is_unresolved(word) for word in arguments)
    )


def _fails_without_separator(tool: str, arguments: list[str]) -> bool:
    """Return whether a Whitaker command gives Cargo options without a `--`.

    `whitaker --all --workspace` exits with an error and checks nothing, so its
    selection is not the bare command's.

    Returns
    -------
    bool
        Whether the command is Whitaker's with options for Cargo and no `--`.
    """
    return (
        tool == "whitaker" and "--" not in arguments and bool(_whitaker_own(arguments))
    )


def _build(
    selection: tuple[str, list[str]],
    where: tuple[str, str],
    *,
    moved: bool,
    directory: str | None = None,
) -> Invocation:
    """Return the invocation a tool's selection arguments describe."""
    tool, arguments = selection
    cargo_arguments = _cargo_half(tool, arguments)
    packages, excludes, manifest = _selection(cargo_arguments)
    hidden = _may_supply_separator(tool, arguments) or _hides_selection(cargo_arguments)
    fails = _fails_without_separator(tool, arguments)
    source, command = where
    return {
        "tool": tool,
        "source": source,
        "command": command,
        "resolved": not (hidden or fails),
        "why": _HIDDEN_WHY if hidden else _SEPARATOR_WHY if fails else "",
        "workspace_flag": any(word in _WORKSPACE_FLAGS for word in cargo_arguments),
        "packages": packages,
        "excludes": excludes,
        "changes_directory": moved or _names_another_manifest(manifest),
        "directory": _run_directory(manifest, directory, moved=moved),
    }


def _normal(path: str) -> str | None:
    """Return a checkout-relative literal path in its plain form, or ``None``.

    Returns
    -------
    str | None
        The normalised path, with ``.`` for the root; ``None`` for an absolute
        path, one that leaves the checkout, or a word with an unresolved part.
    """
    if not path or path.startswith(("/", "~", "-")):
        return None
    if _is_unresolved(path):
        return None
    plain = posixpath.normpath(path)
    return None if plain == ".." or plain.startswith("../") else plain


def _run_directory(
    manifest: str | None, directory: str | None, *, moved: bool
) -> str | None:
    """Return the directory a command runs in, when a literal path says so.

    A `--manifest-path` names a manifest, kept whole so that it must exist
    before it places the command anywhere; with none, a literal `cd` chain says where
    the shell is.

    Returns
    -------
    str | None
        The checkout-relative manifest or directory, or ``None`` when the
        command runs at the root or the reader cannot name where.
    """
    base = directory if moved else "."
    if manifest is None:
        return base if moved else None
    if base is None or posixpath.basename(manifest) != "Cargo.toml":
        return None
    return _normal(posixpath.join(base, manifest))


def _names_another_manifest(manifest: str | None) -> bool:
    """Return whether a `--manifest-path` names a manifest other than the root one."""
    return manifest is not None and manifest not in _ROOT_MANIFESTS


def _wrapper(
    tool: str, where: tuple[str, str], *, moved: bool, directory: str | None
) -> Invocation:
    """Return the unresolved fact for a wrapper script the audit does not read."""
    source, command = where
    return {
        "tool": tool,
        "source": source,
        "command": command,
        "resolved": False,
        "why": "a wrapper script selects the packages, and the audit does not read it",
        "workspace_flag": False,
        "packages": [],
        "excludes": [],
        "changes_directory": moved,
        "directory": directory if moved else None,
    }


def _moves_directory(words: list[str]) -> bool:
    """Return whether a `cd` command leaves the checkout root."""
    target = words[1] if len(words) > 1 else "~"
    return target not in {".", "./"}


def _after_cd(words: list[str], state: ShellState) -> str | None:
    """Return the directory a `cd` leaves the shell in, when a literal path says.

    Returns
    -------
    str | None
        The checkout-relative directory, or ``None`` when the target is not a
        plain relative path or the shell was already somewhere unknown.
    """
    base = state.directory if state.moved else "."
    if base is None or len(words) != 2:
        return None
    target = _normal(posixpath.join(base, words[1]))
    return target if target != "." else None


def _cargo_invocation(
    arguments: list[str], where: tuple[str, str], *, moved: bool, directory: str | None
) -> Invocation | None:
    """Keep Cargo's global directory option distinct from shell movement."""
    subcommand, rest = split_cargo_subcommand(arguments)
    tool, own = _cargo_tool(subcommand, rest)
    # Cargo's global `-C <dir>` runs the command in another directory.
    changes = _cargo_changes_directory(arguments, rest)
    in_directory = moved or changes
    if not tool:
        return None
    # Cargo's own `-C` names no path the reader follows, so it is unknown.
    where_to = None if changes else directory
    return _build((tool, own), where, moved=in_directory, directory=where_to)


def _invocation_of(
    words: list[str],
    where: tuple[str, str],
    *,
    moved: bool,
    directory: str | None = None,
) -> Invocation | None:
    """Return the gate-tool invocation one simple command makes, if it makes one."""
    start = command_start(words)
    if start >= len(words):
        return None
    head = pathlib.PurePosixPath(words[start].lstrip("@-+")).name
    arguments = words[start + 1 :]
    if any(word in _INFORMATION_FLAGS for word in arguments):
        return None
    if head == "whitaker" and arguments:
        return _build(("whitaker", arguments), where, moved=moved, directory=directory)
    if head == "cargo":
        return _cargo_invocation(arguments, where, moved=moved, directory=directory)
    wrapped = _wrapper_tool(head)
    return (
        _wrapper(wrapped, where, moved=moved, directory=directory) if wrapped else None
    )


def without_keywords(words: list[str]) -> list[str]:
    """Return *words* without the shell keywords that open a command.

    `then cargo test` and `if cargo test` run `cargo test`; the keyword is not
    the command word.

    Returns
    -------
    list[str]
        The words from the command word on.
    """
    start = 0
    while start < len(words) and words[start].lstrip("@-+") in _SHELL_KEYWORDS:
        start += 1
    return words[start:]


type Tagged = tuple[Invocation, Frames]

_BRANCH_REASON: typ.Final = (
    "it is in one branch of a shell condition the audit does not evaluate, and "
    "one run takes one branch"
)


def read_commands(
    segments: list[list[str]], where: tuple[str, str], state: ShellState
) -> tuple[list[Tagged], ShellState]:
    """Return the gate-tool invocations in one lexed line, and the shell after it.

    A `cd` earlier in the line marks every later invocation as running
    elsewhere, as does `state.moved`, which a caller sets when an earlier line
    or the step's `working-directory` has already left the root. *where* is the
    line's source (a file and line, or a job and step) and its text, kept on
    each invocation so a finding can show what was read. The returned state
    carries a `cd`, the open `if`s and the forked ones to the next line of the
    same shell. Each invocation is tagged with the `if`s around it; pass the
    tagged lines to :func:`settle` once the shell's forks are known.

    Returns
    -------
    tuple[list[Tagged], ShellState]
        One fact per command that runs `cargo clippy`, `cargo nextest run`,
        `cargo test`, Whitaker, or a wrapper script named for one of them, and
        the state the next line starts from.
    """
    kept, after = runnable(segments, state)
    here = state
    found: list[Tagged] = []
    for raw_words, frames in kept:
        words = without_keywords(raw_words)
        start = command_start(words)
        if words[start : start + 1] == ["cd"]:
            here = _cd(words[start:], here)
            # A `cd` inside an `if` may not run, so the directory is unknown.
            if frames:
                here = here._replace(directory=None)
            continue
        invocation = _invocation_of(
            words, where, moved=here.moved, directory=here.directory
        )
        if invocation is not None:
            found.append((invocation, frames))
    return found, after._replace(moved=here.moved, directory=here.directory)


def _cd(words: list[str], state: ShellState) -> ShellState:
    """Return the shell after a `cd`: moved if it leaves the root, and where to."""
    if not _moves_directory(words) and not state.moved:
        return state
    return state._replace(moved=True, directory=_after_cd(words, state))


def runner_group(tool: str) -> str:
    """Return the tool a runner counts under when the policy judges coverage.

    `cargo nextest run` and `cargo test` are two runners of the tests, and the
    policy counts their commands together.

    Returns
    -------
    str
        `tests` for nextest and `cargo test`, else the tool's own name.
    """
    return "tests" if tool in {"nextest", "test"} else tool


type _Signature = tuple[object, ...]


def selection_signature(invocation: Invocation) -> _Signature:
    """Return what an invocation selects, ignoring where it is and which runner."""
    return (
        runner_group(invocation["tool"]),
        invocation["workspace_flag"],
        tuple(sorted(invocation["packages"])),
        tuple(sorted(invocation["excludes"])),
    )


def _arm_signatures(
    found: list[Tagged], forks: frozenset[tuple[int, int]]
) -> dict[tuple[int, int], set[_Signature]]:
    """Return what each branch of each fork selects, nested branches included."""
    arms: dict[tuple[int, int], set[_Signature]] = {
        pair: set() for pair in forks if pair[1] != UNKNOWN_ARM
    }
    for invocation, frames in found:
        if not invocation["resolved"] or invocation["changes_directory"]:
            continue
        for frame in arms.keys() & set(frames):
            arms[frame].add(selection_signature(invocation))
    return arms


def _is_alternative(
    invocation: Invocation,
    frames: Frames,
    forks: frozenset[tuple[int, int]],
    arms: dict[tuple[int, int], set[_Signature]],
) -> bool:
    """Return whether an invocation is in a fork whose branches differ.

    Returns
    -------
    bool
        False when it is outside every fork, or when every branch of each fork
        around it runs a command that selects exactly what it does.
    """
    around = {uid for uid, _ in frames} & {uid for uid, _ in forks}
    if not around:
        return False
    if not invocation["resolved"] or invocation["changes_directory"]:
        return True
    signature = selection_signature(invocation)
    # An unknown arm is deliberately absent from the map of proven selections.
    return any(
        signature not in arms.get(frame, set()) for frame in forks if frame[0] in around
    )


def settle(found: list[Tagged], forks: frozenset[tuple[int, int]]) -> list[Invocation]:
    """Return the invocations, those in differing shell branches unplaced.

    `if [ ... ]; then cargo test -p a; else cargo test -p b; fi` runs one of its
    commands, so neither covers a member on every run, and their union is not
    coverage. Every command inside an `if` with an `elif` or `else` is
    indeterminate, unless every branch of that `if` runs a command that selects
    the same packages: `if command -v cargo-nextest; then cargo nextest run
    --workspace; else cargo test --workspace; fi` covers the workspace whichever
    branch runs, and a branch with no such command does not.

    Returns
    -------
    list[Invocation]
        The invocations without their tags.
    """
    arms = _arm_signatures(found, forks)
    return [
        {**invocation, "resolved": False, "why": _BRANCH_REASON}
        if _is_alternative(invocation, frames, forks, arms)
        else invocation
        for invocation, frames in found
    ]


def invocations_in(
    segments: list[list[str]], where: tuple[str, str], *, moved: bool = False
) -> list[Invocation]:
    """Return the gate-tool invocations in one lexed line read on its own.

    Returns
    -------
    list[Invocation]
        The invocations, as :func:`read_commands` finds them.
    """
    found, after = read_commands(segments, where, ShellState(moved))
    return settle(found, after.forks)
