"""Attribute a call to the command it is made on, from masked text alone.

One statement can mention several commands, so an argument or a launch counts
only when its method is called on the command under study:
`other.arg("build")` and `command.env("P", other.output())` are not this
command's. The receiver is read backwards from the method call, through any
chained calls, to the name the chain starts on.

A name reached through a `.` or a `::` is a field or a path item, not the
command's own binding (`holder.command.arg(..)`, `support::command.arg(..)`),
so it is declined rather than guessed, however much whitespace sits around the
separator; a name called as a namespace (`command::factory().arg(..)`) is
declined in the same way, because the path root is a type or module rather than
the binding. A single colon is not a separator: `Result { status: command }`
is a field initializer whose value is the command, so the binding keeps its
arguments there. So is a receiver that is not a plain name
(`(&command).arg(..)`, `build().arg(..)`). Grouping parentheses around a chain
are transparent, so `(Command::new(..).arg(..)).status()` and
`(command).arg(..)` reach the same receiver, while a group holding an
operator or comma stays declined. `Command::new(..)` is the one chain
a command that is never bound to a name can be called on, so the constructor
counts as the command's own receiver -- but only when `Command` is reached
through `::`, and a path before it (`std::process::Command::new(..)`) is part
of the type rather than another value. Two constructors in one expression
(`Command::new("cargo").env("X", Command::new("git").status())`) are two
different commands, so the constructor is identified by the offset of its
`Command` identifier and matched against the command under review's own: a
nested constructor's calls are another command's. A bare `Command` receiver is
an ordinary name the caller may have bound (`fn probe(Command: &mut
Command)`), so it counts only when that is the binding under study, as it is
for `let mut Command = Command::new(..)`.

A launch is the command's `.status()`, `.output()` or `.spawn()`, with or
without whitespace on either side of the dot or before the parenthesis, since
Rust allows `command . status ()`. A nested constructor's launch
(`Command::new("git").status()`) is not the command's, so it does not end the
read before a later flag or launch.

A statement that calls the command is also the only place its block depth can
be read: the chain's text before the call says which blocks the call sits in,
which decides whether its flag runs on every path.
"""

from __future__ import annotations

import re
import typing as typ

from .rust_source import scan_balanced

LAUNCH: typ.Final = re.compile(r"\.\s*(?:status|output|spawn)\s*\(")
# One call on a named command, from its last receiver pivot (or the start of
# the statement) to the method call itself: `command.x().y(z).w(..)`, and
# `command.arg("build").status()` in the same form.
_CHAIN: typ.Final = re.compile(
    r"(?P<before>(?:\)|\]|\})?[^;]*?)"
    # A name reached through a field is a method call, but a range operator's
    # trailing dots (`0..command.arg(..)`) leave the name a plain operand, so
    # only a dot that is not itself preceded by a dot is a separator.
    r"(?<![\w])(?<![^.]\.)(?P<name>\w+)\s*\.\s*(?P<method>\w+)\s*\("
)
_OPENERS: typ.Final = {")": "(", "]": "[", "}": "{"}
# The `Command::new(..)` namespace, kept apart from a plain name because the
# caller may have bound a value called `Command` (`let mut Command = ..`). No
# Rust identifier can contain a NUL, so the two never collide.
_CONSTRUCTOR: typ.Final = "\0Command"


def _reached_through_separator(before: str) -> bool:
    """Report whether the text before a name ends in a field or path separator.

    A single colon is not a separator. Rust writes a struct field initializer as
    `field: value`, so `Settings { status: command }` passes the command as a
    value and the binding still owns the call. A path separator is the two
    adjacent colons of `support::command`, which may be spaced away from the
    name it qualifies. A range operator (`0..command`) also ends in dots, but
    it leaves the name a plain receiver rather than a field of the range.

    Returns
    -------
    bool
        True when the text ends in `.` or `::`, but not in a range operator.
    """
    before = before.rstrip()
    if before.endswith(("..", "..=")):
        return False
    return before.endswith((".", "::"))


