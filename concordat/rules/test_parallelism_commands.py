"""Classify one shell command as a parallel or serial test or lint run.

The test-parallelism audit (TP-001, TP-002 and TP-004) judges commands, not
files: a `pytest` run with no worker count, a `cargo nextest` run pinned to one
thread, a `pylint` run with no `--jobs`. This module reads the words of one
simple command, as the shared lexer splits them, and says which of those it is.

A command that carries a word the expansion could not resolve is reported as
`unresolved` unless a resolved word already settles it, because the missing
word might be the very flag that turns parallelism on or off. The module
decides nothing about repositories: the envelope supplies the configuration
facts and the policy supplies the exemptions.
"""

from __future__ import annotations

import re
import typing as typ

from .interrogate_invocation import MAKE_PREFIXES
from .make_commands import command_start
from .makefile_expansion import SHELL_DOLLAR, UNRESOLVED_MARK

if typ.TYPE_CHECKING:
    import collections.abc as cabc

PARALLEL: typ.Final = "parallel"
SERIAL: typ.Final = "serial"
UNRESOLVED: typ.Final = "unresolved"

KIND_PYTEST: typ.Final = "pytest"
KIND_PYLINT: typ.Final = "pylint"
KIND_SERIAL_LANE: typ.Final = "serial-lane"

#: Text that names a test or lint run, so a line holding it that cannot be read
#: is evidence the audit lost rather than a line with no test on it.
RUNS_TESTS: typ.Final = re.compile(r"pytest|pylint|nextest|cargo\s+test|test-threads")

# A word that names the tool is not an invocation when it is an installation
# or a lookup of it, or the value of an option that selects a package.
_NOT_AN_INVOCATION: typ.Final = frozenset({
    "install",
    "add",
    "remove",
    "uninstall",
    "show",
    "list",
    "pip",
    "echo",
    "printf",
    "grep",
    "rg",
    "which",
    "type",
    "cat",
    "test",
    "[",
})
_PACKAGE_OPTIONS: typ.Final = frozenset({
    "--with",
    "--from",
    "-w",
    "--with-editable",
    "--with-requirements",
    "--requirement",
    "-r",
})
_SERIAL_ENVIRONMENT: typ.Final = re.compile(
    r"^(?:NEXTEST_TEST_THREADS|RUST_TEST_THREADS)=1$"
)
_ASSIGNMENT: typ.Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WORKERS_ATTACHED: typ.Final = re.compile(r"^-n(?P<count>\S+)$")
_WORKERS_LONG: typ.Final = re.compile(r"^--numprocesses=(?P<count>.*)$")
_JOBS_ATTACHED: typ.Final = re.compile(r"^-j(?P<count>\S+)$")
_JOBS_LONG: typ.Final = re.compile(r"^--jobs=(?P<count>.*)$")
_RUNNERS: typ.Final = ("nextest", "cargo-nextest")


class Use(typ.TypedDict):
    """One command that runs tests or the linter, and how parallel it is."""

    kind: str
    site: str
    source: str
    command: str
    state: str
    detail: str


def strip_prefixes(word: str) -> str:
    """Return *word* without the leading Make recipe prefixes (`@`, `-`, `+`)."""
    return word.lstrip(MAKE_PREFIXES)


def is_unresolved(word: str) -> bool:
    """Return whether *word* holds a reference the expansion left unresolved."""
    return UNRESOLVED_MARK in word or SHELL_DOLLAR in word or word.startswith("$")


def _environment(words: list[str]) -> dict[str, str]:
    """Return the `NAME=value` words before the command word."""
    start = command_start(words)
    found: dict[str, str] = {}
    for word in words[:start]:
        text = strip_prefixes(word)
        if _ASSIGNMENT.match(text):
            name, _, value = text.partition("=")
            found[name] = value
    return found


def _arguments(words: list[str]) -> list[str]:
    """Return the command word and its arguments, past any environment words."""
    start = command_start(words)
    rest = words[start:]
    if rest:
        rest = [strip_prefixes(rest[0]), *rest[1:]]
    return rest


