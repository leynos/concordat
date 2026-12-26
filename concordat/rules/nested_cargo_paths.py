"""Reconstruct the cargo words on each path through a choice.

A command's conditional words are read path by path, so a `build` in one block
beside a `metadata` in another is read as compiling when only the build's block
runs. This module builds those paths: one arm of a fully paired `if`/`else`
chain at a time, with the unconditional words in their place and each arm's own
words kept in the order cargo reads them. A block of a non-value option that
sits beside the choice cannot change the subcommand, so it does not stop the
choice being read; a block of a value-taking option may take the next arm's
word as its value, so each arm is read both with and without that block. A
value-taking option nested deeper is read both present and absent too, because
its blocks may not run.

The alternatives are walked through a small argument-reader state: paths that
reach the same state with the same still-open optional blocks are merged, so
independent option blocks do not multiply the work and one representative path
is kept for each reachable state. A nested option inside one arm is offered
only for that arm, and finishing one optional unit keeps the other still-open
decisions. A bound on the state set reports overflow when nested optional
blocks make the frontier too large, so the caller declines the run rather than
falling back to the plain sequence. That walk lives in
:mod:`concordat.rules.nested_cargo_path_walk`.

:mod:`concordat.rules.nested_cargo_arguments` decides what the words on each
path mean; this module only builds the paths it reads.
"""

from __future__ import annotations

import typing as typ

from .nested_cargo_path_walk import (
    COMPILING,
    _Choice,
    _choice_paths,
    _Overflow,
    _words_in,
)
from .nested_cargo_words import (
    _HELP_FLAGS,
    _VALUE_OPTIONS,
    ConditionalWord,
    _first_positional,
    _is_option,
)

if typ.TYPE_CHECKING:
    from .nested_cargo_runs import ArmChoices


class _ArmScan(typ.NamedTuple):
    """The arm words and nested option blocks found on a choice's paths.

    Attributes
    ----------
    by_arm:
        Each arm block's words, in the order cargo reads them.
    nested:
        Word positions of every word in a retained nested option block.
    nested_chains:
        The block chains of those retained nested option blocks.
    """

    by_arm: dict[int, list[str | None]]
    nested: frozenset[int]
    nested_chains: frozenset[tuple[int, ...]]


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
    starts = set(by_arm) - set(arms.next_arm.values())
    if len(starts) != 1:
        return None
    order = _following_arms(next(iter(starts)), by_arm, arms)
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
    words: list[str | ConditionalWord | None], arm: int
) -> list[str | None]:
    """Return the words one arm's path gives the command.

    The unconditional words are on every path, and the chosen arm's own words
    keep their place in the sequence, so the positional read sees the order
    cargo would. Words from the other arms are omitted.

    Returns
    -------
    list[str | None]
        The unconditional words in order, with this arm's conditional words in
        the place they were written.
    """
    path: list[str | None] = []
    for word in words:
        if not isinstance(word, ConditionalWord):
            path.append(word)
        elif word.blocks[-1] == arm:
            path.append(word.word)
    return path


