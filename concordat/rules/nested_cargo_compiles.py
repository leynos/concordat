"""Say whether a cargo command's arguments start a compile.

`cargo metadata`, `cargo fetch` and `cargo package --list` read a manifest but
build nothing, so they pay for no cold build. A command whose subcommand hides
behind a word the reader could not see (`cargo(args)`, `.args(subcommand)`) may
build or not, and that is reported as such rather than guessed. The compiling
subcommands are the table the nextest rule's spawner scan already uses, so the
two rules agree on what a compile is.
"""

from __future__ import annotations

import re
import typing as typ

from .nested_cargo_commands import ARGUMENT_METHODS, UNSEEN_ARGUMENTS
from .nested_cargo_spawn import SUBCOMMANDS
from .nested_cargo_text import argument_items, string_literals

if typ.TYPE_CHECKING:
    import collections.abc as cabc

COMPILES_YES: typ.Final = "yes"
COMPILES_NO: typ.Final = "no"
COMPILES_UNKNOWN: typ.Final = "unknown"

# Cargo's built-in aliases (`b`, `c`, `d`, `r`, `t`) and `fix` compile too, but
# the spawner table above does not list them.
COMPILING_SUBCOMMANDS: typ.Final = frozenset(SUBCOMMANDS.split("|")) | {
    "b",
    "c",
    "d",
    "r",
    "t",
    "fix",
}
# Options cargo reads one value for before the subcommand, so the value is not
# mistaken for it (`cargo --color never build`).
_LEADING_VALUE_FLAGS: typ.Final = frozenset({
    "--color",
    "--manifest-path",
    "--config",
    "-C",
    "-Z",
})
_NON_COMPILING_FLAG: typ.Final = "--unit-graph"
_LISTING_FLAGS: typ.Final = frozenset({"--list", "-l"})
_LITERAL: typ.Final = re.compile(r'"(?:[^"\\]|\\.)*"')


def _is_plain_literal(item: str) -> bool:
    """Report whether *item* is one string literal whose text is its value.

    Returns
    -------
    bool
        False for an expression, and for a literal holding a backslash escape,
        whose value at run time (a hexadecimal escape can spell `build`) is not
        its text.
    """
    return _LITERAL.fullmatch(item) is not None and "\\" not in item


def _argument_words(calls: cabc.Iterable[tuple[str, str]]) -> list[str | None]:
    """Return a command's arguments in order, one word per argument.

    Each argument is read on its own, so `.args(["config", "get", query])`
    yields `config` and `get` before the word it cannot read. A call the reader
    could not see through is an unreadable word.

    Returns
    -------
    list[str | None]
        The literal text of each argument, None where it is not a literal.
    """
    words: list[str | None] = []
    for method, payload in calls:
        if method == UNSEEN_ARGUMENTS:
            words.append(None)
        elif method in ARGUMENT_METHODS:
            words.extend(
                item[1:-1] if _is_plain_literal(item) else None
                for item in argument_items(payload)
            )
    return words


def compiles_state(calls: cabc.Iterable[tuple[str, str]]) -> str:
    """Say whether a cargo command's arguments start a compile.

    Returns
    -------
    str
        `yes` for a compiling subcommand, `no` for any other literal one, and
        `unknown` when an unreadable word comes before the subcommand.
    """
    words = _argument_words(calls)
    # `--unit-graph` prints the units cargo would build and builds none, so it
    # settles the answer even behind an argument the reader cannot see.
    cargo_words = words[: words.index("--")] if "--" in words else words
    if _NON_COMPILING_FLAG in cargo_words:
        return COMPILES_NO
    for index, word in _positional_words(words):
        if word is None:
            return COMPILES_UNKNOWN
        return _subcommand_state(word, words[index + 1 :])
    return COMPILES_NO


def _positional_words(
    words: list[str | None],
) -> cabc.Iterator[tuple[int, str | None]]:
    """Yield the first word that is neither an option nor an option's value.

    An unreadable word is yielded as None and ends the scan, because it may be
    the subcommand or the value of an option before it.

    Yields
    ------
    tuple[int, str | None]
        The word's index and text, at most once.
    """
    skip_value = False
    for index, word in enumerate(words):
        if word is None:
            yield index, None
            return
        if skip_value:
            skip_value = False
        elif word in _LEADING_VALUE_FLAGS:
            skip_value = True
        elif not word.startswith(("-", "+")):
            yield index, word
            return


def _subcommand_state(subcommand: str, rest: list[str | None]) -> str:
    """Say whether one literal subcommand compiles, given the words after it.

    Returns
    -------
    str
        `no` for a subcommand that builds nothing and for `package --list`,
        `yes` otherwise.
    """
    if subcommand not in COMPILING_SUBCOMMANDS:
        return COMPILES_NO
    if subcommand == "package" and _LISTING_FLAGS.intersection(rest):
        return COMPILES_NO
    return COMPILES_YES


