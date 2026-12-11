"""Read the cargo commands a Rust source builds, and the network they reach.

The nested-cargo rule needs to know which cargo runs a test starts and whether
each one can reach the network. The compiler alone decides that, so a command
is read from masked text — where a literal cannot look like a call — and its
arguments and environment from the original text, where the literal is still
there to be read.

A command is `offline` only when it carries `--frozen`, carries both
`--offline` and `--locked`, or sets `CARGO_NET_OFFLINE` to a value cargo reads
as true (`"1"` or `"true"`) itself. A command whose argument or environment
source is not a literal is `unresolved`, because the reader cannot see what it
passes — including a `CARGO_NET_OFFLINE` name whose value is not a literal. A
literal value that cargo reads as false is visible evidence that the command
may use the network, so it stays `online` rather than becoming unreadable.
Every other literal cargo command is `online`. The reader never reports
`offline` on a guess and never reports `online` on one.

`Command::env` keeps the last value given for a name, so a `CARGO_NET_OFFLINE`
assignment replaces any earlier one rather than adding to it. `env_remove` and
`env_clear` remove an earlier assignment rather than making a new one, so both
count as the latest operation on the name: a removal leaves the command
`online`, because cargo reads no offline variable from it. The reader therefore
tracks the *latest operation*, including a call site's own over a helper's, and
reports `offline` only when that last operation is still an assignment cargo
reads as true. An operation the reader cannot see — an unreadable list, an
unreadable name, an unreadable value — makes the command `unresolved`, because
it may be the one cargo obeys. `--frozen` is not revocable this way: no
argument and no environment variable turns it off, so it remains evidence
whatever an environment operation says.
"""

from __future__ import annotations

import dataclasses
import re
import typing as typ

from .nested_cargo_source import RustSource, enclosing_block
from .nested_cargo_text import environment_slots, string_literals
from .nested_cargo_variable_names import (
    OFFLINE_VARIABLE,
    is_other_variable,
    may_include_offline_variable,
)
from .rust_source import scan_balanced, skip_trivia

# Cargo reads this variable through its boolean parser, which accepts only `1`
# and `true`. Measured against cargo 1.99.1: `1` reported the offline-mode
# note that `--offline` prints, while `yes`, `on`, an empty value and `0` did
# not, so each of those leaves the network reachable.
_OFFLINE_VALUES: typ.Final = frozenset({"1", "true"})
# Flags that ask cargo, or the plugin it dispatches to, to identify itself or
# to print help. Both print and exit; neither builds anything, so neither can
# take the package-cache lock the rule exists to protect.
_PROBE_FLAGS: typ.Final = frozenset({"--version", "-V", "--help", "-h"})
ARGUMENT_METHODS: typ.Final = frozenset({"arg", "args"})
ENVIRONMENT_METHODS: typ.Final = frozenset({"env", "envs"})
# The methods that start the process. Each one runs the command with whatever
# it carries at that moment, so a flag or environment set afterwards cannot
# protect an earlier run.
EXECUTION_METHODS: typ.Final = frozenset({"status", "output", "spawn"})
# `env_remove` drops one variable and `env_clear` drops the lot. Both undo an
# earlier `env` assignment, so both belong in the offline ledger.
ENVIRONMENT_REMOVAL_METHODS: typ.Final = frozenset({"env_remove", "env_clear"})
ENVIRONMENT_CLEAR: typ.Final = "env_clear"
# The calls the target-directory reader replays, and the marker it reads for a
# call the reader could not see through.
TARGET_METHODS: typ.Final = (
    ARGUMENT_METHODS
    | ENVIRONMENT_METHODS
    | ENVIRONMENT_REMOVAL_METHODS
    | {"current_dir"}
)
# The two kinds of call the reader could not see through. An unseen environment
# operation may have set any variable, so it leaves a target unknown; an unseen
# argument list may only have hidden a subcommand or a `--target-dir` flag, and
# the target reader judges what it can read there.
UNSEEN_CALL: typ.Final = "unseen"
UNSEEN_ARGUMENTS: typ.Final = "unseen-arguments"
PROGRAM_FORM: typ.Final = "program"

