"""Walk a choice's optional words through a bounded argument-reader state.

Each arm is read with the optional value-taking blocks beside it and the
value-taking options nested inside further blocks. Paths that reach the same
argument-reader state with the same still-open optional decisions are merged,
keeping one representative path, so independent option blocks do not multiply
the work. A frontier beyond its bound falls back to the plain run.
"""

from __future__ import annotations

import typing as typ

from .nested_cargo_words import _HELP_FLAGS, _VALUE_OPTIONS, ConditionalWord

# The subcommands that compile the crate. Every other word is an option, an
# option's value or a topic, so only these start compiler work.
COMPILING: typ.Final = frozenset({
    "build",
    "check",
    "test",
    "run",
    "package",
    "clippy",
    "doc",
    "rustc",
    "install",
    "publish",
    "bench",
    "miri",
    "nextest",
    "llvm-cov",
    "rustdoc",
})

# Reader stages, matching `_first_positional`: still looking for the first
# positional, an unreadable word opened the subcommand, the first positional
# compiles, or the first positional does not compile.
_PENDING: typ.Final = 0
_OPEN: typ.Final = 1
_COMPILING_STAGE: typ.Final = 2
_QUIET: typ.Final = 3

# How one word position takes part in a choice's path.
_ALWAYS: typ.Final = 0
_SKIP: typ.Final = 1
_OPTIONAL: typ.Final = 2

# Optional unit tags: an option-only block beside the choice, or a value-taking
# option nested inside further blocks.
_ASIDE_UNIT: typ.Final = 0
_NESTED_UNIT: typ.Final = 1

# A frontier larger than this is too costly to keep exact; the caller falls
# back to the plain run.
_MAX_FRONTIER: typ.Final = 4096

type _Active = tuple[tuple[_Unit, bool], ...]
type _Path = tuple[str | None, ...]
type _Bounds = dict[_Unit, int]
type _Frontier = dict[tuple[_Read, _Active], _Path]


class _Unit(typ.NamedTuple):
    """One optional block whose words are given together or not at all.

    Attributes
    ----------
    tag:
        Whether the unit is an aside option block or a nested option block.
    key:
        The block's opening offset for an aside block, or the chain of open
        block offsets for a nested option.
    """

    tag: int
    key: tuple[int, ...]


_NO_UNIT: typ.Final = _Unit(-1, ())


class _Pick(typ.NamedTuple):
    """How one word position takes part in a path for a chosen arm.

    Attributes
    ----------
    kind:
        Given on every path, omitted from every path, or optional.
    unit:
        The optional unit that owns the word, or `_NO_UNIT`.
    value:
        The literal word text, or None when it cannot be read.
    """

    kind: int
    unit: _Unit
    value: str | None


class _Read(typ.NamedTuple):
    """The cargo argument reader's state after a path's words so far.

    Attributes
    ----------
    stage:
        One of the reader stages (`_PENDING`, `_OPEN`, `_COMPILING_STAGE`,
        `_QUIET`).
    skip_value:
        True when the next word is the value of a value-taking option.
    help:
        True when a help flag has been given on the path.
    stopped:
        True when a `--` separator has been reached; later words are ignored.
    compiling:
        True when any word on the path is a compiling subcommand, needed when
        an unreadable word leaves the subcommand open.
    """

    stage: int
    skip_value: bool
    help: bool
    stopped: bool
    compiling: bool


_START: typ.Final = _Read(
    stage=_PENDING,
    skip_value=False,
    help=False,
    stopped=False,
    compiling=False,
)


class _Step(typ.NamedTuple):
    """One frontier entry during the bounded walk.

    Attributes
    ----------
    read:
        The argument reader's state.
    active:
        Decisions for optional units that still have words ahead.
    path:
        A representative word path that reaches this state.
    """

    read: _Read
    active: _Active
    path: _Path


def _words_in(words: list[str | ConditionalWord | None], arm: int) -> list[str | None]:
    """Return the words a conditional block at *arm* gives the command."""
    return [
        word.word
        for word in words
        if isinstance(word, ConditionalWord) and word.blocks[-1] == arm
    ]


def _choice_paths(
    words: list[str | ConditionalWord | None],
    order: list[int],
    aside: frozenset[int],
    nested: frozenset[int],
) -> list[list[str | None]] | None:
    """Return bounded representative paths through the choice *order*.

    Each arm is read with the optional value-taking blocks beside it and the
    optional value-taking options nested inside further blocks; a block of
    non-value options beside the choice is omitted because it cannot change
    the subcommand. Paths that reach the same argument-reader state with the
    same still-open optional decisions are merged, keeping one representative
    path, so independent option blocks do not multiply the work. When the
    frontier exceeds its bound, None is returned for the caller's fallback.

    Returns
    -------
    list[list[str | None]] | None
        Representative paths in cargo's read order, or None when the state
        frontier exceeds its bound.
    """
    valued = frozenset(
        arm
        for arm in aside
        if any(word in _VALUE_OPTIONS for word in _words_in(words, arm))
    )
    paths: list[list[str | None]] = []
    for arm in order:
        picks = _classify(words, arm, valued, nested)
        walked = _walk(picks, _last_positions(picks))
        if walked is None:
            return None
        paths.extend(walked)
    return paths


