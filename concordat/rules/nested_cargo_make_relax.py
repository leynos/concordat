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
- a `cargo` command that compiles (`--no-run`, `build`, `check`, `fetch`) is
  safe;
- a declared warm-up goal may also run `cargo test --test <stem>` for its own
  builder's test binary, and nothing wider: no other target or package
  selector, and no argument reference whose Makefile value could add one.

Any other command keeps the heuristic's answer.
"""

from __future__ import annotations

import copy
import re
import typing as typ

from .makefile_expansion import (
    UNRESOLVED_MARK,
    Assignments,
    expand_readings,
    single_assignments,
)
from .nested_cargo_make_order import _TEST_COMMAND, may_run_tests
from .nested_cargo_scripts import command_words, script_commands

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .makefile_facts import MakeRule, MakeVariable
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
    "--workspace",
    "--all",
    "--exclude",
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
_REFERENCE: typ.Final = re.compile(r"\$[({](\w+)[)}]")
_FILTER_OUT: typ.Final = re.compile(r"filter-out\s+([^,)]*),")
_FLAG: typ.Final = re.compile(r"--[\w-]*")
_MAKE_WORD: typ.Final = re.compile(r"\bmake\b|\$\(MAKE\)|\$\{MAKE\}")
_TEST_BINARY: typ.Final = re.compile(r"(?:^|/)tests/([^/]+?)(?:\.rs|/.*)?$")


def builder_stem(path: str) -> str | None:
    """Return the integration-test target a builder file belongs to, if any."""
    found = _TEST_BINARY.search(path)
    return found.group(1) if found else None


def cargo_values(variables: cabc.Sequence[MakeVariable]) -> Assignments:
    """Return the Makefile's plain values, with `CARGO` read only when plain.

    Returns
    -------
    Assignments
        The substitutable variables. `CARGO` is `cargo` when unassigned, or
        assigned once to one plain word, and is absent otherwise.
    """
    assignments = single_assignments(variables)
    values = dict(assignments)
    value = values.pop("CARGO", None)
    is_plain = (
        value is not None and "$" not in value and _PLAIN_WORD.fullmatch(value.strip())
    )
    if "CARGO" not in assignments.assigned or is_plain:
        values["CARGO"] = "cargo"
    return Assignments(values, assignments.assigned)


def _is_bounded(names: cabc.Iterable[str], values: Assignments) -> bool:
    """Report whether the variables' Makefile values add no target selector.

    A variable the Makefile never assigns is environment data. One it assigns
    in a way the expansion cannot read may hold anything. Otherwise the
    literal flags in its value and in the variables it names are read, less
    those a `filter-out` removes.

    Returns
    -------
    bool
        True when no reachable value can select a target or package.
    """
    pending, seen, texts = list(names), set[str](), []
    while pending:
        name = pending.pop()
        if name in seen or name not in values.assigned:
            continue
        seen.add(name)
        if name not in values:
            return False
        texts.append(values[name])
        pending.extend(_REFERENCE.findall(values[name]))
    removed = {
        word
        for text in texts
        for hit in _FILTER_OUT.findall(text)
        for word in hit.split()
    }
    flags = {flag for text in texts for flag in _FLAG.findall(text)}
    return not (flags - removed) & _TARGET_SELECTORS


def _is_exact_test_run(words: list[str], stem: str) -> bool:
    """Report whether `cargo test` words select only the `--test <stem>` binary."""
    selected = [
        words[i + 1] if word == "--test" and i + 1 < len(words) else word[7:]
        for i, word in enumerate(words)
        if word == "--test" or word.startswith("--test=")
    ]
    named = {word.partition("=")[0] for word in words}
    return selected == [stem] and not _TARGET_SELECTORS & named


def _argument_references(text: str) -> list[str]:
    """Return the variables named after the `cargo` word, not in an env prefix."""
    found = re.search(r"(?:^|\s)cargo\s", text)
    return _REFERENCE.findall(text[found.end() :] if found else text)


def _has_redirection(words: list[str]) -> bool:
    """Report whether a word is a redirection, so `--no-run` may be a file name."""
    return any(word[:1] in "<>" or word[:2] in {"2>", "&>"} for word in words)


def _cargo_is_safe(
    text: str, words: list[str], stem: str | None, values: Assignments
) -> bool:
    """Report whether one `cargo` command certainly starts no tests."""
    if _has_redirection(words):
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
        and _is_exact_test_run(words, stem)
        and _is_bounded(_argument_references(text), values)
    )


def _command_is_safe(text: str, stem: str | None, values: Assignments) -> bool:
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
    return _cargo_is_safe(text, words, stem, values)


def line_is_safe(text: str, values: Assignments, stem: str | None) -> bool:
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
            _command_is_safe(command.text, stem, values)
            and not command.meaning.is_unreadable
            for command in script_commands(reading.text)
        )
        for reading in expand_readings(text, values)
    )


def _relaxed_rule(rule: MakeRule, values: Assignments, stem: str | None) -> MakeRule:
    """Return a copy of *rule* with each over-read recipe line cleared."""
    cleared = copy.deepcopy(rule)
    for recipe in cleared["recipes"]:
        text = recipe["text"]
        if may_run_tests(text) and line_is_safe(text, values, stem):
            recipe["text"] = "true"
    return cleared


def relaxed_index(
    index: Index, values: Assignments, allowed: cabc.Mapping[str, str]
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
    return {
        goal: [_relaxed_rule(rule, values, allowed.get(goal)) for rule in rules]
        for goal, rules in index.items()
    }