def _tool_index(arguments: list[str], name: str) -> int | None:
    """Return where *arguments* run the tool *name*, or ``None``.

    The tool is its own word, or the module after `-m`, and is not the value of
    an option that selects a package (`uv run --with pytest ...`).

    Returns
    -------
    int | None
        The index of the tool's word, or ``None`` when the command is not a
        run of it.
    """
    for index, word in enumerate(arguments):
        previous = arguments[index - 1] if index else ""
        if previous in _PACKAGE_OPTIONS:
            continue
        base = word.rsplit("/", 1)[-1]
        if base == name or (previous == "-m" and word == name):
            # Only a word before the tool makes it an install or a lookup: the
            # tool's own arguments may be `test` or `list`.
            if any(before in _NOT_AN_INVOCATION for before in arguments[:index]):
                return None
            return index
    return None


def _count_state(count: str) -> str:
    """Return whether a worker or job count means parallel, serial or unknown."""
    if is_unresolved(count):
        return UNRESOLVED
    if count in {"auto", "logical"}:
        return PARALLEL
    if count.isdigit():
        return PARALLEL if int(count) > 1 else SERIAL
    return UNRESOLVED


def _flag_value(
    arguments: list[str],
    index: int,
    *,
    short: str,
    attached: re.Pattern[str],
    long_name: str,
    long_form: re.Pattern[str],
) -> str | None:
    """Return the count a flag at *index* gives, or ``None`` if it is not one."""
    word = arguments[index]
    following = arguments[index + 1] if index + 1 < len(arguments) else ""
    for plain, pattern in ((short, attached), (long_name, long_form)):
        if word == plain:
            return following or UNRESOLVED_MARK
        matched = pattern.match(word)
        if matched is not None:
            return matched.group("count")
    return None


def _worker_states(arguments: list[str]) -> list[str]:
    """Return the state every `-n` or `--numprocesses` flag gives."""
    states: list[str] = []
    for index, word in enumerate(arguments):
        count = _flag_value(
            arguments,
            index,
            short="-n",
            attached=_WORKERS_ATTACHED,
            long_name="--numprocesses",
            long_form=_WORKERS_LONG,
        )
        if count is not None:
            states.append(_count_state(count))
        elif (word == "no:xdist" and index > 0 and arguments[index - 1] == "-p") or (
            word == "-pno:xdist"
        ):
            states.append(SERIAL)
    return states


def _combine(states: cabc.Sequence[str], arguments: list[str]) -> tuple[str, str]:
    """Return the verdict and why for the flags found among *arguments*.

    An explicit serial flag wins, then a parallel one. Otherwise a word the
    expansion could not resolve might have been either, so the verdict is
    unresolved; only a command with neither is serial.

    Returns
    -------
    tuple[str, str]
        The state and the reason for it.
    """
    if SERIAL in states:
        return SERIAL, "an explicit single-worker or no-xdist flag"
    if PARALLEL in states:
        return PARALLEL, "a worker count"
    if UNRESOLVED in states or any(is_unresolved(word) for word in arguments):
        return UNRESOLVED, "a word the audit could not resolve"
    return SERIAL, "no worker count"


def classify_pytest(
    words: list[str], *, config_parallel: bool, addopts: str = ""
) -> tuple[str, str] | None:
    """Return the state of a pytest run, or ``None`` if *words* is not one.

    *config_parallel* says the repository's pytest configuration puts `-n` in
    `addopts`; *addopts* is a `PYTEST_ADDOPTS` value from the step's
    environment.

    Returns
    -------
    tuple[str, str] | None
        The state (`parallel`, `serial` or `unresolved`) and the reason.
    """
    arguments = _arguments(words)
    index = _tool_index(arguments, "pytest")
    if index is None:
        index = _tool_index(arguments, "py.test")
    if index is None:
        return None
    environment = _environment(words)
    # A command-level `PYTEST_ADDOPTS=` replaces the step's value, even empty.
    command_addopts = environment.get("PYTEST_ADDOPTS", addopts)
    combined = [*arguments[index + 1 :], *command_addopts.split()]
    state, why = _combine(_worker_states(combined), combined)
    if state == SERIAL and config_parallel and why == "no worker count":
        return PARALLEL, "the pytest configuration's addopts"
    return state, why


