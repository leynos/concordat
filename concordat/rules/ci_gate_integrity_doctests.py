"""Decide whether anything in a repository runs Rust doctests.

`cargo test` runs doctests unless a target selector narrows it; `cargo nextest`
never does. A command the reader cannot settle counts as running them, and a
comment runs nothing.
"""

from __future__ import annotations

import re
import typing as typ

from .ci_gate_integrity_text import (
    blank_quoted,
    without_comments,
    without_substitutions,
)
from .ci_gate_integrity_workflows import run_commands
from .makefile_expansion import expand_readings, single_assignments

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    from .makefile_facts import MakefileFacts

_SELECTORS: typ.Final = frozenset({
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
})
_CARGO: typ.Final = re.compile(r"(?:^|/)cargo$|\$[({]CARGO[)}]|\$\{?CARGO\b")
_SCRIPT: typ.Final = re.compile(r"[\w./-]+\.(?:sh|bash|py)\b")
# A script that puts `test` or `--doc` just after `cargo`, as a shell line or
# an argument list does.
_CARGO_TEST: typ.Final = re.compile(
    r"\bcargo\b[^\n]{0,60}?(?:\btest\b|--doc)", re.IGNORECASE
)
# A command that only prints its arguments.
_PRINTS: typ.Final = re.compile(r"(?m)^[ \t@+-]*(?:echo|printf)\b[^;&|\n]*")
# Words before the subcommand that takes the place of `test`, and options whose
# next word is their value.
_WRAPPERS: typ.Final = frozenset({"hack", "miri", "careful", "V"})
_VALUE_OPTIONS: typ.Final = frozenset({
    "--features",
    "-F",
    "--package",
    "-p",
    "--manifest-path",
    "--target-dir",
    "--config",
    "--color",
    "-Z",
})
_DOC_FLAGS: typ.Final = re.compile(r"(?<![\w-])--(?:doc|doctests)(?![\w-])")


def _subcommand(arguments: list[str]) -> str:
    """Return the word of a `cargo` command that names what it does."""
    for previous, word in zip(["", *arguments], arguments, strict=False):
        if previous in _VALUE_OPTIONS or word.startswith(("-", "+")):
            continue
        if word not in _WRAPPERS and "$" not in word:
            return word
    return ""


def _tests_unnarrowed(arguments: list[str]) -> bool:
    """Return whether a `cargo` command is a test run with no target selector."""
    if _subcommand(arguments) not in {"test", "t"} or "--no-run" in arguments:
        return False
    return not _SELECTORS & {word.split("=")[0] for word in arguments}


def _command_runs_doctests(words: list[str]) -> bool:
    """Return whether one simple command without a doc flag runs doctests."""
    if not _CARGO.search(words[0]):
        return False
    end = words.index("--") if "--" in words else len(words)
    return _tests_unnarrowed(words[1:end])


def script_runs_doctests(script: str) -> bool:
    """Return whether a shell script holds a command that can run doctests.

    Returns
    -------
    bool
        Whether any of its commands can.
    """
    script = without_comments(script)
    if _DOC_FLAGS.search(_PRINTS.sub("", script)):
        return True
    # A quoted value or a substitution can hold spaces and brackets that stop
    # the line lexing, which would hide the `cargo test` after it.
    plain = without_substitutions(blank_quoted(script))
    return any(map(_command_runs_doctests, run_commands(plain)))


def _recipe_readings(facts: MakefileFacts) -> cabc.Iterator[str]:
    """Yield every reading of every recipe line, reached or not."""
    report = facts.report
    values = single_assignments(report["variables"])
    for rule in report["rules"]:
        for recipe in rule["recipes"]:
            text = re.sub(r"\\\n\s*", " ", recipe["text"])
            # Make's `@`, `-` and `+` prefixes are not part of the command.
            yield from (
                reading.text.lstrip("@+- \t")
                for reading in expand_readings(text, values)
            )


def _says_doctests(makefile: pathlib.Path, facts: MakefileFacts) -> bool:
    """Return whether the Makefile's text settles that doctests may run.

    The parsed rules leave out recipe lines under some conditionals and
    everything an included file holds, so the text is read as well.

    Returns
    -------
    bool
        True when a file is included or a doc flag is written outside a comment.
    """
    if facts.report["includes"]:
        return True
    text = makefile.read_text(encoding="utf-8", errors="replace")
    return bool(_DOC_FLAGS.search(_PRINTS.sub("", without_comments(text))))


def makefile_runs_doctests(makefile: pathlib.Path, facts: MakefileFacts) -> bool:
    """Return whether any recipe or variable of the Makefile can run doctests.

    Returns
    -------
    bool
        Whether one can. Any recipe counts, reached or not.
    """
    return _says_doctests(makefile, facts) or any_script_runs_doctests(
        _recipe_readings(facts)
    )


def any_script_runs_doctests(scripts: cabc.Iterable[str]) -> bool:
    """Return whether any of the scripts can run doctests.

    Returns
    -------
    bool
        Whether one can.
    """
    return any(map(script_runs_doctests, scripts))


def _cargo_script(checkout: pathlib.Path, name: str) -> bool:
    """Return whether the checkout's script of this name may run `cargo test`.

    A Python test of the scripts is not one: it only names the command.

    Returns
    -------
    bool
        Whether it does.
    """
    path = checkout / name.removeprefix("./").lstrip("/")
    if not path.is_file() or not path.resolve().is_relative_to(checkout.resolve()):
        return False
    if path.suffix == ".py" and path.name.startswith("test_"):
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    return _CARGO_TEST.search(without_comments(text)) is not None


def calls_a_cargo_script(checkout: pathlib.Path, texts: cabc.Iterable[str]) -> bool:
    """Return whether any text calls a script here that may run `cargo test`.

    The script is not interpreted, so what it runs is unknown, and unknown
    counts as running doctests.

    Returns
    -------
    bool
        Whether one does.
    """
    return any(
        _cargo_script(checkout, name)
        for text in texts
        for name in _SCRIPT.findall(without_comments(text))
    )
