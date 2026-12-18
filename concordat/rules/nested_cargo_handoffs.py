"""Read which statements and helper bodies add to one command.

A command's arguments are not always written beside its construction. They
follow it to the next constructor (`Command::new`, however its `::` is spaced)
or the next function item, and a command
bound to a name and handed to a helper is also read against that helper's
body. This module finds that window, resolves each handoff, and splices the
helper's statements in at the call site so a launch in either place ends the
arguments in the order they run.

A handoff the scan cannot attribute -- a helper defined twice, a call reached
through a path or method, a name a `use` item could import (a glob import names
none but could bring any in, and an import may name an inline module in the same
file as easily as another file, which the scan does not resolve), a helper whose
body names the caller's binding as well as its receiving parameter, a caller
binding that shadows the helper by `let` or `let ref`, by a parameter or by a
destructuring pattern (`let (configure,) = ..`, `let Hook(configure) = ..`), a
helper name bound by a parameter pattern (`fn run((configure,): ..)`,
`fn run(Callbacks { setup: configure }: ..)`), rebound by a closure's own
`|..|` list in any position (`|_: (), configure: fn(&mut Command)|`) or bound
by a `match` arm's pattern, a `const` or `static` item of that name, mutable
or not, in the caller's block or a block enclosing it (an item is in scope for
its whole block, so one declared after the call still shadows it, while a
`let` counts only from the end of its statement and an `if let` only inside
the block it guards, and an item in a nested block that does not hold the call
shadows nothing), a parameter reassigned or shadowed -- is
declined rather than guessed, because a false positive would demand
configuration from a repository that needs none. A call written inside a
closure body is declined as well: the body runs when the closure is called, not
where it is written, so `let deferred = |_| configure(&mut command);` adds
nothing to the command until the closure is invoked, which the scan does not
follow. The same holds for a helper's own parameter: a call on it inside a
closure body (`let _deferred = || { target.arg("build"); };`) or inside a
`match` arm whose pattern binds the parameter's name
(`Ok(target) => target.arg("build")`) is not the caller's command, so the
helper is declined at the statement that holds it. That arm binding holds for
the whole arm expression, so a closed call earlier in it
(`configure => noop() + configure(&mut command)`) does not end the arm. A
helper loop whose pattern rebinds the receiving parameter
(`for (target,) in [(other,)] { .. }`) makes its body another command's too, so
the read ends at the loop. An assignment to the parameter itself ends the read,
because later statements no longer see the caller's command, while an
assignment reached through a separator (`holder.target = ..`) moves that field
and ends nothing. A statement that builds another command keeps its other
operands: the constructor's chain is dropped and a use of the parameter beside
it is still read. A call the parameter makes inside the other constructor's
argument (`Command::new(target.arg("build").get_program())`) runs before that
constructor and is kept, while the other command's own calls are dropped. A call
whose own arguments contain a `return` or `?` may
leave the caller before the callee is entered, so its helper body is not read
at that call. A helper declared `async` is declined as well,
because its body runs only when the future is polled and not where the call is
written; so is an `async ||` closure header, which defers its body just as
`move ||` does. A `let` binding is read even
when its constructor begins on the next line, because Rust ends the name at the
`=` rather than at the line, and the name is found in the masked source, so a
comment between the `=` and the constructor is whitespace to the reader as well.
The parameters read are those of the innermost
function whose body holds the call, so a function item declared inside the
caller is not mistaken for its scope. A `return` in a helper is kept where it is
written. One inside a block ends only that path, so the statements after it are
wrapped in a block of their own and have the keyword blanked, because they run
only when the return was skipped -- including code that shares the return's
piece (`if skip { target.arg("main.rs"); return; } target.arg("--version")`),
whose tail runs only on the skipping path; one with no block open before it in
its piece ends every path, so the statements after it are dropped rather than
guarded, since nothing after an unconditional return runs. A later conditional
return is still read after an earlier one, so an unconditional return written
after it still ends the rest of the helper. A call that is the
return's own expression (`return target.arg("--help")`, and the same call
parenthesised) runs before control leaves, so the return statement itself stays
unconditional and only what follows it is guarded. The
expression ends only at a `;` at its own level or at a closer that ends a
bracket opened before the `return`, so brackets around the call do not make it
a statement after the return. A return moved after its block would end
every path instead, so the reader could not split the caller's runs there.
Guarding the tail rather than starting a new run at it is what keeps the
caller's own statements after the call on the returning path too. A spliced
fragment with no call on the parameter keeps its braces in the order it was
written, with the `else` between them, so the caller still sees which arm the
fragment belongs to rather than reading the arms as code that runs one after
the other. The reading is textual, and every boundary and brace is read from
the masked source, so a `;` or a `{` in a string moves nothing.

:mod:`concordat.rules.nested_cargo_shadows` answers the scope and shadow
questions a handoff raises -- which function body holds the call, and what else
the helper's name may denote there --
:mod:`concordat.rules.nested_cargo_returns` makes a helper's code after a
`return` conditional for the caller, and
:mod:`concordat.rules.nested_cargo_arguments` decides what the statements this
module returns mean.
"""