def _matching_opener(masked: str, closer_at: int) -> int | None:
    """Return the offset of the bracket that opens the one at *closer_at*.

    Returns
    -------
    int | None
        The opener's offset, or None when the text is unbalanced.
    """
    closer = masked[closer_at]
    opened = _OPENERS[closer]
    depth = 0
    for index in range(closer_at, -1, -1):
        if masked[index] == closer:
            depth += 1
        elif masked[index] == opened:
            depth -= 1
            if depth == 0:
                return index
    return None


def _skip_space(masked: str, index: int) -> int:
    """Return the offset of the last non-space at or before *index*.

    Returns
    -------
    int
        The non-space offset, or -1 when only spaces precede *index*.
    """
    while index >= 0 and masked[index].isspace():
        index -= 1
    return index


class Receiver(typ.NamedTuple):
    """The name a call is chained on, and its constructor's offset.

    *root* is the name the chain starts at, or :data:`_CONSTRUCTOR` when it
    starts at a `Command::new(..)` chain. *constructor* is the offset of the
    `Command` identifier the chain starts at, so two constructors in one
    expression are told apart, or None when the chain starts at a plain name.
    """

    root: str
    constructor: int | None


def _opens_a_group(masked: str, opener: int) -> bool:
    """Report whether the `(` at *opener* groups an expression rather than calls.

    A call or macro parenthesis follows a name, a closing bracket or a `!`
    (`consume(..)`, `items[0](..)`, `debug!(..)`); any other `(` groups the
    expression inside, which is the same receiver once unwrapped.

    Returns
    -------
    bool
        True when the parenthesis groups an expression.
    """
    before = _skip_space(masked, opener - 1)
    return before < 0 or not (masked[before].isalnum() or masked[before] in "_)!]}>")


def _group_is_chain(masked: str, opener: int, closer: int) -> bool:
    """Report whether the group at *opener*..*closer* holds one receiver chain.

    Grouping parentheses around a command chain
    (`(Command::new("cargo").arg("build"))`) leave the same receiver, while a
    group holding an operator or comma (`(&command)`, `(a, command)`) is a
    different value, so only a chain's own words are accepted at the group's
    top level. A nested call parenthesis may hold anything, because its
    arguments are part of the chain.

    Returns
    -------
    bool
        True when the group's top level has only a chain's tokens.
    """
    seen_name = False
    index = opener + 1
    while index < closer:
        char = masked[index]
        if char in "([{":
            closed = scan_balanced(masked, index)
            if closed is None or closed > closer:
                return False
            if (
                char == "("
                and _opens_a_group(masked, index)
                and not _group_is_chain(masked, index, closed - 1)
            ):
                return False
            seen_name = True
            index = closed
            continue
        if char in ")]}":
            return False
        if char.isalnum() or char in "_.:":
            seen_name = seen_name or char.isalnum() or char == "_"
            index += 1
            continue
        if char.isspace():
            index += 1
            continue
        return False
    return seen_name


def grouped_origin(masked: str, start: int) -> int:
    """Return where the expression whose chain starts at *start* begins.

    A command chain written inside grouping parentheses
    (`(Command::new("cargo").arg("build")).status()`) must be read with its
    opening parentheses, or the receiver scan meets a `)` with no opener in
    the window. Only grouping parentheses count: the parenthesis of a call or
    macro enclosing the chain (`consume(Command::new(..))`) makes the outer
    call the receiver, so it is not included.

    Returns
    -------
    int
        The offset of the outermost grouping parenthesis, or *start*.
    """
    origin = start
    index = origin - 1
    while True:
        while index >= 0 and masked[index].isspace():
            index -= 1
        if index < 0 or masked[index] != "(" or not _opens_a_group(masked, index):
            return origin
        origin = index
        index = origin - 1


