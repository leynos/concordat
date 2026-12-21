"""Place each command of a recipe line among the `if` branches around it.

A command inside `if probe; then A; else B; fi` runs on only one branch, so it
is not certain to have run. The walk of a Makefile's `test` target asks this
module which earlier preparations are certain before a pass.
"""

from __future__ import annotations

import dataclasses
import typing as typ

if typ.TYPE_CHECKING:
    from .nested_cargo_pass_signature import Signature
    from .nested_cargo_scripts import ScriptCommand


@dataclasses.dataclass(frozen=True, slots=True)
class Prepared:
    """Hold one certain preparation and what it builds."""

    signature: Signature
    is_warmed: bool
    targets: tuple[str, ...] = ()


_OPENS_CONDITIONAL: typ.Final = frozenset({
    "if",
    "while",
    "until",
    "for",
    "case",
    "select",
})
_CLOSES_CONDITIONAL: typ.Final = frozenset({"fi", "done", "esac"})
_BRANCH_WORDS: typ.Final = frozenset({"else", "elif"})
type Path = tuple[tuple[int, int], ...]
type Produced = list[tuple[int, list[Prepared]]]


class Site(typ.NamedTuple):
    """Hold the command a preparation must precede: its index and branch path."""

    end: int
    path: Path


def _first_word(command: ScriptCommand) -> str:
    """Return the first word of a command, past Make's prefixes and continuations."""
    for word in command.text.replace("\\\n", " ").split():
        stripped = word.lstrip("@-+")
        if stripped:
            return stripped
    return ""


class Structure:
    """Hold where each command of a line sits among its `if` branches.

    A command inside `if probe; then A; else B; fi` runs on only one branch,
    so it is not certain to have run. Both branches doing the same thing is a
    preparation all the same: the probe picks the runner (`cargo nextest run`
    or `cargo test`), not what is built. `paths` gives each command's chain of
    (group, branch) pairs, `spans` the first and last command of each group,
    and `kinds` records which groups are an `if` that ends in an `else`.
    """

    def __init__(self, commands: list[ScriptCommand]) -> None:
        """Index the groups and branches of the line's commands."""
        self.commands = commands
        self.paths: list[Path] = []
        self.spans: dict[int, tuple[int, int]] = {}
        self.is_two_way: set[int] = set()
        self.branches: dict[int, set[int]] = {}
        stack: list[list[int]] = []
        kinds: dict[int, str] = {}
        for index, command in enumerate(commands):
            word = _first_word(command)
            self._step(index, word, stack, kinds)

    def _step(
        self, index: int, word: str, stack: list[list[int]], kinds: dict[int, str]
    ) -> None:
        """Place one command, opening, switching or closing a group as it reads."""
        self._switch(word, stack, kinds)
        self._close(index, word, stack)
        self.paths.append(tuple((group, branch) for group, branch in stack))
        for group, branch in stack:
            self.branches.setdefault(group, set()).add(branch)
        self._open(index, word, stack, kinds)

    def _switch(self, word: str, stack: list[list[int]], kinds: dict[int, str]) -> None:
        """Move to the next branch of the open group on `else` or `elif`."""
        if word not in _BRANCH_WORDS or not stack:
            return
        stack[-1][1] += 1
        if word == "else" and kinds[stack[-1][0]] == "if":
            self.is_two_way.add(stack[-1][0])

    def _close(self, index: int, word: str, stack: list[list[int]]) -> None:
        """End the open group on `fi`, `done` or `esac`."""
        if word not in _CLOSES_CONDITIONAL or not stack:
            return
        group, _branch = stack.pop()
        self.spans[group] = (self.spans[group][0], index)

    def _open(
        self, index: int, word: str, stack: list[list[int]], kinds: dict[int, str]
    ) -> None:
        """Open a group on `if`, a loop or `case`."""
        if word not in _OPENS_CONDITIONAL:
            return
        group = len(kinds)
        kinds[group] = word
        self.spans[group] = (index, index)
        stack.append([group, 0])

    def _gates(self, start: int, end: int) -> bool:
        """Return whether every command in [start, end) stops the line on failure."""
        return all(command.gates_next for command in self.commands[start:end])

    def _branch_start(self, path: Path) -> int:
        """Return the first command of the branch context *path* names."""
        return next((i for i, other in enumerate(self.paths) if other == path), 0)

    def _context_start(self, path: Path) -> int:
        """Return where the context *path* begins; the whole line when it is empty."""
        return self._branch_start(path) if path else 0

    def _context_last(self, path: Path) -> int:
        """Return the last command inside the context *path*, nested groups included."""
        inside = [i for i, other in enumerate(self.paths) if other[: len(path)] == path]
        return inside[-1]

    def is_certain(
        self, item: Prepared, produced: Produced, origin: int, site: Site
    ) -> bool:
        """Return whether *item*, prepared by command *origin*, precedes *site*.

        Returns
        -------
        bool
            True when the item runs on every path to the command at the site:
            in the same branch context with every command between gating, or
            lifted out of a two-way `if` whose every branch prepared the same
            item.
        """
        path = self.paths[origin]
        if site.path[: len(path)] == path:
            return self._gates(self._context_start(path), site.end)
        group = self._lifted_group(path, site.path)
        if group is None:
            return False
        return self._every_branch(group, item, produced) and self._gates_around(
            group, site
        )

    def _lifted_group(self, path: Path, end_path: Path) -> int | None:
        """Return the two-way `if` that *path* sits one level inside, if any."""
        depth = len(end_path)
        if len(path) != depth + 1 or path[:depth] != end_path:
            return None
        group = path[depth][0]
        return group if group in self.is_two_way else None

    def _every_branch(self, group: int, item: Prepared, produced: Produced) -> bool:
        """Return whether every branch of *group* certainly prepared *item*."""
        return all(
            self._branch_made((group, branch), item, produced)
            for branch in self.branches.get(group, set())
        )

    def _branch_made(
        self, here: tuple[int, int], item: Prepared, produced: Produced
    ) -> bool:
        """Return whether the branch *here* certainly prepared *item*."""
        return any(
            item in found and self._runs_in_branch(origin, here)
            for origin, found in produced
        )

    def _runs_in_branch(self, origin: int, here: tuple[int, int]) -> bool:
        """Return whether command *origin* sits in branch *here* and certainly runs.

        Every command of the branch before its last must stop the branch on
        failure, or an earlier `false && cargo ...` would skip the preparation
        and the branch would still succeed.

        Returns
        -------
        bool
            True when the command is in the branch and every command before the
            branch's last gates.
        """
        path = self.paths[origin]
        if not path or path[-1] != here:
            return False
        return self._gates(self._branch_start(path), self._context_last(path))

    def _gates_around(self, group: int, site: Site) -> bool:
        """Return whether commands around the group's span stop the line on failure."""
        first, last = self.spans[group]
        before = self._context_start(site.path)
        return self._gates(before, first) and self._gates(last, site.end)

    def certain_before(self, produced: Produced, site: Site) -> list[Prepared]:
        """Return what the earlier commands prepared that is sure to precede *site*."""
        return list(
            dict.fromkeys(
                item
                for origin, found in produced
                for item in found
                if self.is_certain(item, produced, origin, site)
            )
        )