COMMAND_NEW: typ.Final = re.compile(r"\bCommand\s*::\s*new\s*\(")
_RETURN_COMMAND: typ.Final = re.compile(r"->\s*(?:[A-Za-z_]\w*\s*::\s*)*Command\b")
_IDENTIFIER: typ.Final = re.compile(r"[A-Za-z_]\w*")
_ENV_MACRO: typ.Final = re.compile(r"(?:option_)?env!\s*\(")
_ENV_LOOKUP: typ.Final = re.compile(r"(?:(?:std\s*::\s*)?env\s*::\s*)?var(?:_os)?\s*\(")
_FIRST_STRING: typ.Final = re.compile(r'"((?:[^"\\]|\\.)*)"')
# The window ends at the `Command::new` call, so a path-qualified
# construction leaves `std::process::` between the `=` and the window's end.
# Accepting only whitespace there would miss the binding, and the `cmd.arg`
# calls collected through the name would be lost: a command that does carry
# `--frozen` would be read as online.
_LET_BINDING: typ.Final = re.compile(
    r"\blet\s+(?:mut\s+)?(?P<name>[A-Za-z_]\w*)\s*(?::[^=;]*)?=\s*"
    r"(?:::)?\s*(?:[A-Za-z_]\w*\s*::\s*)*$"
)
# A call written after a constructor's own parenthesis belongs to the
# constructor's chain (`.arg(..)`, `.status()`). Whitespace may sit around the
# dot and before the argument list.
_POSTFIX_CALL: typ.Final = re.compile(r"\s*\.\s*[A-Za-z_]\w*\s*\(")


def _constructor_chain(masked: str) -> tuple[int, int] | None:
    """Return the span of the first constructor in *masked* and its calls.

    A helper statement may build another command beside a use of the receiving
    parameter (`let _ = (Command::new("echo"), target.arg("build"));`). That
    command and the calls posted to it are not statements about the caller's
    command, but the rest of the statement still is, so the chain is dropped
    while the statement keeps its other operands in order.

    Returns
    -------
    tuple[int, int] | None
        The chain's start and exclusive end, or None when no constructor is
        written or its parenthesis never closes.
    """
    found = COMMAND_NEW.search(masked)
    if found is None:
        return None
    close = scan_balanced(masked, found.end() - 1)
    if close is None:
        return None
    while (call := _POSTFIX_CALL.match(masked, close)) is not None:
        ended = scan_balanced(masked, call.end() - 1)
        if ended is None:
            break
        close = ended
    return found.start(), close


def _rebinding(name: str) -> re.Pattern[str]:
    """Return a pattern matching a later `let` that replaces *name*'s value.

    Returns
    -------
    re.Pattern[str]
        The pattern, anchored on the binding rather than on a line end.
    """
    return re.compile(rf"\blet\s+(?:mut\s+)?{re.escape(name)}\s*(?::[^=;]*)?=")


def _handoff(name: str) -> re.Pattern[str]:
    """Return a pattern matching a mutable borrow of *name* passed to a call.

    `configure(&mut cmd)` is the only way the binding can reach a function that
    changes what cargo reads, so the borrow is the whole signal; the callee's
    body may live in another file. Taking `name` as a parameter keeps the
    pattern from matching an unrelated variable's borrow.

    Returns
    -------
    re.Pattern[str]
        The pattern, matching the borrow rather than the call around it.
    """
    return re.compile(rf"&\s*mut\s+{re.escape(name)}\b")


