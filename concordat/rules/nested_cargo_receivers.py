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
`(command).arg(..)` reach the same receiver, and so is a grouping parenthesis
after an expression keyword (`return (command).status()`), while a call's own
parenthesis around the name (`consume(command).status()`) is another value and
a group holding an operator or comma stays declined. `Command::new(..)` is the
one chain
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
    r"(?<![\w])(?<![^.]\.)(?P<name>\w+)\s*(?P<group>\))?\s*\.\s*"
    r"(?P<method>\w+)\s*\("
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
        depth += masked[index] == closer
        depth -= masked[index] == opened
        if depth == 0:
            return index
    return None


def _is_word_char(char: str) -> bool:
    """Report whether *char* can sit inside a Rust identifier."""
    return char.isalnum() or char == "_"


def _identifier_start(masked: str, end: int) -> int | None:
    """Return the offset of the identifier starting the word ending at *end*.

    Returns
    -------
    int | None
        The identifier's first offset, or None when *end* is not a word
        character.
    """
    index = end
    while index >= 0 and _is_word_char(masked[index]):
        index -= 1
    return None if index == end else index + 1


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


# Keywords that start an expression rather than call anything, so a `(` after
# one groups the expression it holds (`return (Command::new(..))`) the way a
# `(` after an operator does. A callable name may spell any other word, so it
# keeps its parenthesis as a call (`consume(command)`).
_GROUPING_KEYWORDS: typ.Final = frozenset({
    "as",
    "async",
    "await",
    "break",
    "const",
    "else",
    "for",
    "if",
    "in",
    "let",
    "loop",
    "match",
    "move",
    "mut",
    "ref",
    "return",
    "static",
    "unsafe",
    "while",
    "yield",
})


def _opens_a_group(masked: str, opener: int) -> bool:
    """Report whether the `(` at *opener* groups an expression rather than calls.

    A call or macro parenthesis follows a name, a closing bracket or a `!`
    (`consume(..)`, `items[0](..)`, `debug!(..)`); any other `(` groups the
    expression inside, which is the same receiver once unwrapped. A keyword
    that precedes an expression (`return (command)`) is not a callable name,
    so its parenthesis groups too, while a raw identifier spelling the same
    word (`r#return(..)`) is still a callable name.

    Returns
    -------
    bool
        True when the parenthesis groups an expression.
    """
    before = _skip_space(masked, opener - 1)
    if before < 0:
        return True
    if masked[before] in "_)!]}>":
        return False
    if not _is_word_char(masked[before]):
        return True
    start = _identifier_start(masked, before)
    if start is None or masked[start : before + 1] not in _GROUPING_KEYWORDS:
        return False
    # `r#return(..)` calls a function whose raw identifier happens to spell a
    # keyword; it is a callable name, not an expression-leading keyword.
    return not (start >= 2 and masked[start - 2 : start] == "r#")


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
            closed = _closed_bracket_within(masked, index, closer)
            if closed is None:
                return False
            seen_name = True
            index = closed
            continue
        if char in ")]}":
            return False
        if not _is_chain_char(char):
            return False
        seen_name = seen_name or _is_word_char(char)
        index += 1
    return seen_name


def _closed_bracket_within(masked: str, index: int, closer: int) -> int | None:
    """Return the close offset of a nested bracket that ends inside *closer*.

    Returns
    -------
    int | None
        The bracket's close offset when it closes before *closer* and any
        grouping parenthesis among the nesting holds one chain, else None.
    """
    closed = scan_balanced(masked, index)
    if closed is None or closed > closer:
        return None
    if not _nested_group_holds_chain(masked, index, closed):
        return None
    return closed


def _is_chain_char(char: str) -> bool:
    """Report whether *char* may sit at a grouped chain's top level.

    Returns
    -------
    bool
        True for a word character, a separator dot or colon, or whitespace.
    """
    return _is_word_char(char) or char in "_.:" or char.isspace()


def _nested_group_holds_chain(masked: str, opener: int, closed: int) -> bool:
    """Report whether a nested bracket holds a receiver chain when it groups.

    A call parenthesis's arguments may be anything, because they are part of
    the chain; a grouping parenthesis must itself hold a chain.

    Returns
    -------
    bool
        True when the bracket is not a grouping parenthesis, or its content is
        one receiver chain.
    """
    if masked[opener] != "(" or not _opens_a_group(masked, opener):
        return True
    return _group_is_chain(masked, opener, closed - 1)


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
    while (opener := _grouping_opener_before(masked, origin)) is not None:
        origin = opener
    return origin


def _grouping_opener_before(masked: str, origin: int) -> int | None:
    """Return the grouping `(` immediately before *origin*, if any.

    Returns
    -------
    int | None
        The offset of the grouping parenthesis, or None when the text before
        *origin* is not one.
    """
    index = _skip_space(masked, origin - 1)
    if index < 0:
        return None
    if masked[index] != "(":
        return None
    return index if _opens_a_group(masked, index) else None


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
    return _receiver_before(masked, at - 1, through_path=False)


