"""Reconstruct the cargo words on each path through a choice.

A command's conditional words are read path by path, so a `build` in one block
beside a `metadata` in another is read as compiling when only the build's block
runs. This module builds those paths: one arm of a fully paired `if`/`else`
chain at a time, with the unconditional words in their place and each arm's own
words kept in the order cargo reads them. A block of a non-value option that
sits beside the choice cannot change the subcommand, so it does not stop the
choice being read; a block of a value-taking option may take the next arm's
word as its value, so each arm is read both with and without that block.

:mod:`concordat.rules.nested_cargo_arguments` decides what the words on each
path mean; this module only builds the paths it reads.
"""

from __future__ import annotations

import itertools
import typing as typ

from .nested_cargo_words import (
    _HELP_FLAGS,
    _VALUE_OPTIONS,
    ConditionalWord,
    _cargo_options,
    _first_positional,
    _is_option,
)

if typ.TYPE_CHECKING:
    from .nested_cargo_runs import ArmChoices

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


class _PathChoices(typ.NamedTuple):
    """The arms and options a paired choice's paths are built from.

    Attributes
    ----------
    arm:
        The arm block whose words the path gives.
    taken:
        The set-aside value-option blocks given on the path as well.
    nested:
        Word positions of nested value-options whose blocks the path gives.
    """

    arm: int
    taken: frozenset[int]
    nested: frozenset[int]


class _ArmScan(typ.NamedTuple):
    """The arm words and nested value options found on a choice's paths.

    Attributes
    ----------
    by_arm:
        Each arm block's words, in the order cargo reads them.
    nested:
        Word positions of nested value-taking options kept on a path.
    """

    by_arm: dict[int, list[str | None]]
    nested: frozenset[int]


def _arm_chain(
    by_arm: dict[int, list[str | None]], arms: ArmChoices
) -> list[int] | None:
    """Return a choice's arms in order, or None when they form no single choice.

    The arms must be exactly one `if`/`else` chain that ends in an `else` with
    no condition: only then is every path to the launch accounted for, so a
    probe in each arm covers them all.

    Returns
    -------
    list[int] | None
        The arm blocks in source order, or None when the words do not cover
        one exhaustive choice.
    """
    if len(by_arm) < 2:
        return None
    starts = [arm for arm in by_arm if arm not in arms.next_arm.values()]
    if len(starts) != 1:
        return None
    order = _following_arms(starts[0], by_arm, arms)
    if order is None or not _covers_every_arm(order, by_arm):
        return None
    return order if order[-2] in arms.exhaustive else None


def _covers_every_arm(order: list[int], by_arm: dict[int, list[str | None]]) -> bool:
    """Report whether *order* visits each arm in *by_arm* exactly once.

    Returns
    -------
    bool
        True when the chain names every arm.
    """
    return set(order) == set(by_arm)


def _following_arms(
    first: int, by_arm: dict[int, list[str | None]], arms: ArmChoices
) -> list[int] | None:
    """Return the chain of arms from *first*, or None when it leaves *by_arm*.

    Returns
    -------
    list[int] | None
        The arm blocks in source order, or None when an arm repeats or points
        to a block that is not an arm of this choice.
    """
    order = [first]
    while order[-1] in arms.next_arm:
        following = arms.next_arm[order[-1]]
        if following in order or following not in by_arm:
            return None
        order.append(following)
    return order


def _plain_path(
    words: list[str | ConditionalWord | None], choice: _PathChoices
) -> list[str | None]:
    """Return the words on the path that enters *choice*'s arm.

    The unconditional words are on every path, and the conditional words of
    the other arms are not; the arm's own words keep their place in the
    sequence, so the positional read sees the order cargo would. A block that
    is taken as well (`if color { arg("--color") }`) runs independently of the
    arm, so its words are in their written place when that block is taken. A
    nested value-taking option is kept on the path where all its blocks are
    taken.

    Returns
    -------
    list[str | None]
        The unconditional words in order, with this arm's conditional words and
        the taken blocks' words in the place they were written; the other
        arms' words are omitted.
    """
    path: list[str | None] = []
    for position, word in enumerate(words):
        if not isinstance(word, ConditionalWord):
            path.append(word)
        elif _on_the_path(position, word, choice):
            path.append(word.word)
    return path