@dataclasses.dataclass(slots=True)
class CargoCommand:
    """One cargo command under construction, and the evidence it carries."""

    start: int
    form: str
    words: list[str | None] = dataclasses.field(default_factory=list)
    environment: list[str] = dataclasses.field(default_factory=list)
    # The latest operation on `CARGO_NET_OFFLINE`: True for an assignment cargo
    # reads as offline, False for one it does not (including `env_remove` of the
    # name and an `env_clear` that wipes it), None for an operation the reader
    # cannot see through — an unreadable list, an unreadable name, or a value it
    # cannot read. `has_offline_override` separates "the last operation said
    # online" from "nothing has touched the variable at all".
    #
    # This is a ledger of *operations*, not of assignments, because an
    # operation the reader cannot see may still be the one cargo obeys:
    # `.env("CARGO_NET_OFFLINE", "true").envs(extra)` is not proof of offline
    # mode when `extra` may set it back.
    offline_override: bool | None = None
    has_offline_override: bool = False
    # One entry per process this command starts, holding the evidence the
    # command carried at that moment. Reuse is ordinary Rust, and a flag added
    # after the first run must not be read back into it:
    # `cmd.arg("build"); cmd.status(); cmd.arg("--frozen"); cmd.status()`
    # starts one unprotected process and one protected one.
    executions: list[CargoCommand] = dataclasses.field(default_factory=list)
    # The builder calls that can decide where cargo builds, as `(method, source
    # text)` in source order, and `("unseen", "")` for an operation the reader
    # cannot see through. The target-directory reader replays them, because the
    # last write to a name wins and only the source text says what was written.
    calls: list[tuple[str, str]] = dataclasses.field(default_factory=list)
    # The source text of the program `Command::new` was given, which tells a
    # command that starts another program from one that starts cargo.
    program: str = ""

    def add_arguments(self, text: str) -> None:
        """Record `.arg(..)`/`.args(..)` text; an unreadable source is unknown."""
        words = string_literals(text)
        if words is None:
            self.words.append(None)
            return
        self.words.extend(words)

    def add_environment(self, text: str) -> None:
        """Record `.env(..)`/`.envs(..)` text and act on `CARGO_NET_OFFLINE`.

        The arguments are read positionally so that an unreadable value does not
        taint an unrelated name. `.env("CARGO_TARGET_DIR", directory)` says
        nothing about the network and must not make the command `unresolved`,
        while `.env(name, "true")` genuinely does hide whether the offline
        variable is set.

        Every operation replaces the last one, because that is what
        `Command::env` does with a repeated name — and an operation the reader
        cannot read through replaces it too, with an unknown answer. Treating
        the unknown as merely "uncertain" would leave an earlier `"true"` in
        place, and `command_state` answers `offline` before it answers
        `unresolved`.
        """
        pairs = _environment_pairs(text)
        if pairs is None:
            # The whole list is opaque and runs after everything before it, so
            # it may be the assignment cargo obeys.
            self._record_offline_operation(offline=None)
            return
        for key, value in pairs:
            if key is None:
                # The name is what decides whether this pair matters, and a
                # hidden name may be `CARGO_NET_OFFLINE`, so this pair replaces
                # the previous answer as an unknown one.
                self._record_offline_operation(offline=None)
                continue
            if key != OFFLINE_VARIABLE and not is_other_variable(key):
                # An escape or other letter case may spell the offline name.
                self._record_offline_operation(offline=None)
                continue
            self.environment.append(key)
            if key != OFFLINE_VARIABLE:
                continue
            if value is None:
                # The name is visible but the value is not, so whether this
                # pair turns offline mode on is genuinely unknown.
                self._record_offline_operation(offline=None)
                continue
            self._record_offline_operation(offline=value in _OFFLINE_VALUES)

    def remove_environment(self, method: str, text: str) -> None:
        """Record `env_remove(..)`/`env_clear(..)` and act on the offline name.

        Both remove whatever an earlier assignment set rather than setting it
        again, so the offline ledger records a definite "online" answer.
        `env_clear` takes no names and drops the whole environment, so it
        always does. An unreadable removal name is recorded as unknown, because
        it may name the offline variable.
        """
        if method == ENVIRONMENT_CLEAR:
            self._record_offline_operation(offline=False)
            return
        names = string_literals(text)
        if names is None:
            self._record_offline_operation(offline=None)
            return
        if OFFLINE_VARIABLE in names:
            self._record_offline_operation(offline=False)
        elif not all(is_other_variable(name) for name in names):
            self._record_offline_operation(offline=None)

    def mark_arguments_unknown(self, text: str = "") -> None:
        """Record an argument call the reader cannot see through.

        An unreadable word is where `command_state` stops trusting the argument
        list, so this is the same evidence an unparseable `.args(..)` leaves.
        *text* is the call's argument source when the reader has it (a call made
        on only some paths); a handoff to another function has none.
        """
        self.words.append(None)
        self.calls.append((UNSEEN_ARGUMENTS, text))

    def mark_environment_unknown(self, *, offline_unknown: bool = True) -> None:
        """Record an environment operation the reader cannot see through.

        A call made on only some paths may set `CARGO_NET_OFFLINE` again, and
        which path runs is exactly what the reader cannot tell. Recording an
        unknown operation is what stops an earlier assignment from being taken
        as the last word.

        Parameters
        ----------
        offline_unknown
            False when the call is known to name another variable. It may
            still have set that one, so the target reading stays unknown, but
            the offline answer an earlier assignment gave still stands.
        """
        if offline_unknown:
            self._record_offline_operation(offline=None)
        self.calls.append((UNSEEN_CALL, ""))

    def _record_offline_operation(self, *, offline: bool | None) -> None:
        """Make *offline* the answer the latest environment operation gives."""
        self.offline_override = offline
        self.has_offline_override = True

    def snapshot(self) -> CargoCommand:
        """Return the evidence this command carries now, for one execution.

        Returns
        -------
        CargoCommand
            A copy that no later call can change.
        """
        return dataclasses.replace(
            self,
            words=list(self.words),
            environment=list(self.environment),
            calls=list(self.calls),
            executions=[],
        )

    def absorb(self, definition: CargoCommand) -> None:
        """Take on the evidence a helper's own body establishes.

        A call site's own assignment runs after the helper returns, so it wins
        over the helper's: the helper's answer is taken only where the site
        says nothing about the variable itself. Every process the site starts
        reads the helper's arguments too, so each execution takes the evidence
        as well.
        """
        self._absorb_evidence(definition)
        for execution in self.executions:
            execution._absorb_evidence(definition)

    def _absorb_evidence(self, definition: CargoCommand) -> None:
        """Add a helper's arguments and environment to this evidence."""
        self.words[:0] = definition.words
        self.environment[:0] = definition.environment
        self.calls[:0] = definition.calls
        if not self.has_offline_override:
            self.offline_override = definition.offline_override
            self.has_offline_override = definition.has_offline_override


