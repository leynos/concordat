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
    order = [starts[0]]
    while order[-1] in arms.next_arm:
        following = arms.next_arm[order[-1]]
        if following in order or following not in by_arm:
            return None
        order.append(following)
    if set(order) != set(by_arm) or order[-2] not in arms.exhaustive:
        return None
    return order


def _plain_path(
    words: list[str | ConditionalWord | None],
    arm: int,
    also: frozenset[int] = frozenset(),
    nested: frozenset[int] = frozenset(),
) -> list[str | None]:
    """Return the words on the path that enters *arm*.

    The unconditional words are on every path, and the conditional words of
    the other arms are not; the arm's own words keep their place in the
    sequence, so the positional read sees the order cargo would. *also* names
    blocks that are given on this path as well: a block of its own beside the
    choice (`if color { arg("--color") }`) runs independently of the arm, so
    its words are in their written place when that block is taken. *nested*
    names word positions whose blocks sit deeper than the choice; a nested
    value-taking option is kept on the path where all its blocks are taken.

    Returns
    -------
    list[str | None]
        The unconditional words in order, with this arm's conditional words and
        the *also* blocks' words in the place they were written; the other
        arms' words are omitted.
    """
    path: list[str | None] = []
    for position, word in enumerate(words):
        if isinstance(word, ConditionalWord):
            if word.blocks[-1] == arm or word.blocks[-1] in also or position in nested:
                path.append(word.word)
        else:
            path.append(word)
    return path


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
    depth = len(launch)
    by_arm: dict[int, list[str | None]] = {}
    nested: set[int] = set()
    for position, word in enumerate(words):
        if not isinstance(word, ConditionalWord):
            continue
        if (
            word.guarded
            or len(word.blocks) != depth + 1
            or word.blocks[:depth] != launch
        ):
            # A word that can hide the subcommand leaves a path uncertain, and
            # so does a separator: a `--` given on one path sends every later
            # word to the program, so the arms' help flags no longer excuse the
            # run on that path. A plain switch cannot change the subcommand,
            # but a value-taking option can consume a later word, so it is kept
            # on the path where its blocks run (`if a { if b { --color } }`).
            if word.guarded or not _is_option(word.word) or word.word == "--":
                return None
            if word.word in _VALUE_OPTIONS:
                nested.add(position)
            continue
        by_arm.setdefault(word.blocks[depth], []).append(word.word)
    order = _arm_chain(by_arm, arms)
    aside: set[int] = set()
    if order is None:
        # A block that holds only options cannot change the subcommand, so it
        # may sit beside the choice (`if verbose { arg("-v") }`) without being
        # one of its arms. A block paired with another is still an arm, even
        # when it holds only options: `if quiet { arg("--help") } else {
        # arg("-h") }` is the choice, and setting its arms aside would drop
        # the help that excuses both paths. A separator inside a paired arm is
        # local to that path and is applied there; one in a block that is
        # otherwise set aside would be lost with it, so that block stays.
        paired = set(arms.next_arm) | set(arms.next_arm.values())
        aside = {
            arm
            for arm, arm_words in by_arm.items()
            if arm not in paired and all(_is_option(word) for word in arm_words)
        }
        if any("--" in by_arm[arm] for arm in aside):
            # A separator in a block that is otherwise set aside would be lost
            # with it, and every later word would read as cargo's.
            return None
        arms_only = {
            arm: arm_words for arm, arm_words in by_arm.items() if arm not in aside
        }
        if len(arms_only) == len(by_arm):
            return None
        order = _arm_chain(arms_only, arms)
        if order is None:
            return None
    return _choice_paths(words, order, frozenset(aside), frozenset(nested))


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
        _cargo_options(_plain_path(words, arm, frozenset(chosen), nested))
        for arm in order
        for count in range(len(valued) + 1)
        for chosen in itertools.combinations(valued, count)
    ]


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