def _classify(
    words: list[str | ConditionalWord | None],
    arm: int,
    valued: frozenset[int],
    nested: frozenset[int],
) -> list[_Pick]:
    """Return how each word position takes part in *arm*'s paths.

    A plain word and the chosen arm's own word are always given. A word in a
    nested value-taking block belongs to that nested block's optional unit, and
    a word in a valued option-only block beside the choice belongs to that
    block's optional unit. Any other conditional word is omitted.

    Returns
    -------
    list[_Pick]
        One pick for each word position, in source order.
    """
    picks: list[_Pick] = []
    for position, word in enumerate(words):
        if not isinstance(word, ConditionalWord):
            picks.append(_Pick(_ALWAYS, _NO_UNIT, word))
        elif word.blocks[-1] == arm:
            picks.append(_Pick(_ALWAYS, _NO_UNIT, word.word))
        elif position in nested:
            unit = _Unit(_NESTED_UNIT, word.blocks)
            picks.append(_Pick(_OPTIONAL, unit, word.word))
        elif word.blocks[-1] in valued:
            unit = _Unit(_ASIDE_UNIT, (word.blocks[-1],))
            picks.append(_Pick(_OPTIONAL, unit, word.word))
        else:
            picks.append(_Pick(_SKIP, _NO_UNIT, None))
    return picks


def _last_positions(picks: list[_Pick]) -> _Bounds:
    """Return the last position of each optional unit.

    Returns
    -------
    _Bounds
        Maps from each optional unit to its last pick position.
    """
    last: _Bounds = {}
    for position, pick in enumerate(picks):
        if pick.kind == _OPTIONAL:
            last[pick.unit] = position
    return last


def _next_stage(read: _Read, word: str | None) -> tuple[int, bool]:
    """Return the reader stage and value-skip flag after *word*.

    Returns
    -------
    tuple[int, bool]
        The new stage and whether the next word is an option's value.
    """
    if read.stage != _PENDING:
        return read.stage, False
    if read.skip_value:
        return _PENDING, False
    if word is None:
        return _OPEN, False
    if word in _VALUE_OPTIONS:
        return _PENDING, True
    if word.startswith(("-", "+")):
        return _PENDING, False
    stage = _COMPILING_STAGE if word in COMPILING else _QUIET
    return stage, False


def _step(read: _Read, word: str | None) -> _Read:
    """Return the reader state after *word* is given on a path.

    This mirrors `_first_positional` and `_asks_for_help` together: the first
    positional decides compilation unless an unreadable word leaves it open,
    when any compiling word on the path is enough, and a help flag anywhere
    before a `--` separator asks for help. A `--` stops the read because
    `_cargo_options` cuts the path there.

    Returns
    -------
    _Read
        The state after consuming *word*.
    """
    if read.stopped:
        return read
    if word == "--":
        return _stopped(read)
    stage, skip_value = _next_stage(read, word)
    return _Read(
        stage=stage,
        skip_value=skip_value,
        help=_asks_help(read, word),
        stopped=False,
        compiling=_compiles_on(read, word, stage),
    )


def _stopped(read: _Read) -> _Read:
    """Return *read* after a `--` separator.

    The compiling flag survives only while the subcommand is still open, when
    an unreadable word may yet turn out to be a compiling subcommand.

    Returns
    -------
    _Read
        The stopped reader state.
    """
    compiling = read.compiling if read.stage == _OPEN else False
    return _Read(
        stage=read.stage,
        skip_value=False,
        help=read.help,
        stopped=True,
        compiling=compiling,
    )


def _asks_help(read: _Read, word: str | None) -> bool:
    """Return whether a help flag has been given on the path after *word*.

    Returns
    -------
    bool
        True when help was already asked for or *word* is a help flag.
    """
    return read.help or (word is not None and word in _HELP_FLAGS)


def _compiles_on(read: _Read, word: str | None, stage: int) -> bool:
    """Return whether the path still has a possible compiling subcommand.

    The compiling word matters only while the subcommand is open; once the
    first positional has settled the read, later words cannot change it.

    Returns
    -------
    bool
        True when the path can still compile.
    """
    if stage not in (_PENDING, _OPEN):
        return False
    return read.compiling or (word is not None and word in COMPILING)


def _always(node: _Step, word: str | None) -> _Step:
    """Return *node* after giving *word* on its path.

    A `--` separator is not kept in the path, because `_cargo_options` cuts
    the path before it, and it ends the read.

    Returns
    -------
    _Step
        The state with the word consumed.
    """
    after = _step(node.read, word)
    path = node.path if word == "--" else (*node.path, word)
    active = () if after.stopped else node.active
    return _Step(after, active, path)