def first_literal(text: str) -> str | None:
    """Return the first double-quoted string's contents in *text*, or None."""
    found = _FIRST_STRING.search(text)
    return found.group(1) if found is not None else None


def _environment_pairs(text: str) -> list[tuple[str | None, str | None]] | None:
    """Return a `.env`/`.envs` argument list as name-value pairs, or None.

    Each slot is read on its own. A name the reader can see is reported even
    when the paired value is opaque, because only the name decides whether the
    pair matters: `.env("CARGO_TARGET_DIR", computed)` cannot make a command
    reach the network, while `.env(key, computed)` leaves the question open.

    Returns
    -------
    list[tuple[str | None, str | None]] | None
        One pair per variable, or None when the argument list is not a readable
        list of pairs at all.
    """
    slots = environment_slots(text)
    if slots is None:
        return None
    pairs: list[tuple[str | None, str | None]] = []
    for name_slot, value_slot in slots:
        name = string_literals(name_slot)
        value = string_literals(value_slot) if value_slot is not None else None
        pairs.append((name[0] if name else None, value[0] if value else None))
    return pairs


def _record(command: CargoCommand, method: str, text: str) -> None:
    """Record one collected call's argument text against *command*.

    A method that runs the command records the evidence the process reads at
    that point, because a flag or environment added afterwards cannot reach
    back to it. The builder methods that change what cargo reads are recorded
    on the ledger; every other method is stepped over.
    """
    if method in EXECUTION_METHODS:
        command.executions.append(command.snapshot())
        return
    if method in TARGET_METHODS:
        command.calls.append((method, text))
    if method in ARGUMENT_METHODS:
        command.add_arguments(text)
    elif method in ENVIRONMENT_METHODS:
        command.add_environment(text)
    elif method in ENVIRONMENT_REMOVAL_METHODS:
        command.remove_environment(method, text)