from __future__ import annotations

import bisect
import re
import typing as typ

from .nested_cargo_closures import inside_closure
from .nested_cargo_commands import COMMAND_NEW
from .nested_cargo_helper_bodies import _receiver_statements
from .nested_cargo_receivers import grouped_origin, reaches_through
from .nested_cargo_shadows import (
    FUNCTION_BOUNDARY,
    enclosing_start,
    imported,
    shadowed,
)
from .nested_cargo_syntax import (
    _body_span,
    _next_at_depth_zero,
    _parameter_at,
)
from .nested_cargo_window import RustFile, Window, _bound_name
from .rust_source import scan_balanced

# An argument that returns or propagates an error may leave the caller before
# the call is entered, so the callee's statements are not the call site's.
_DIVERGING: typ.Final = re.compile(r"\breturn\b|\?")
# An `async fn`'s body runs when its future is polled, not where the call is
# written. The other qualifiers may follow `async` in either order
# (`async unsafe fn`, `async extern "C" fn`), so they are read as a run.
_ASYNC: typ.Final = re.compile(r"\basync\s+(?:(?:unsafe|extern\s*\"[^\"]*\")\s+)*$")


def _argument_position(before: str | None) -> int | None:
    """Return the zero-based position of the bound command in a call.

    *before* is the text of the arguments that precede the command. A segment
    with a bracket, a block or a closure can hide a top-level comma, so its
    comma count is not trusted and the position is declined.

    Returns
    -------
    int | None
        The position, or None when the arguments before the command make it
        uncertain.
    """
    if before is None:
        return 0
    if any(char in before for char in "[{|<"):
        return None
    return before.count(",") + 1


class _Handoff(typ.NamedTuple):
    """A call that may hand the command to a helper.

    Attributes
    ----------
    call:
        The match of the call in the window it was found in.
    base:
        The offset in the file where the window begins.
    receiver:
        The caller's binding for the command, which the helper's parameter is
        rewritten to.
    """

    call: re.Match[str]
    base: int
    receiver: str


def _callee_arguments(file: RustFile, handoff: _Handoff) -> Window | None:
    """Return the statements a call hands to its helper's bound parameter.

    The helper must be defined exactly once in the file: with two definitions
    the caller's lexical scope is unknown, so no argument is read from either.
    A local binding of the helper's name before the call shadows it, so the
    call is declined rather than resolved by name alone; so is a name a `use`
    item could import, because the call then reaches another file and a local
    namesake is not what it runs. An `async fn` is declined as well: its body
    runs when the future is polled, not where the call is written, so its
    statements are not the call site's. The definition's text still stops at
    the next function item, so a helper at the end of the file cannot run into
    unrelated code.

    Returns
    -------
    Window | None
        The statements on the parameter that receives the command, rewritten to
        the caller's binding, or None when the helper is undefined, duplicated,
        shadowed or shaped uncertainly.
    """
    definition = _unique_definition(file, handoff)
    if definition is None:
        return None
    position = _argument_position(handoff.call["before"])
    if position is None:
        return None
    found = _parameter_at(file.masked, definition.end(), position)
    if found is None:
        return None
    parameter, close_at = found
    start, end = _callee_span(file, definition, close_at)
    if end <= start:
        return None
    return _receiver_statements(file, (start, end), parameter, handoff.receiver)