_COMPILER_PROGRAMS: typ.Final = frozenset({"rustc", "rustdoc"})
_COMPILER_WORD: typ.Final = re.compile(r"\b(?:cargo|rustc|rustdoc)\b")
_SHELL_PROGRAMS: typ.Final = frozenset({
    "sh",
    "bash",
    "zsh",
    "dash",
    "cmd",
    "powershell",
    "pwsh",
})


_POSIX_SHELLS: typ.Final = frozenset({"sh", "bash", "zsh", "dash"})
# A script holding one of these may not mean what its text says.
_OPAQUE_MARKS: typ.Final = "$`'\"\\"


def _program_name(path: str) -> str:
    """Return a program's file name without its directories or `.exe` suffix."""
    return path.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")


def _runs_literal_script_without_compiler(words: list[str | None]) -> bool:
    """Report whether a shell runs one literal `-c` script that names no compiler.

    The words after the script are its positional parameters, so they cannot
    start anything unless the script expands them; a `$` or a backtick in the
    script leaves that open. Only POSIX shells read their arguments this way:
    PowerShell takes the words after the script as more command text.
    This is what lets a command handed to a helper
    (whose unseen arguments are an unreadable word) still be read when the shell
    and its whole script are literal.

    Returns
    -------
    bool
        True when every word before `-c` is a readable word that names no
        compiler, and the script is a literal with no compiler name and no
        expansion.
    """
    if "-c" not in words:
        return False
    flag = words.index("-c")
    script = words[flag + 1] if flag + 1 < len(words) else None
    # Quoting and escapes can spell a compiler's name without writing it
    # (`c''argo`), so a script holding any is not read as a literal.
    if script is None or any(mark in script for mark in _OPAQUE_MARKS):
        return False
    # Only options may precede `-c`: a word before it is the script file the
    # shell runs, and the `-c` after that is an argument to the file.
    only_options = all(w is not None and w.startswith("-") for w in words[:flag])
    return only_options and not _COMPILER_WORD.search(script)


def _may_run_compiler(words: list[str | None]) -> bool:
    """Report whether shell arguments are unreadable or name a compiler."""
    return any(w is None or _COMPILER_WORD.search(w) for w in words)


_VERSION_FLAGS: typ.Final = frozenset({"-V", "-vV", "-Vv", "--version"})
_VERBOSE_FLAGS: typ.Final = frozenset({"-v", "--verbose"})


def _is_version_probe(words: list[str | None]) -> bool:
    """Report whether a compiler's arguments only ask what it is.

    `rustc -vV` and `rustc --print host-tuple` read the toolchain and compile
    nothing. Every word must be readable: a version flag, a verbosity flag, or
    `--print` with its value. A source file, or any other word, may start a
    compile, so it is not a probe.

    Returns
    -------
    bool
        True when the words hold a version or `--print` request and nothing
        else.
    """
    if not words or any(word is None for word in words):
        return False
    literal = typ.cast("list[str]", words)
    is_asking = False
    expects_print_value = False
    for word in literal:
        if expects_print_value:
            expects_print_value = False
            if word.startswith("-") or word.endswith(".rs"):
                return False
        elif word in _VERSION_FLAGS or word.startswith("--print="):
            is_asking = True
        elif word == "--print":
            is_asking = expects_print_value = True
        elif word not in _VERBOSE_FLAGS:
            return False
    return is_asking and not expects_print_value


def program_compiles(program: str, calls: cabc.Iterable[tuple[str, str]]) -> str | None:
    """Say whether a non-cargo program is a compiler, or a shell that may run one.

    A shell is judged on its arguments: one the reader cannot read, or one that
    names `cargo`, `rustc` or `rustdoc`, may start a compile, and what it
    starts is unknown.
    A shell whose arguments are all readable and name neither compiles nothing.

    Returns
    -------
    str | None
        `yes` for `rustc` or `rustdoc` (`no` for a version or `--print` probe),
        `unknown` for such a shell, and None for
        any other program, which the reader leaves alone.
    """
    literals = string_literals(program)
    named = literals[0] if literals is not None and len(literals) == 1 else None
    name = _program_name(named) if named is not None else None
    if name in _COMPILER_PROGRAMS:
        if _is_version_probe(_argument_words(calls)):
            return COMPILES_NO
        return COMPILES_YES
    if name not in _SHELL_PROGRAMS:
        return None
    words = _argument_words(calls)
    if name in _POSIX_SHELLS and _runs_literal_script_without_compiler(words):
        return None
    return COMPILES_UNKNOWN if _may_run_compiler(words) else None