def _receiver_of(masked: str, at: int) -> Receiver | None:
    """Return the name the method call at *at* is chained on.

    `command.arg(..)` is called on `command`, and
    `Command::new("cargo").arg(..)` on the constructor, however many calls sit
    between. A receiver reached through `.` or `::` names a field or a path
    item rather than the command's binding, so it is declined: the flag or
    launch belongs to some other value. A path root is declined too, unless it
    is the `Command` namespace itself, because `command::factory().arg(..)`
    calls a function on a type or module rather than on the binding. Only a
    `Command` reached through `::` is that namespace, and it is reported as
    :data:`_CONSTRUCTOR` with the offset of the `Command` identifier that
    starts the chain: another constructor in the same expression
    (`Command::new("cargo").env("X", Command::new("git").status())`) is a
    different command, so the two are told apart by where they start. A name
    before the constructor in the path (`std::process::Command::new(..)`)
    does not change which type it is. A bare `Command` is an ordinary name the
    caller may have bound (`fn probe(Command: &mut Command)`, or `let mut
    Command = Command::new(..)`), so it is reported like any other name and
    matched against the binding under study. Rust allows whitespace around `.`
    and `::`, so `holder . command` is read the same way as `holder.command`;
    a single colon is a field initializer, not a separator, so
    `Settings { status: command }` keeps the binding.

    Grouping parentheses around a chain are transparent: the scan steps inside
    a grouping parenthesis (`(Command::new("cargo").arg("build")).status()`)
    and reads the chain's own receiver, so the constructor's offset is still
    matched against the one under review. A group holding an operator or comma
    (`(&command).arg(..)`, `(a, command).arg(..)`) is declined.

    Returns
    -------
    Receiver | None
        The receiver's name and constructor offset, or None when the text does
        not name a plain one.
    """
    index = at - 1
    through_path = False
    while index >= 0:
        # Rust allows whitespace around `.` and `::`, so a separator may be
        # spaced away from the name on either side of it.
        index = _skip_space(masked, index)
        if index < 0:
            return None
        char = masked[index]
        if char in ")]}":
            opener = _matching_opener(masked, index)
            if opener is None:
                return None
            if (
                char == ")"
                and _opens_a_group(masked, opener)
                and _group_is_chain(masked, opener, index)
            ):
                # Grouping parentheses leave the expression inside as the
                # receiver, so read the group's content as the same chain.
                index -= 1
                continue
            index = _skip_space(masked, opener - 1)
            end = index
            while index >= 0 and (masked[index].isalnum() or masked[index] == "_"):
                index -= 1
            if index == end:
                return None
            continue
        if char == ":" and index > 0 and masked[index - 1] == ":":
            through_path = True
            index -= 2
            continue
        if char == ".":
            index -= 1
            continue
        end = index
        while index >= 0 and (masked[index].isalnum() or masked[index] == "_"):
            index -= 1
        if index == end:
            return None
        # The separator that reaches a field or a path item may be spaced away
        # from the name it qualifies, so the whitespace before it is skipped
        # before the name is accepted as the command's own.
        before = _skip_space(masked, index)
        # A range operator's trailing dots leave the name a plain operand, so
        # only a dot that is not itself preceded by a dot is a field separator.
        field = (
            before >= 0
            and masked[before] == "."
            and not (before > 0 and masked[before - 1] == ".")
        )
        qualified = before > 0 and masked[before] == ":" and masked[before - 1] == ":"
        if field:
            return None
        name = masked[index + 1 : end + 1]
        if through_path:
            # `std::process::Command::new(..)` is the constructor, and it is
            # the only path root that is this command's own receiver. The
            # path before the name is part of the type, not another value.
            return Receiver(_CONSTRUCTOR, index + 1) if name == "Command" else None
        if qualified:
            return None
        return Receiver(name, None)
    return None