def _arm_paths(
    words: list[str | ConditionalWord | None],
    launch: tuple[int, ...],
    arms: ArmChoices,
) -> list[list[str | None]] | _Overflow | None:
    """Return representative paths through one exhaustive choice.

    A path is known only when every conditional word sits in an arm one block
    below the launch and those arms are the whole of one fully paired
    `if`/`else` chain, or when the blocks beside it are option-only and the
    rest form such a chain. A guarded word, a word the reader cannot see, or
    one nested deeper leaves a path's words uncertain, so no path is returned
    and the caller falls back to reading the unconditional sequence. An option
    that takes no value and is given in a block of its own
    (`if verbose { command.arg("-v") }`) is the exception: it cannot change
    the subcommand, so the choice beside it is still read path by path. A
    value-taking option in a block of its own (`if color { arg("--color") }`)
    is not set aside, because it can take the word of whichever arm runs, so
    each arm is read with and without that block. A nested value-taking option
    is read both present and absent, because its blocks may not run. A
    separator in a set-aside block keeps that block, so its path is not lost.
    A nested option inside one arm is offered only for that arm's path.

    Returns
    -------
    list[list[str | None]] | _Overflow | None
        Representative paths in cargo's read order, one per reachable reader
        state; `_Overflow` when the state frontier exceeds its bound; or None
        when the words do not cover one exhaustive choice.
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
        aside = _retained_aside(aside, scan, words, launch)
    return _choice_paths(_Choice(words, order, frozenset(aside), scan.nested, launch))


def _scan_arms(
    words: list[str | ConditionalWord | None], launch: tuple[int, ...]
) -> _ArmScan | None:
    """Split the conditional words into arm words and nested option blocks.

    A word inside an arm is collected under that arm's block. A word outside
    the arms must be an option that can be ignored or kept: a word that can
    hide the subcommand leaves a path uncertain, and so does a separator: a
    `--` given on one path sends every later word to the program, so the arms'
    help flags no longer excuse the run on that path. A plain switch cannot
    change the subcommand, but a value-taking option can consume a later word,
    so its whole block is retained for the path where its blocks run
    (`if a { if b { --color } }`). A retained call keeps every word it gives,
    including a help flag beside its value-taking option.

    Returns
    -------
    _ArmScan | None
        The arm words and retained nested option positions, or None when a
        word cannot be placed on a path.
    """
    depth = len(launch)
    by_arm: dict[int, list[str | None]] = {}
    outside: dict[tuple[int, ...], list[int]] = {}
    for position, word in enumerate(words):
        if not isinstance(word, ConditionalWord):
            continue
        if _in_an_arm(word, launch):
            by_arm.setdefault(word.blocks[depth], []).append(word.word)
        elif not _is_nestable_option(word):
            return None
        else:
            outside.setdefault(word.blocks, []).append(position)
    chains = _retained_chains(outside, words, depth)
    nested = {position for chain in chains for position in outside[chain]}
    return _ArmScan(by_arm, frozenset(nested), frozenset(chains))


def _retained_chains(
    outside: dict[tuple[int, ...], list[int]],
    words: list[str | ConditionalWord | None],
    depth: int,
) -> set[tuple[int, ...]]:
    """Return the nested block chains whose words stay on the path.

    A nested block is retained when it supplies a value-taking option, because
    that option can consume a later word, and so is any ancestor with words of
    its own so its prerequisite is represented.

    Returns
    -------
    set[tuple[int, ...]]
        The retained block chains.
    """
    primary = {
        chain
        for chain, positions in outside.items()
        if any(_is_value_word(words[position]) for position in positions)
    }
    retained = set(primary)
    for chain in primary:
        retained.update(chain[:length] for length in range(depth + 2, len(chain)))
    return retained & set(outside)


def _is_value_word(word: str | ConditionalWord | None) -> bool:
    """Report whether *word* is a value-taking option word.

    Returns
    -------
    bool
        True when the conditional word is in `_VALUE_OPTIONS`.
    """
    return isinstance(word, ConditionalWord) and word.word in _VALUE_OPTIONS


def _retained_aside(
    aside: set[int],
    scan: _ArmScan,
    words: list[str | ConditionalWord | None],
    launch: tuple[int, ...],
) -> set[int]:
    """Return the aside option blocks that keep their words on the path.

    A block that takes a value can consume a later word, and a block that is
    an ancestor of a retained nested option supplies its prerequisite words
    (such as `--help`) whenever that nested option is offered.

    Returns
    -------
    set[int]
        The aside block ids whose words are kept.
    """
    depth = len(launch)
    ancestors = {
        chain[depth]
        for chain in scan.nested_chains
        if len(chain) > depth and chain[:depth] == launch
    }
    return {
        block
        for block in aside
        if block in ancestors
        or any(word in _VALUE_OPTIONS for word in _words_in(words, block))
    }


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
        return any(word in COMPILING for word in path)
    return first in COMPILING


def _asks_for_help(path: list[str | None]) -> bool:
    """Report whether one path is given a help flag."""
    return any(word in _HELP_FLAGS for word in path)