def _on_the_path(position: int, word: ConditionalWord, choice: _PathChoices) -> bool:
    """Report whether the conditional *word* at *position* is on this path.

    Returns
    -------
    bool
        True when the word's block is the choice's arm, a block it takes, or a
        nested option position it keeps.
    """
    if position in choice.nested:
        return True
    return word.blocks[-1] == choice.arm or word.blocks[-1] in choice.taken


def _arm_paths(
    words: list[str | ConditionalWord | None],
    launch: tuple[int, ...],
    arms: ArmChoices,
) -> list[list[str | None]] | None:
    """Return the paths through one exhaustive choice, as the words cargo reads.

    The paths are known only when every conditional word sits in an arm one
    block below the launch and those arms are the whole of one fully paired
    `if`/`else` chain: then each path's words are the unconditional ones plus
    that arm's. A guarded word, a word the reader cannot see, or one nested
    deeper leaves a path's words uncertain, so no path is returned and the
    caller falls back to reading the unconditional sequence. An option that
    takes no value and is given in a block of its own
    (`if verbose { command.arg("-v") }`) is the exception: it cannot change
    the subcommand, so the choice beside it is still read path by path. A
    value-taking option in a block of its own (`if color { arg("--color") }`)
    is not set aside, because it can take the word of whichever arm runs, so
    each arm is read twice -- once with the option's block taken and once
    without -- and either reading is a path to the launch. A separator in a
    set-aside block keeps that block, so its path is not lost.

    Returns
    -------
    list[list[str | None]] | None
        Each path's words in cargo's read order, or None when the words do not
        cover one exhaustive choice.
    """
    scan = _scan_arms(words, launch)
    if scan is None:
        return None
    order = _arm_chain(scan.by_arm, arms)
    aside: set[int] = set()
    if order is None:
        aside, order = _aside_options(scan.by_arm, arms)
        if order is None:
            return None
    return _choice_paths(words, order, frozenset(aside), scan.nested)


def _scan_arms(
    words: list[str | ConditionalWord | None], launch: tuple[int, ...]
) -> _ArmScan | None:
    """Split the conditional words into arm words and nested value options.

    A word inside an arm is collected under that arm's block. A word outside
    the arms must be an option that can be ignored or kept: a word that can
    hide the subcommand leaves a path uncertain, and so does a separator: a
    `--` given on one path sends every later word to the program, so the arms'
    help flags no longer excuse the run on that path. A plain switch cannot
    change the subcommand, but a value-taking option can consume a later word,
    so its position is kept for the path where its blocks run
    (`if a { if b { --color } }`).

    Returns
    -------
    _ArmScan | None
        The arm words and nested value-option positions, or None when a word
        cannot be placed on a path.
    """
    depth = len(launch)
    by_arm: dict[int, list[str | None]] = {}
    nested: set[int] = set()
    for position, word in enumerate(words):
        if not isinstance(word, ConditionalWord):
            continue
        if _in_an_arm(word, launch):
            by_arm.setdefault(word.blocks[depth], []).append(word.word)
        elif not _is_nestable_option(word):
            return None
        elif word.word in _VALUE_OPTIONS:
            nested.add(position)
    return _ArmScan(by_arm, frozenset(nested))


def _is_nestable_option(word: ConditionalWord) -> bool:
    """Report whether a conditional word outside the arms can be set aside.

    Returns
    -------
    bool
        True for an unguarded option other than the `--` separator.
    """
    return not word.guarded and _is_option(word.word) and word.word != "--"


def _in_an_arm(word: ConditionalWord, launch: tuple[int, ...]) -> bool:
    """Report whether *word* sits directly inside one arm of the choice.

    A word is an arm's own only when it is unguarded and its block chain is
    *launch* plus the arm's block. Any other word is either nested deeper or
    cannot be placed on a path at all.

    Returns
    -------
    bool
        True when the word belongs to exactly one arm one block below *launch*.
    """
    return (
        not word.guarded
        and len(word.blocks) == len(launch) + 1
        and word.blocks[: len(launch)] == launch
    )