def _job_states(arguments: list[str]) -> list[str]:
    """Return the state every `-j` or `--jobs` flag gives."""
    states: list[str] = []
    for index in range(len(arguments)):
        count = _flag_value(
            arguments,
            index,
            short="-j",
            attached=_JOBS_ATTACHED,
            long_name="--jobs",
            long_form=_JOBS_LONG,
        )
        if count is None:
            continue
        states.append(PARALLEL if count == "0" else _count_state(count))
    return states


def classify_pylint(words: list[str], *, config_jobs: bool) -> tuple[str, str] | None:
    """Return the state of a pylint run, or ``None`` if *words* is not one.

    A run with no `--jobs` is serial unless the repository's pylint
    configuration sets `jobs` (*config_jobs*). `--jobs 0` means one worker per
    CPU.

    Returns
    -------
    tuple[str, str] | None
        The state and the reason.
    """
    arguments = _arguments(words)
    index = _tool_index(arguments, "pylint")
    if index is None:
        return None
    rest = arguments[index + 1 :]
    state, why = _combine(_job_states(rest), rest)
    if state == SERIAL and why == "no worker count":
        if config_jobs:
            return PARALLEL, "the pylint configuration's jobs setting"
        return SERIAL, "no --jobs flag and no jobs setting"
    return state, why


def _thread_flag(arguments: list[str]) -> str | None:
    """Return the serial-thread flag *arguments* carry, or ``None``."""
    is_nextest = any(word.rsplit("/", 1)[-1] in _RUNNERS for word in arguments)
    names = ("--test-threads",) + (("-j",) if is_nextest else ())
    for index, word in enumerate(arguments):
        for name in names:
            if word == f"{name}=1" or (name == "-j" and word == "-j1"):
                return f"{name}=1"
            following = arguments[index + 1] if index + 1 < len(arguments) else ""
            if word == name and following == "1":
                return f"{name} 1"
    return None


def serial_lane(words: list[str]) -> str | None:
    """Return what pins a test run to one thread, or ``None``.

    Recognised: `--test-threads=1` (or `--test-threads 1`) on any command, `-j 1`
    on a `cargo nextest` command, and `NEXTEST_TEST_THREADS=1` or
    `RUST_TEST_THREADS=1` as an environment word.

    Returns
    -------
    str | None
        The flag or environment word found, or ``None`` for a command with no
        single-thread cap.
    """
    for word in words:
        text = strip_prefixes(word)
        if _SERIAL_ENVIRONMENT.match(text):
            return text
    return _thread_flag(_arguments(words))


class Config(typ.NamedTuple):
    """What the repository's tool configuration says about parallelism."""

    pytest_parallel: bool
    pylint_jobs: bool


def uses_in(
    segments: list[list[str]],
    *,
    site: str,
    source: str,
    config: Config,
    addopts: str = "",
) -> list[Use]:
    """Return every test or lint run among the simple commands *segments*.

    *site* names the place a policy exemption can cover, *source* where the
    command was read, and *addopts* a `PYTEST_ADDOPTS` value that the step's
    environment sets for all of its commands.

    Returns
    -------
    list[Use]
        One entry per recognised command, in order.
    """
    found: list[Use] = []
    for words in segments:
        shown = [strip_prefixes(words[0]), *words[1:]] if words else []
        command = " ".join(shown).replace(UNRESOLVED_MARK, "$?")
        base: dict[str, str] = {"site": site, "source": source, "command": command}
        verdicts = (
            (
                KIND_PYTEST,
                classify_pytest(
                    words, config_parallel=config.pytest_parallel, addopts=addopts
                ),
            ),
            (KIND_PYLINT, classify_pylint(words, config_jobs=config.pylint_jobs)),
        )
        found.extend(
            typ.cast("Use", {**base, "kind": kind, "state": state, "detail": why})
            for kind, verdict in verdicts
            if verdict is not None
            for state, why in [verdict]
        )
        lane = serial_lane(words)
        if lane is not None:
            found.append(
                typ.cast(
                    "Use",
                    {**base, "kind": KIND_SERIAL_LANE, "state": SERIAL, "detail": lane},
                )
            )
    return found
