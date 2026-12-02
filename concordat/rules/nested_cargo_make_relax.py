"""Read recipe lines the string heuristic over-reads as starting the tests.

`nested_cargo_make_order.may_run_tests` reads any `$(CARGO)` command word or
quoted `NAME="..."` prefix as a possible test run, so the estate's standard
warm-up goal (`RUSTFLAGS="..." $(CARGO) test --no-run ...`) could never count as
finished before the tests. This module re-reads such a line with the
Makefile's variables expanded and the shell split into commands, and clears it
only when every command is plainly not a test run:

- `$(CARGO)` is read as `cargo` only when the Makefile does not assign it, or
  assigns it once to a plain word with no reference; a computed value stays
  unreadable;
- a `cargo` command that compiles (`--no-run`, `build`, `check`, `fetch`) or
  names no test subcommand is safe;
- a declared warm-up goal may also run `cargo test --test <stem>` for its own
  builder's test binary, and nothing broader (`--lib`, `--doc`, `--workspace`
  selections of other targets, a second `--test`, arguments after `--` that
  select tests are not modelled, so the line must end at plain options).

Any other command keeps the heuristic's answer.
"""

from __future__ import annotations

import copy
import re
import typing as typ

from .makefile_expansion import UNRESOLVED_MARK, expand_readings, single_assignments
from .nested_cargo_make_order import _TEST_COMMAND, may_run_tests
from .nested_cargo_scripts import command_words, script_commands

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .makefile_facts import MakeVariable
    from .nested_cargo_make_order import Index

_PLAIN_WORD: typ.Final = re.compile(r"[\w./+-]*cargo")
_TARGET_SELECTORS: typ.Final = frozenset({
    "--lib",
    "--bin",
    "--bins",
    "--example",
    "--examples",
    "--tests",
    "--bench",
    "--benches",
    "--doc",
    "--all-targets",
    "--",
})
_HARMLESS: typ.Final = frozenset({
    "set",
    "test",
    "[",
    "install",
    "mkdir",
    "jq",
    "echo",
    "true",
    "cp",
    "mv",
    "ln",
    "chmod",
    "touch",
})
_COMPILE_SUBCOMMANDS: typ.Final = frozenset({
    "build",
    "check",
    "clippy",
    "fetch",
    "metadata",
    "doc",
    "tree",
    "fmt",
})
# A `$(CARGO)` the expansion left standing is a computed command word.
_CARGO_REFERENCE: typ.Final = re.compile(r"\$[({]CARGO[)}]")
_MAKE_WORD: typ.Final = re.compile(r"\bmake\b|\$\(MAKE\)|\$\{MAKE\}")
_TEST_BINARY: typ.Final = re.compile(r"(?:^|/)tests/([^/]+?)(?:\.rs|/.*)?$")


def builder_stem(path: str) -> str | None:
    """Return the integration-test target a builder file belongs to, if any."""
    found = _TEST_BINARY.search(path)
    return found.group(1) if found else None


def cargo_values(variables: cabc.Sequence[MakeVariable]) -> dict[str, str]:
    """Return the Makefile's plain values, with `CARGO` read only when plain.

    Returns
    -------
    dict[str, str]
        The substitutable variables. `CARGO` is `cargo` when unassigned, its
        value when assigned once to one plain word, and absent otherwise.
    """
    assignments = single_assignments(variables)
    values = dict(assignments)
    value = values.pop("CARGO", None)
    is_plain = (
        value is not None and "$" not in value and _PLAIN_WORD.fullmatch(value.strip())
    )
    if "CARGO" not in assignments.assigned or is_plain:
        values["CARGO"] = "cargo"
    return values


def _is_exact_test_run(words: list[str], stem: str) -> bool:
    """Report whether `cargo test` words select only the `--test <stem>` binary."""
    selected = [
        words[i + 1] if word == "--test" and i + 1 < len(words) else word[7:]
        for i, word in enumerate(words)
        if word == "--test" or word.startswith("--test=")
    ]
    return selected == [stem] and not _TARGET_SELECTORS & set(words)


def _command_is_safe(text: str, meaning_test: str | None, stem: str | None) -> bool:
    """Report whether one expanded command certainly starts no tests."""
    words = command_words(text)
    if words is None:
        return False
    if not words:
        return True
    if UNRESOLVED_MARK in words[0]:
        return False
    if words[0] != "cargo":
        return words[0] in _HARMLESS and not _TEST_COMMAND.search(text)
    if any(word[:1] in "<>" or word[:2] in {"2>", "&>"} for word in words):
        return False
    subcommand = words[1] if len(words) > 1 else ""
    has_no_run = "--no-run" in words and "--" not in words[: words.index("--no-run")]
    if subcommand == "test" and has_no_run:
        return True
    if subcommand in _COMPILE_SUBCOMMANDS:
        return not _TEST_COMMAND.search(text)
    return (
        stem is not None
        and subcommand == "test"
        and meaning_test is not None
        and _is_exact_test_run(words, stem)
    )


def line_is_safe(text: str, values: cabc.Mapping[str, str], stem: str | None) -> bool:
    """Report whether a recipe line, expanded, certainly starts no tests.

    Returns
    -------
    bool
        True when every command in every reading of the line is safe.
    """
    if _MAKE_WORD.search(text):
        return False
    return all(
        _CARGO_REFERENCE.search(reading.text) is None
        and all(
            _command_is_safe(command.text, command.meaning.test, stem)
            and not command.meaning.is_unreadable
            for command in script_commands(reading.text)
        )
        for reading in expand_readings(text, values)
    )


def relaxed_index(
    index: Index,
    values: cabc.Mapping[str, str],
    allowed: cabc.Mapping[str, str],
) -> Index:
    """Return a copy of *index* where over-read recipe lines are cleared.

    A line is cleared only when the heuristic reads it as starting tests and
    :func:`line_is_safe` shows it does not. *allowed* maps a goal to the test
    binary stem its own recipe may run.

    Returns
    -------
    Index
        The index with each cleared line's text replaced by ``true``.
    """
    result: Index = {}
    for goal, rules in index.items():
        stem = allowed.get(goal)
        new_rules = copy.deepcopy(rules)
        for rule in new_rules:
            for recipe in rule["recipes"]:
                text = recipe["text"]
                if may_run_tests(text) and line_is_safe(text, values, stem):
                    recipe["text"] = "true"
        result[goal] = new_rules
    return result