def _aside_options(
    by_arm: dict[int, list[str | None]], arms: ArmChoices
) -> tuple[set[int], list[int] | None]:
    """Return the option-only blocks beside the choice and the remaining arms.

    A block that holds only options cannot change the subcommand, so it may sit
    beside the choice (`if verbose { arg("-v") }`) without being one of its
    arms. A block paired with another is still an arm, even when it holds only
    options: `if quiet { arg("--help") } else { arg("-h") }` is the choice, and
    setting its arms aside would drop the help that excuses both paths. A
    separator inside a paired arm is local to that path and is applied there;
    one in a block that is otherwise set aside would be lost with it, so that
    block stays.

    Returns
    -------
    tuple[set[int], list[int] | None]
        The set-aside blocks and the arm order, or an empty set and None when
        the remaining arms do not form one exhaustive choice.
    """
    paired = set(arms.next_arm) | set(arms.next_arm.values())
    aside = {
        arm
        for arm, arm_words in by_arm.items()
        if arm not in paired and all(_is_option(word) for word in arm_words)
    }
    if _holds_a_separator(by_arm, aside):
        # A separator in a block that is otherwise set aside would be lost with
        # it, and every later word would read as cargo's.
        return set(), None
    arms_only = {
        arm: arm_words for arm, arm_words in by_arm.items() if arm not in aside
    }
    if len(arms_only) == len(by_arm):
        return set(), None
    return aside, _arm_chain(arms_only, arms)


def _holds_a_separator(by_arm: dict[int, list[str | None]], aside: set[int]) -> bool:
    """Report whether any set-aside block gives the `--` separator.

    Returns
    -------
    bool
        True when a block that would be lost holds the separator.
    """
    return any("--" in by_arm[arm] for arm in aside)


def _choice_paths(
    words: list[str | ConditionalWord | None],
    order: list[int],
    aside: frozenset[int],
    nested: frozenset[int] = frozenset(),
) -> list[list[str | None]]:
    """Return each path through the choice *order*, with each set-aside block.

    A set-aside block of non-options cannot change the subcommand, so its words
    are left as they are on every path. A block of a value-taking option may
    take the next arm's word as its value on the path that runs it, so each
    combination of those blocks is read with its arm; with one such block that
    is the block taken or not, and with several independent blocks a path may
    take any subset of them (`--color` twice consumes only `always` when one
    block runs). Either reading is a path to the launch.

    Returns
    -------
    list[list[str | None]]
        Each path's words in cargo's read order.
    """
    valued = tuple(
        sorted(
            arm
            for arm in aside
            if any(word in _VALUE_OPTIONS for word in _words_in(words, arm))
        )
    )
    return [
        _cargo_options(_plain_path(words, choice))
        for choice in _path_choices(order, valued, nested)
    ]


def _path_choices(
    order: list[int], valued: tuple[int, ...], nested: frozenset[int]
) -> typ.Iterator[_PathChoices]:
    """Yield each combination of arm and taken value-option blocks.

    Yields
    ------
    _PathChoices
        One path's arm, the set-aside blocks it takes, and its nested options.
    """
    for arm in order:
        for count in range(len(valued) + 1):
            for chosen in itertools.combinations(valued, count):
                yield _PathChoices(arm, frozenset(chosen), nested)


def _words_in(words: list[str | ConditionalWord | None], arm: int) -> list[str | None]:
    """Return the words a conditional block at *arm* gives the command."""
    return [
        word.word
        for word in words
        if isinstance(word, ConditionalWord) and word.blocks[-1] == arm
    ]


def _path_compiles(path: list[str | None]) -> bool:
    """Report whether one path's words start compiling work.

    The subcommand is the first word that is neither an option nor an option's
    value. A word the reader cannot see may be the subcommand, and then any
    compiling word on the path is enough, as it is for a whole run.

    Returns
    -------
    bool
        True when the path's subcommand compiles the crate.
    """
    first = _first_positional(path)
    if first is None:
        return any(word in COMPILING for word in path if word is not None)
    return first in COMPILING


def _asks_for_help(path: list[str | None]) -> bool:
    """Report whether one path is given a help flag."""
    return any(word in _HELP_FLAGS for word in path if word is not None)