def _callee_span(
    file: RustFile, definition: re.Match[str], close_at: int
) -> tuple[int, int]:
    """Return the helper body's span, stopped at the next function item.

    A helper at the end of the file has no following boundary, so its body runs
    to the end of the source. An unreadable body is returned as an empty span,
    which the caller declines.

    Returns
    -------
    tuple[int, int]
        The body's start and end offsets, with *end* no greater than *start*
        when the body cannot be read.
    """
    span = _body_span(file.masked, file.closers, close_at + 1)
    if span is None:
        return 0, 0
    later = bisect.bisect_right(file.index.boundaries, definition.end())
    limit = (
        file.index.boundaries[later]
        if later < len(file.index.boundaries)
        else len(file.masked)
    )
    start, end = span
    return start, min(end, limit)


def _unique_definition(file: RustFile, handoff: _Handoff) -> re.Match[str] | None:
    """Return the helper's sole definition when the call can be attributed.

    A shadowed name, an imported name, a duplicated definition or an `async`
    helper leaves the helper unattributable.

    Returns
    -------
    re.Match[str] | None
        The helper's definition, or None when it cannot be attributed.
    """
    masked = file.masked
    callee = handoff.call["callee"]
    if shadowed(masked, callee, handoff.base + handoff.call.start(), file.index):
        return None
    if imported(masked, callee):
        return None
    definitions = file.index.definitions.get(callee, [])
    if len(definitions) != 1:
        return None
    definition = definitions[0]
    if _ASYNC.search(masked, 0, definition.start()) is not None:
        return None
    return definition


def _callee_bodies(
    file: RustFile, window: str, name: str, base: int
) -> list[tuple[int, int, Window]]:
    """Return the helper statements each call adds, with the call's end offset.

    `let mut command = Command::new(cargo); add_build(&mut command)` adds its
    arguments in `add_build`, so those arguments are read from that function's
    body. Only statements on the parameter that receives the command count, so
    another command built in the helper does not contribute. A callee defined
    in another file is not seen, which errs towards not demanding
    configuration, and a call written as a path (`support::configure(..)`) or a
    method (`self.configure(..)`) names something else, so it is not read as
    this file's free function. An argument that returns or propagates an error
    (`configure(&mut command, return)`, `configure(&mut command, ready()?)`)
    may leave the caller before the call is entered, so the call is declined
    and the helper's statements are not read.

    Returns
    -------
    list[tuple[int, int, Window]]
        The offset of the call's name, the offset in *window* just past the
        call, and the statements it adds; empty when no helper is read.
    """
    # Rust allows whitespace around `::` and `.`, so the regex can only rule
    # out a separator that touches the name; :func:`reaches_through` finds one
    # that sits a few spaces before it.
    passed = re.compile(
        rf"(?<![.:\w])(?P<callee>\w+)\s*(?P<open>\(\s*)"
        rf"(?:(?P<before>[^()]*),\s*)?"
        rf"(?<![.:\w])(?:&(?:mut\s+)?)?{re.escape(name)}\s*[,)]"
    )
    bodies: list[tuple[int, int, Window]] = []
    for call in passed.finditer(window):
        if reaches_through(window, call.start()):
            continue
        # A call inside a closure body runs when the closure is called, not
        # where it is written, so the helper's statements are not the call
        # site's. `let deferred = |_| configure(&mut command);` adds nothing to
        # the command until `deferred` runs, which the scan does not follow.
        at = base + call.start()
        if inside_closure(
            file.masked, enclosing_start(file.masked, at, file.index), at
        ):
            continue
        arguments = scan_balanced(window, call.start("open"))
        if arguments is None or _DIVERGING.search(
            window, call.start("open"), arguments
        ):
            continue
        body = _callee_arguments(file, _Handoff(call, base, name))
        if body is not None:
            # The call's own parenthesis ends after every argument, not after
            # the one that carries the command, so the helper's statements are
            # spliced after the whole call rather than inside its argument list.
            # The call's name is kept so the splice can see which operator
            # governs the call itself rather than one inside its argument.
            bodies.append((call.start(), arguments, body))
    return bodies