def follow_chain(
    source: RustSource, command: CargoCommand, index: int, *, conditional: bool = False
) -> int:
    """Collect `.arg`/`.args`/`.env`/`.envs` calls from *index*, returning the end.

    The call shapes are found in the masked text, where a literal cannot look
    like a call, and their arguments are read from the original text, where the
    literal is still there to be read.

    Parameters
    ----------
    source
        The file being read.
    command
        The command the calls are recorded against.
    index
        The offset to start reading at.
    conditional
        Record the calls as operations the reader cannot see rather than as
        evidence. A chain that runs on only some paths may or may not add the
        flag or the assignment, so the command it leaves behind is unknown.

    Returns
    -------
    int
        The index after the last chained call the reader consumed.
    """
    masked = source.masked
    while True:
        index = skip_trivia(masked, index)
        if index >= len(masked) or masked[index] != ".":
            return index
        name = _IDENTIFIER.match(masked, skip_trivia(masked, index + 1))
        if name is None:
            return index
        after = skip_trivia(masked, name.end())
        if after >= len(masked) or masked[after] != "(":
            index = name.end()
            continue
        close = scan_balanced(masked, after)
        if close is None:
            return index
        if conditional:
            _record_unseen([name.group()], command, source.text[after + 1 : close - 1])
        else:
            _record(command, name.group(), source.text[after + 1 : close - 1])
        index = close


def _cargo_form(masked_argument: str, original_argument: str) -> str | None:
    """Return the spawn form the `Command::new` argument names, or None.

    Returns
    -------
    str | None
        `command_new`, `env_cargo`, or None when the program is not cargo.
    """
    stripped = masked_argument.strip()
    if string_literals(original_argument) == ["cargo"]:
        return "command_new"
    if _ENV_MACRO.match(stripped) and first_literal(original_argument) == "CARGO":
        return "env_cargo"
    if _ENV_LOOKUP.match(stripped) and first_literal(original_argument) == "CARGO":
        return "env_cargo"
    return None


def _argument_span(masked: str, match: re.Match[str]) -> tuple[int, int]:
    """Return the span of a `Command::new` call's argument text.

    Returns
    -------
    tuple[int, int]
        The start and end offsets of the text inside the argument list.
    """
    open_paren = match.end() - 1
    close = scan_balanced(masked, open_paren)
    if close is None:
        return open_paren + 1, match.end()
    return open_paren + 1, close - 1


def bound_name(masked: str, offset: int) -> str | None:
    """Return the variable a construction at *offset* initialises, if any."""
    match = _LET_BINDING.search(masked, max(0, offset - 300), offset)
    return match.group("name") if match is not None else None


def collect_variable(
    source: RustSource,
    command: CargoCommand,
    name: str,
    start: int,
    end: int,
    block: tuple[int, int],
    pairs: list[tuple[int, int]],
) -> None:
    """Collect the calls a bound variable receives before it is rebound.

    A second `let` of the same name starts a new value, so a call after it
    belongs to that value rather than this one. Reading past the rebinding
    would credit this command with a flag set on another one — here, an
    offline flag on a command that is not cargo at all.

    A call in a block nested inside the binding's own block is not read either.
    `let mut cmd = Command::new("cargo"); if frozen { cmd.arg("--frozen"); }
    cmd.status()` carries the flag only when `frozen` holds, so recording it
    would classify the spawn `offline` on one path of two. Such a call is
    recorded as an operation the reader cannot see, which makes the command
    `unresolved` — but only when it could change what cargo reads, so a
    conditional `.status()` still leaves the evidence intact.

    A handoff such as `configure(&mut cmd)` is not a call on the binding, so
    the collector never sees what the callee sets. The arguments and the
    environment are therefore both recorded as unknown, because the callee may
    append `--frozen` or write `CARGO_NET_OFFLINE`. Without that, the spawn
    reads `online` and the rule reports NC-007 on a command that may be
    offline — an accusation from a guess, which this reader promises not to
    make.
    """
    rebinding = _rebinding(name).search(source.masked, start, end)
    if rebinding is not None:
        end = rebinding.start()
    pattern = re.compile(rf"\b{re.escape(name)}\s*\.")
    # A handoff marks the command unknown from the point in the source where it
    # appears. Applying it once after the loop would rewrite the evidence of an
    # execution that happened before the borrow, so a `cmd.status()` above
    # `configure(&mut cmd)` would be judged with a state the callee has not
    # had the chance to change yet.
    handoffs = [
        match.start() for match in _handoff(name).finditer(source.masked, start, end)
    ]
    applied = 0
    for match in pattern.finditer(source.masked, start, end):
        while applied < len(handoffs) and handoffs[applied] < match.start():
            command.mark_arguments_unknown()
            command.mark_environment_unknown()
            applied += 1
        index = match.end() - 1
        if enclosing_block(pairs, match.start()) == block:
            follow_chain(source, command, index)
        else:
            follow_chain(source, command, index, conditional=True)
    if applied < len(handoffs):
        command.mark_arguments_unknown()
        command.mark_environment_unknown()