def _receiver_before(masked: str, index: int, *, through_path: bool) -> Receiver | None:
    """Read the receiver the chain before *index* is called on.

    Rust allows whitespace around `.` and `::`, so a separator may be spaced
    away from the name on either side of it. Grouping parentheses step inside
    the group; any other bracket steps over the call's arguments to the
    callee; a separator steps over itself to the name before it.

    Returns
    -------
    Receiver | None
        The receiver, or None when the chain has no plain receiver.
    """
    index = _skip_space(masked, index)
    if index < 0:
        return None
    char = masked[index]
    if char in ")]}":
        before = _step_over_bracket(masked, index)
        return (
            None
            if before is None
            else _receiver_before(masked, before, through_path=through_path)
        )
    if _is_path_separator(masked, index):
        return _receiver_before(masked, index - 2, through_path=True)
    if char == ".":
        return _receiver_before(masked, index - 1, through_path=through_path)
    return _receiver_from_name(masked, index, through_path=through_path)


def _receiver_from_name(
    masked: str, end: int, *, through_path: bool
) -> Receiver | None:
    """Return the receiver of the identifier ending at *end*.

    Returns
    -------
    Receiver | None
        The receiver, or None when the name is declined or *end* does not end
        an identifier.
    """
    start = _identifier_start(masked, end)
    if start is None:
        return None
    return _named_receiver(
        masked, masked[start : end + 1], start, through_path=through_path
    )


def _step_over_bracket(masked: str, closer: int) -> int | None:
    """Return the scan offset before the bracket that closes at *closer*.

    A grouping parenthesis leaves the expression inside as the receiver, so
    the scan steps inside it and reads the group's content as the same chain.
    Any other bracket closes a call's arguments: the scan steps over the
    bracket and the callee's name before it, to read the chain the call was
    made on.

    Returns
    -------
    int | None
        The offset to resume scanning from, or None when the text is
        unbalanced or a call has no name.
    """
    if _is_grouped_chain(masked, closer):
        return closer - 1
    opener = _matching_opener(masked, closer)
    if opener is None:
        return None
    start = _identifier_start(masked, _skip_space(masked, opener - 1))
    return None if start is None else start - 1


def _is_grouped_chain(masked: str, closer: int) -> bool:
    """Report whether the `)` at *closer* wraps one receiver chain.

    Returns
    -------
    bool
        True when the closer's opener is a grouping parenthesis whose content
        is one receiver chain.
    """
    if masked[closer] != ")":
        return False
    opener = _matching_opener(masked, closer)
    if opener is None:
        return False
    if not _opens_a_group(masked, opener):
        return False
    return _group_is_chain(masked, opener, closer)


def _named_receiver(
    masked: str, name: str, start: int, *, through_path: bool
) -> Receiver | None:
    """Return the receiver a name ends the chain at.

    The separator that reaches a field or a path item may be spaced away from
    the name it qualifies, so the whitespace before it is skipped before the
    name is accepted as the command's own. A range operator's trailing dots
    leave the name a plain operand, so only a dot that is not itself preceded
    by a dot is a field separator.

    Returns
    -------
    Receiver | None
        The receiver, or None when the name is reached through a field or
        path separator, or a path root other than `Command`.
    """
    before = _skip_space(masked, start - 1)
    if _is_field_separator(masked, before):
        return None
    if through_path:
        # `std::process::Command::new(..)` is the constructor, and it is the
        # only path root that is this command's own receiver. The path before
        # the name is part of the type, not another value.
        return Receiver(_CONSTRUCTOR, start) if name == "Command" else None
    if _is_path_separator(masked, before):
        return None
    return Receiver(name, None)


def _is_field_separator(masked: str, before: int) -> bool:
    """Report whether the character at *before* is a field's dot.

    Returns
    -------
    bool
        True for a `.` that is not part of a range operator.
    """
    if before < 0 or masked[before] != ".":
        return False
    return not (before > 0 and masked[before - 1] == ".")


def _is_path_separator(masked: str, before: int) -> bool:
    """Report whether the text ending at *before* is a `::` separator.

    Returns
    -------
    bool
        True for two adjacent colons.
    """
    if before <= 0:
        return False
    return masked[before] == ":" and masked[before - 1] == ":"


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


def _close_groups_name(chain: re.Match[str]) -> bool:
    """Report whether the chain's receiver is a grouping parenthesis.

    A chain written as `(command).status()` or `return (command).status()`
    reaches the same receiver, but a call's own parenthesis
    (`consume(command).status()`) is not transparent: the outer call's result
    is another value. Only a grouping parenthesis around the name itself
    counts.

    Returns
    -------
    bool
        True when the `)` after the name closes a grouping parenthesis that
        holds the name alone.
    """
    masked = chain.string
    closer = chain.end("name")
    while closer < len(masked) and masked[closer].isspace():
        closer += 1
    if closer >= len(masked) or masked[closer] != ")":
        return False
    opener = _matching_opener(masked, closer)
    if opener is None or not _opens_a_group(masked, opener):
        return False
    return masked[opener + 1 : closer].strip() == chain["name"]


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
    if chain["group"] is not None and not _close_groups_name(chain):
        return False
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


class CommandTarget(typ.NamedTuple):
    """The command under study, named or built in place.

    Attributes
    ----------
    name:
        The binding the command is held in, or None when it is unbound.
    constructor:
        The offset of the command's own `Command` identifier when it is built
        in place, else None.
    """

    name: str | None
    constructor: int | None


def launch_at(masked: str, start: int, end: int, target: CommandTarget) -> int | None:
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
        if owns_call(masked, found.start(), target.name, target.constructor):
            return found.start()
    return None