def owns_call(masked: str, at: int, name: str | None, constructor: int | None) -> bool:
    """Report whether the call at *at* is made on the command under study.

    A command that is not bound to a name is only ever the `Command::new(..)`
    chain being built, so the constructor is its owner. A bound command is
    called by its binding, and its own construction chain stays its first
    statement. Another command in the same expression (`other.arg("build")`)
    belongs to neither, so its arguments are not read as this command's. A
    constructor is the command's own only when it starts at *constructor*, the
    offset of the command under review's own `Command::new(..)`: a nested
    `Command::new("git")` inside the command's argument is a different
    command's chain, and its launch must not end the read.

    Returns
    -------
    bool
        True when the receiver is the command's name or its own constructor.
    """
    receiver = _receiver_of(masked, at)
    if receiver is None:
        return False
    if receiver.root == _CONSTRUCTOR:
        return constructor is not None and receiver.constructor == constructor
    return name is not None and receiver.root == name


def _statement_end(masked: str, start: int, end: int) -> int:
    """Return where the statement at *start* ends: its top-level `;` or *end*.

    Returns
    -------
    int
        The offset of the statement's terminating `;`, or *end* when it has
        none within the window.
    """
    depth = 0
    for index in range(start, end):
        match masked[index]:
            case "(" | "[" | "{":
                depth += 1
            case ")" | "]" | "}":
                depth -= 1
            case ";" if depth == 0:
                return index
    return end


def call_chains(masked: str, start: int, end: int) -> typ.Iterator[re.Match[str]]:
    """Yield every call chain the statement at *start* makes, in source order.

    A statement can mention several commands (`(other.get_program(),
    command.arg("build").status())`), so every chain is offered rather than
    only the one the statement opens with; the later elements still run.

    Yields
    ------
    re.Match[str]
        One match per `name.method(..)` chain in the statement.
    """
    yield from _CHAIN.finditer(masked, start, _statement_end(masked, start, end))


def owns_chain(chain: re.Match[str], name: str | None) -> bool:
    """Report whether *chain* calls the command bound to *name*.

    The chain's text before the name is kept as `before`, so a name reached
    through a `.` or a `::` (`support::command.arg(..)`, `holder . command`) is
    declined here too, even when it spells the binding's own name. A single
    colon is a field initializer, so `Settings { status: command.arg(..) }`
    keeps the binding. A `Command` root is the constructor when the method is
    `new` and the name is not a field (`std::process::Command::new(..)` is the
    type, `holder.Command::new(..)` another value); `Command.anything(..)`
    names whatever the caller bound to `Command`, so it matches only when that
    binding is the command under study.

    Returns
    -------
    bool
        True for the command's own name or for `Command::new(..)`, reached
        without a field separator.
    """
    if chain["name"] == "Command" and chain["method"] == "new":
        return not chain["before"].rstrip().endswith(".")
    if _reached_through_separator(chain["before"]):
        return False
    return chain["name"] == name


def reaches_through(masked: str, at: int) -> bool:
    """Report whether the name at *at* is reached through `::` or a `.`.

    Rust allows whitespace around both separators, so `support:: configure(..)`
    is a path call and `harness . configure(..)` is a method call; neither can
    be a free function of the current file, however the call is spaced. A range
    operator (`0..configure(..)`) ends in a dot too, but it makes the name a
    plain operand rather than a field of the range.

    Returns
    -------
    bool
        True when the preceding non-whitespace character is a separator.
    """
    index = at - 1
    while index >= 0 and masked[index].isspace():
        index -= 1
    if index < 0:
        return False
    if masked[index] == ".":
        return not (index > 0 and masked[index - 1] == ".")
    return index > 0 and masked[index] == ":" and masked[index - 1] == ":"


def launch_at(
    masked: str, start: int, end: int, name: str | None, constructor: int | None
) -> int | None:
    """Return the offset of the first launch the command itself makes.

    A launch reached through another receiver (`other.status()`, or
    `command.env("P", other.output())`) belongs to something else, so it does
    not end the arguments of the command under study. So does a launch on a
    nested constructor (`command.env("P", Command::new("git").status())`),
    which is found by matching the constructor's offset rather than by the
    shared namespace.

    Returns
    -------
    int | None
        The offset of the launch's method name, or None when the command is
        not launched in the statement.
    """
    for found in LAUNCH.finditer(masked, start, end):
        if owns_call(masked, found.start(), name, constructor):
            return found.start()
    return None