def _record_unseen(
    methods: typ.Iterable[str], command: CargoCommand, text: str = ""
) -> None:
    """Record the calls in *methods* as operations the reader cannot see.

    An argument call appends an unreadable word, which is where
    `command_state` already stops trusting the argument list; an environment
    call or removal records an unknown entry in the offline ledger. A method
    that changes neither, such as `.status()`, is stepped over: the command
    cargo runs is the same either way. *text* is the call's argument source.
    """
    for method in methods:
        if method in ARGUMENT_METHODS:
            command.mark_arguments_unknown(text)
        elif method in ENVIRONMENT_METHODS or method in ENVIRONMENT_REMOVAL_METHODS:
            command.mark_environment_unknown(
                offline_unknown=_may_name_offline_variable(method, text)
            )


def _may_name_offline_variable(method: str, text: str) -> bool:
    """Report whether a call on some paths could touch the offline variable.

    Returns
    -------
    bool
        False only for `env` or `env_remove` naming plainly another variable.
    """
    pairs = _environment_pairs(text) if method == "env" else None
    if method == "env":
        return may_include_offline_variable(
            None if pairs is None else [key for key, _value in pairs]
        )
    return method != "env_remove" or may_include_offline_variable(string_literals(text))


def construction(
    source: RustSource,
    match: re.Match[str],
    pairs: list[tuple[int, int]],
    *,
    any_program: bool = False,
) -> CargoCommand | None:
    """Return the command one `Command::new` call builds, or None if not cargo.

    Parameters
    ----------
    source
        The file being read.
    match
        The `Command::new(` match.
    pairs
        The file's brace pairs.
    any_program
        Read a command that starts another program too, as form `program`. A
        test that runs `cargo-orthohelp` with `CARGO_TARGET_DIR` set builds
        through that program's own cargo, and the target it passes is the one
        that matters.

    Returns
    -------
    CargoCommand | None
        The command with its chain and bound-variable calls collected.
    """
    start, end = _argument_span(source.masked, match)
    form = _cargo_form(source.masked[start:end], source.text[start:end])
    form = form or (PROGRAM_FORM if any_program else None)
    if form is None:
        return None
    command = CargoCommand(
        start=match.start(), form=form, program=source.text[start:end].strip()
    )
    after = follow_chain(source, command, end + 1)
    block = enclosing_block(pairs, match.start())
    name = bound_name(source.masked, match.start())
    if block is not None and name is not None:
        collect_variable(source, command, name, after, block[1], block, pairs)
    return command


def has_cargo_construction(source: RustSource, start: int, end: int) -> bool:
    """Report whether a span holds a cargo `Command::new` call."""
    for match in COMMAND_NEW.finditer(source.masked, start, end):
        left, right = _argument_span(source.masked, match)
        if _cargo_form(source.masked[left:right], source.text[left:right]) is not None:
            return True
    return False


def helper_body(masked: str, match: re.Match[str]) -> tuple[str, int, int] | None:
    """Return a `fn ... -> Command` declaration's name and body span, if it is one.

    Returns
    -------
    tuple[str, int, int] | None
        The function name and the body's `(open, end)` span, or None.
    """
    close = scan_balanced(masked, match.end() - 1)
    if close is None:
        return None
    after = skip_trivia(masked, close)
    if not masked.startswith("->", after):
        return None
    returned = _RETURN_COMMAND.match(masked, after)
    if returned is None:
        return None
    start = skip_trivia(masked, returned.end())
    if start >= len(masked) or masked[start] != "{":
        return None
    end = scan_balanced(masked, start)
    if end is None:
        return None
    return match.group("name"), start, end


def unreached_helper(definition: CargoCommand) -> CargoCommand:
    """Return a helper definition marked as a spawn with an unreadable call site.

    A helper's call sites are looked up in the file that defines it, so a helper
    another file calls has none the reader can read. Whatever that call adds —
    an offline flag, an offline environment, neither — is invisible, and
    guessing either way would report a state the reader cannot establish.

    Returns
    -------
    CargoCommand
        The definition, recorded as a `helper` spawn with an unreadable
        argument list so that `command_state` answers `unresolved`.
    """
    definition.form = "helper"
    definition.mark_arguments_unknown()
    return definition