def command_window(file: RustFile, start: int) -> Window:
    """Return the statements of the command built at *start*, up to a likely end.

    A command's arguments follow its construction, so the window runs to the
    next constructor at its own depth (another command) or the next function
    item, whichever comes first; a constructor inside the command's own
    argument (`command.arg(Command::new("git")..)`) is that argument's value
    and does not end the window. Both boundaries are found in the masked source, so a
    `Command::new(` inside a string is data and does not end the window early.
    The binding is read there too, because a comment between the `=` and the
    constructor is whitespace to Rust and must not hide the name whose helper
    calls are spliced. A command bound to a name and handed to a function
    defined once in the same
    file is also read against that function's body, because the callee adds the
    arguments. Those statements are inserted at the call site, so a launch in
    either the helper or the caller ends the arguments in the order they run. A
    window that ends early can miss an argument, which errs towards not
    demanding configuration.

    Returns
    -------
    Window
        The statements from the spawn to the end of the window, in original and
        masked form, with each callee body spliced in at its call.
    """
    origin = grouped_origin(file.masked, start)
    tail = file.masked[start + 1 :]
    length = _window_length(file.masked, start, tail)
    window = file.text[origin : start + length]
    masked_window = file.masked[origin : start + length]
    name = _bound_name(file.masked, start)
    if name is None:
        return Window(window, masked_window, origin)
    pieces: list[str] = []
    masked_pieces: list[str] = []
    previous = 0
    for call, at, body in _callee_bodies(file, masked_window, name, origin):
        pieces.extend((
            window[previous:at],
            _spliced(body.text, masked_window, call),
        ))
        masked_pieces.extend((
            masked_window[previous:at],
            _spliced(body.masked, masked_window, call),
        ))
        previous = at
    pieces.append(window[previous:])
    masked_pieces.append(masked_window[previous:])
    return Window("".join(pieces), "".join(masked_pieces), origin)


def _window_length(masked: str, start: int, tail: str) -> int:
    """Return how much of *tail* follows the constructor at *start*.

    The window ends at the next constructor at the same depth or the next
    function item, whichever comes first; a constructor inside the command's
    own argument is at a deeper depth and is found by neither boundary.

    Returns
    -------
    int
        The constructor's length in *masked* plus the length of its tail.
    """
    ends = [len(tail)]
    following = _next_at_depth_zero(masked, start + 1, COMMAND_NEW)
    if following is not None:
        ends.append(following.start() - (start + 1))
    function = FUNCTION_BOUNDARY.search(tail)
    if function is not None:
        ends.append(function.start())
    return 1 + min(ends)


def _spliced(body: str, masked_window: str, call: int) -> str:
    """Return a helper body to insert where the call at *call* runs.

    A call behind `&&` or `||` may not run at all, so its helper's statements
    are wrapped in a block of their own: a flag the helper adds there does not
    sit on every path to the caller's launch. The short circuit must be the
    call's own operand, not one inside its argument: `setup(&mut command, a
    && b)` runs the helper whether or not `b` is true, so the helper's
    statements are on every path. Only a `&&` or `||` written before the call's
    name, at the call's own bracket depth, guards the call; an operator in an
    `if` or `while` header governs the body, not a call written inside it.

    Returns
    -------
    str
        The body, wrapped in braces when the call is short-circuited.
    """
    if _guards_the_call(masked_window, call):
        return f";\n{{{body}}};"
    return f";\n{body};"


def _guards_the_call(masked: str, call: int) -> bool:
    """Report whether the call at *call* is a short-circuit operand.

    The scan walks back from the call's name at its own bracket depth and stops
    at any bracket or statement boundary, so a `&&` or `||` in an `if`/`while`
    header does not reach a call in the body (`if a && b { setup(..) }`), nor
    does one inside another call's argument or a tuple. A `;` inside the call's
    own argument list sits after the call's name and is never crossed, so
    `ready() && setup(&mut cmd, { let x = a; x })` still finds its operator.

    Returns
    -------
    bool
        True when a short circuit at the call's own depth precedes the call.
    """
    index = call - 1
    while index >= 0:
        if masked.startswith(("&&", "||"), index):
            return True
        if masked[index] in ";,{}()[]=":
            return False
        index -= 1
    return False