def _decided(active: _Active, unit: _Unit) -> bool | None:
    """Return *unit*'s recorded decision, or None when it is still open.

    Returns
    -------
    bool | None
        True when included, False when omitted, None when not yet chosen.
    """
    for key, taken in active:
        if key == unit:
            return taken
    return None


def _decide(active: _Active, unit: _Unit, *, taken: bool) -> _Active:
    """Return *active* with *unit*'s decision recorded.

    Returns
    -------
    _Active
        The decisions sorted by unit, so equivalent states compare equal.
    """
    return tuple(sorted((*active, (unit, taken))))


def _without(active: _Active, unit: _Unit) -> _Active:
    """Return *active* without *unit*'s decision.

    Returns
    -------
    _Active
        The remaining decisions.
    """
    return tuple(item for item in active if item[0] != unit)


def _optional_nodes(
    node: _Step,
    pick: _Pick,
    position: int,
    bounds: _Bounds,
) -> tuple[_Step, ...]:
    """Return the states after an optional *pick* at *position*.

    On the unit's first word both choices are returned; on a later word the
    recorded decision picks one. A unit's decision is dropped after its last
    word so paths that differ only in completed choices merge again.

    Returns
    -------
    tuple[_Step, ...]
        One or two next states.
    """
    unit = pick.unit
    last = position == bounds[unit]
    decision = _decided(node.active, unit)
    if decision is None:
        return _both_options(node, pick, last=last)
    after = _always(node, pick.value) if decision else node
    if last:
        return (_drop_unit(after, unit),)
    return (after,)


def _drop_unit(node: _Step, unit: _Unit) -> _Step:
    """Return *node* with the completed decision for *unit* forgotten.

    Returns
    -------
    _Step
        The state after the unit's last word.
    """
    return _Step(node.read, _without(node.active, unit), node.path)


def _both_options(node: _Step, pick: _Pick, *, last: bool) -> tuple[_Step, _Step]:
    """Return the states with *pick*'s unit omitted and included.

    Returns
    -------
    tuple[_Step, _Step]
        The omitted and included states, in that order.
    """
    excluded_active = (
        node.active if last else _decide(node.active, pick.unit, taken=False)
    )
    excluded = _Step(node.read, excluded_active, node.path)
    included = _always(node, pick.value)
    included_active = (
        ()
        if last or included.read.stopped
        else _decide(included.active, pick.unit, taken=True)
    )
    return (excluded, _Step(included.read, included_active, included.path))


def _advance(
    frontier: _Frontier,
    pick: _Pick,
    position: int,
    bounds: _Bounds,
) -> _Frontier | None:
    """Return the frontier after one word position, or None when it overflows.

    Each state branches only for an optional word; every branch is recorded
    under its reader state and still-open decisions, keeping the first
    representative path.

    Returns
    -------
    _Frontier | None
        The next frontier, or None when it exceeds `_MAX_FRONTIER`.
    """
    following: _Frontier = {}
    for (read, active), path in frontier.items():
        node = _Step(read, active, path)
        steps = _steps(node, pick, position, bounds)
        if _record(following, steps):
            return None
    return following


def _steps(
    node: _Step, pick: _Pick, position: int, bounds: _Bounds
) -> tuple[_Step, ...]:
    """Return the states one frontier entry reaches at *position*.

    A stopped reader or an omitted word keeps the entry unchanged, an always
    present word is consumed, and an optional word branches.

    Returns
    -------
    tuple[_Step, ...]
        One or two next states.
    """
    if node.read.stopped or pick.kind == _SKIP:
        active = () if node.read.stopped else node.active
        return (_Step(node.read, active, node.path),)
    if pick.kind == _ALWAYS:
        return (_always(node, pick.value),)
    return _optional_nodes(node, pick, position, bounds)


def _record(following: _Frontier, steps: tuple[_Step, ...]) -> bool:
    """Record *steps* in *following* by state, keeping the first path.

    Returns
    -------
    bool
        True when the frontier has grown past `_MAX_FRONTIER`.
    """
    for step in steps:
        following.setdefault((step.read, step.active), step.path)
    return len(following) > _MAX_FRONTIER


def _walk(picks: list[_Pick], bounds: _Bounds) -> list[list[str | None]] | None:
    """Return representative paths after walking all *picks*, bounded.

    Returns
    -------
    list[list[str | None]] | None
        Representative word paths, or None when the frontier overflows.
    """
    frontier: _Frontier = {(_START, ()): ()}
    for position, pick in enumerate(picks):
        following = _advance(frontier, pick, position, bounds)
        if following is None:
            return None
        frontier = following
    return [list(path) for path in frontier.values()]