def command_state(command: CargoCommand) -> str | None:
    """Return the evidence state of *command*, or None when it cannot resolve.

    Offline evidence is only read from the words that precede any argument the
    reader could not see. An unreadable word may be `--`, which ends cargo's own
    flag list and hands every later word to the program it runs, so
    `cargo .args(extra).arg("--frozen")` is not proven offline by that
    `--frozen`. The reverse order is sound: cargo has already parsed a flag
    that comes before the unknown word. A call recorded as unseen — one made in
    a block nested inside the binding's own, which runs on only some paths — is
    unknown in the same way: it may add a word or an environment operation the
    reader never saw. A recorded `--frozen` still proves offline mode, because
    nothing revokes it, but a recorded offline *environment* does not, because
    the unseen call may run after it and write the variable again.

    Returns
    -------
    str | None
        `offline`, `online`, `unresolved`, or None for a version/help probe.
    """
    known = [word for word in command.words if isinstance(word, str)]
    if len(known) == len(command.words) and _is_probe(known):
        return None
    # The flags are independent of the environment: nothing the command can set
    # later revokes `--frozen`, so they prove offline mode on their own.
    if _offline_flags(_literal_prefix(command.words)):
        return "offline"
    if command.has_offline_override and command.offline_override is True:
        return "offline"
    if (command.has_offline_override and command.offline_override is None) or len(
        known
    ) != len(command.words):
        return "unresolved"
    return "online"


def _literal_prefix(words: list[str | None]) -> list[str]:
    """Return the words that occur before the first unreadable argument.

    Returns
    -------
    list[str]
        The literal prefix, empty when the first word is already unreadable.
    """
    prefix: list[str] = []
    for word in words:
        if word is None:
            break
        prefix.append(word)
    return prefix


def _is_probe(words: list[str]) -> bool:
    """Report whether a fully literal argument list only asks for version or help.

    Cargo prints its own version and exits for `cargo --version`. A subcommand
    it does not own is dispatched to a `cargo-<name>` plugin, which prints its
    own version for `cargo <name> --version`; theoremc probes for cargo-kani
    exactly that way. A built-in subcommand given `--version` rejects the flag
    and exits. None of these reads a manifest, a lock file or the network, so
    the probe is not a spawn the rule can judge.

    A version flag that carries a value is the exception: `cargo install
    --version 1.2.3` and `cargo add --version 1.2.3` are real work that reaches
    the registry, and excluding them would hide exactly the spawns this audit
    exists to find.

    `help` counts only as the first word. `cargo help` is cargo's own help,
    but `cargo run help` hands `help` to the binary under test and builds it
    first.

    Returns
    -------
    bool
        True when the command only asks cargo or a plugin who it is.
    """
    if words[:1] == ["help"]:
        return True
    # `help` anywhere else is an argument to the program cargo was asked to
    # run, so only the flags are worth scanning. A probe flag carries a value
    # only as the last word of its own option, so a following word that is not
    # another flag is that value and the command is real work.
    flags = words[: words.index("--")] if "--" in words else words
    return any(
        word in _PROBE_FLAGS
        and (index + 1 == len(flags) or flags[index + 1].startswith("-"))
        for index, word in enumerate(flags)
    )


def _offline_flags(known: list[str]) -> bool:
    """Report whether a command's literal flags prove it cannot reach the network.

    Words after `--` belong to the program cargo runs, not to cargo, so
    `cargo run -- --offline --locked` is not offline evidence: those flags
    reach the binary under test while cargo itself may still resolve crates.

    The caller passes only the words before the first unreadable argument;
    see `command_state` for why a later flag cannot be trusted.

    Parameters
    ----------
    known:
        The literal words of the argument list, in source order, ending at the
        first argument the reader could not read.

    Returns
    -------
    bool
        True when cargo's own flags rule the network out.
    """
    flags = known[: known.index("--")] if "--" in known else known
    return "--frozen" in flags or ("--offline" in flags and "--locked" in flags)
