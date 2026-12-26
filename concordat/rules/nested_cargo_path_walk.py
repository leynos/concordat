"""Walk a choice's optional words through a bounded argument-reader state.

Each arm is read with the optional value-taking blocks beside it and the
value-taking options nested inside further blocks. A nested option that belongs
to one arm is offered only for that arm. Paths that reach the same
argument-reader state with the same still-open optional decisions are merged,
keeping one representative path, so independent option blocks do not multiply
the work; finishing one optional unit keeps the other still-open decisions. A
frontier beyond its bound is reported as overflow so the caller declines the
run rather than reading the plain sequence.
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

# A frontier larger than this is too costly to keep exact; the caller declines
# to classify the run rather than falling back to the plain sequence.
_MAX_FRONTIER: typ.Final = 4096


class _Overflow:
    """Marker for a path walk whose frontier exceeded its bound."""


_OVERFLOW: typ.Final = _Overflow()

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


class _WalkContext(typ.NamedTuple):
    """The bounds and optional dependencies shared by every walk step.

    Attributes
    ----------
    bounds:
        Maps each optional unit to its last possible word position.
    deps:
        Maps each optional unit to its strict ancestor optional units.
    """

    bounds: _Bounds
    deps: dict[_Unit, frozenset[_Unit]]


def _words_in(words: list[str | ConditionalWord | None], arm: int) -> list[str | None]:
    """Return the words a conditional block at *arm* gives the command."""
    return [
        word.word
        for word in words
        if isinstance(word, ConditionalWord) and word.blocks[-1] == arm
    ]


class _Choice(typ.NamedTuple):
    """The words and blocks of one exhaustive choice being walked.

    Attributes
    ----------
    words:
        The run's words, with conditional ones marked.
    order:
        The choice's arms in source order.
    aside:
        The option blocks beside the choice whose words are kept on paths.
    nested:
        Word positions of every word in a retained nested option block.
    launch:
        The blocks open at the run's launch.
    """

    words: list[str | ConditionalWord | None]
    order: list[int]
    aside: frozenset[int]
    nested: frozenset[int]
    launch: tuple[int, ...]


class _ArmContext(typ.NamedTuple):
    """One arm's classification context.

    Attributes
    ----------
    choice:
        The choice whose words are being classified.
    arm:
        The arm whose path is being built.
    chosen:
        Every arm of the choice, for deciding nested option ownership.
    """

    choice: _Choice
    arm: int
    chosen: frozenset[int]


def _choice_paths(choice: _Choice) -> list[list[str | None]] | _Overflow:
    """Return bounded representative paths through the choice's arms.

    Each arm is read with its optional option blocks and retained nested
    blocks; a block of non-value options beside the choice is omitted because
    it cannot change the subcommand. A nested option that belongs to one of
    the chosen arms is offered only for that arm, while one in a block outside
    the choice is offered for every arm. A nested unit's ancestors are
    prerequisites, so it is never offered unless they are taken. Paths that
    reach the same argument-reader state with the same still-open optional
    decisions are merged, keeping one representative path, so independent
    option blocks do not multiply the work. When the frontier exceeds its
    bound, `_OVERFLOW` is returned so the caller declines to classify the run
    instead of reading the plain sequence.

    Returns
    -------
    list[list[str | None]] | _Overflow
        Representative paths in cargo's read order, or `_OVERFLOW` when the
        state frontier exceeds its bound.
    """
    paths: list[list[str | None]] = []
    for arm in choice.order:
        picks = _classify(choice, arm)
        deps = _unit_dependencies(picks)
        walked = _walk(picks, _last_positions(picks, deps), deps)
        if walked is None:
            return _OVERFLOW
        paths.extend(walked)
    return paths


def _classify(choice: _Choice, arm: int) -> list[_Pick]:
    """Return how each word position takes part in *arm*'s paths.

    Returns
    -------
    list[_Pick]
        One pick for each word position, in source order.
    """
    context = _ArmContext(choice, arm, frozenset(choice.order))
    return [
        _pick(context, position, word) for position, word in enumerate(choice.words)
    ]


def _pick(
    context: _ArmContext,
    position: int,
    word: str | ConditionalWord | None,
) -> _Pick:
    """Return how one word position takes part in its arm's path.

    A plain word and the chosen arm's own word are always given; an optional
    word is classified by its blocks.

    Returns
    -------
    _Pick
        The pick for this position.
    """
    if not isinstance(word, ConditionalWord):
        return _Pick(_ALWAYS, _NO_UNIT, word)
    if word.blocks[-1] == context.arm:
        return _Pick(_ALWAYS, _NO_UNIT, word.word)
    return _optional_pick(context, position, word)


def _optional_pick(context: _ArmContext, position: int, word: ConditionalWord) -> _Pick:
    """Return the pick for a conditional word outside the chosen arm.

    A word in a retained nested block belongs to that block chain's optional
    unit, unless the block sits inside another chosen arm; a word in a kept
    option block beside the choice belongs to that block's optional unit. Any
    other conditional word is omitted.

    Returns
    -------
    _Pick
        The optional or skipped pick for this position.
    """
    choice = context.choice
    if position in choice.nested:
        if _in_another_arm(word, choice.launch, context.arm, context.chosen):
            return _Pick(_SKIP, _NO_UNIT, None)
        return _Pick(_OPTIONAL, _Unit(_NESTED_UNIT, word.blocks), word.word)
    if word.blocks[-1] not in choice.aside:
        return _Pick(_SKIP, _NO_UNIT, None)
    unit = _Unit(_ASIDE_UNIT, word.blocks)
    return _Pick(_OPTIONAL, unit, word.word)


def _in_another_arm(
    word: ConditionalWord,
    launch: tuple[int, ...],
    arm: int,
    chosen: frozenset[int],
) -> bool:
    """Report whether *word* sits in a different chosen arm of the choice.

    A nested option belongs to the arm whose brace first follows the launch's
    blocks. An option in a block outside the choice has no chosen owner and is
    offered to every arm.

    Returns
    -------
    bool
        True when the word's owning arm is chosen and is not *arm*.
    """
    if len(word.blocks) <= len(launch) or word.blocks[: len(launch)] != launch:
        return False
    owner = word.blocks[len(launch)]
    return owner in chosen and owner != arm


def _unit_dependencies(picks: list[_Pick]) -> dict[_Unit, frozenset[_Unit]]:
    """Return each optional unit's ancestor units from its block chain.

    A unit nested inside another optional block is only available when that
    ancestor block is taken, so the ancestor's decision stays live until the
    last descendant word and the child cannot be taken without it.

    Returns
    -------
    dict[_Unit, frozenset[_Unit]]
        Maps each optional unit to its strict ancestor optional units.
    """
    units = {pick.unit for pick in picks if pick.kind == _OPTIONAL}
    return {
        unit: frozenset(
            ancestor
            for ancestor in units
            if ancestor != unit and _is_ancestor_unit(ancestor, unit)
        )
        for unit in units
    }


def _is_ancestor_unit(ancestor: _Unit, unit: _Unit) -> bool:
    """Report whether *ancestor*'s block chain strictly prefixes *unit*'s.

    Returns
    -------
    bool
        True when *ancestor* encloses *unit*.
    """
    keys = ancestor.key
    return 0 < len(keys) < len(unit.key) and unit.key[: len(keys)] == keys


def _last_positions(
    picks: list[_Pick], deps: dict[_Unit, frozenset[_Unit]] | None = None
) -> _Bounds:
    """Return the last position of each optional unit, including descendants.

    An ancestor unit's decision must stay live until its last descendant word,
    so its bound extends over every dependent unit's last position.

    Returns
    -------
    _Bounds
        Maps from each optional unit to its last pick position or descendant.
    """
    last: _Bounds = {
        pick.unit: position
        for position, pick in enumerate(picks)
        if pick.kind == _OPTIONAL
    }
    for unit, ancestors in (deps or {}).items():
        _extend_ancestor_bounds(last, unit, ancestors)
    return last


def _extend_ancestor_bounds(
    bounds: _Bounds, unit: _Unit, ancestors: frozenset[_Unit]
) -> None:
    """Extend every ancestor's bound to cover *unit*'s last position."""
    if unit not in bounds:
        return
    for ancestor in ancestors:
        bounds[ancestor] = max(bounds.get(ancestor, -1), bounds[unit])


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


def _optional_nodes(
    node: _Step,
    pick: _Pick,
    deps: dict[_Unit, frozenset[_Unit]],
) -> tuple[_Step, ...]:
    """Return the states after an optional *pick*.

    On the unit's first word both choices are returned, unless an ancestor
    unit was omitted; on a later word the recorded decision picks one. Taking a
    unit also takes every ancestor unit, and decisions are forgotten once
    their (possibly extended) last position has passed.

    Returns
    -------
    tuple[_Step, ...]
        One or two next states.
    """
    unit = pick.unit
    decision = _decided(node.active, unit)
    ancestors = deps.get(unit, frozenset())
    if decision is None:
        if any(_decided(node.active, ancestor) is False for ancestor in ancestors):
            excluded = _Step(
                node.read, _decide(node.active, unit, taken=False), node.path
            )
            return (excluded,)
        excluded = _Step(node.read, _decide(node.active, unit, taken=False), node.path)
        return (excluded, _include(node, pick, ancestors))
    if not decision:
        return (node,)
    return (_include(node, pick, ancestors),)


def _include(node: _Step, pick: _Pick, ancestors: frozenset[_Unit]) -> _Step:
    """Return *node* after taking *pick*'s unit and its ancestors.

    Returns
    -------
    _Step
        The included state with all required decisions recorded.
    """
    after = _always(node, pick.value)
    if after.read.stopped:
        return after
    active = after.active
    for unit in (*ancestors, pick.unit):
        if _decided(active, unit) is None:
            active = _decide(active, unit, taken=True)
    return _Step(after.read, active, after.path)


def _finish(step: _Step, position: int, bounds: _Bounds) -> _Step:
    """Return *step* with decisions whose last position has passed dropped.

    Returns
    -------
    _Step
        The state with completed optional decisions forgotten.
    """
    active = tuple(
        (unit, taken)
        for unit, taken in step.active
        if bounds.get(unit, position + 1) > position
    )
    return _Step(step.read, active, step.path)


def _advance(
    frontier: _Frontier,
    pick: _Pick,
    position: int,
    context: _WalkContext,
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
        steps = tuple(
            _finish(step, position, context.bounds)
            for step in _steps(node, pick, context.deps)
        )
        if _record(following, steps):
            return None
    return following


def _steps(
    node: _Step,
    pick: _Pick,
    deps: dict[_Unit, frozenset[_Unit]],
) -> tuple[_Step, ...]:
    """Return the states one frontier entry reaches at the current position.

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
    return _optional_nodes(node, pick, deps)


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


def _walk(
    picks: list[_Pick],
    bounds: _Bounds,
    deps: dict[_Unit, frozenset[_Unit]] | None = None,
) -> list[list[str | None]] | None:
    """Return representative paths after walking all *picks*, bounded.

    Returns
    -------
    list[list[str | None]] | None
        Representative word paths, or None when the frontier overflows.
    """
    dependencies = deps or {}
    context = _WalkContext(bounds, dependencies)
    frontier: _Frontier = {(_START, ()): ()}
    for position, pick in enumerate(picks):
        following = _advance(frontier, pick, position, context)
        if following is None:
            return None
        frontier = following
    return [list(path) for path in frontier.values()]
