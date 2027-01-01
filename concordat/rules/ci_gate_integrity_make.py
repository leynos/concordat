"""Find gate recipes that hide a failure.

Only the recipes the `test`, `lint`, `typecheck` and `build` targets reach are
read, and only a command that runs a gate tool counts, so that a tolerated
clean-up (`rm ... || true`) is not a finding.
"""

from __future__ import annotations

import dataclasses
import re
import typing as typ

from .ci_gate_integrity_text import blank_quoted, without_substitutions
from .make_shell_mode import ShellMode, shell_mode
from .makefile_expansion import expand, single_assignments
from .makefile_reach import reachable, rules_by_target

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    from .makefile_facts import MakefileFacts, MakefileInspector

GATE_TARGETS: typ.Final = ("test", "lint", "typecheck", "build")
_TOOLS: typ.Final = frozenset({
    "cargo",
    "clippy-driver",
    "whitaker",
    "nextest",
    "pytest",
    "ruff",
    "ty",
    "pylint",
    "mypy",
    "pyright",
    "interrogate",
    "tsc",
    "eslint",
    "biome",
    "markdownlint",
    "markdownlint-cli2",
    "yamllint",
    "actionlint",
})
# Commands that run the tool named among their arguments. `V` stands for a
# substitution or a reference the expansion could not settle.
_LAUNCHERS: typ.Final = frozenset({
    "uv",
    "uvx",
    "npx",
    "bun",
    "bunx",
    "pnpm",
    "python",
    "python3",
    "env",
    "timeout",
    "nice",
    "V",
})
_KEYWORDS: typ.Final = frozenset({"if", "then", "else", "elif", "do", "!", "time"})
_ASSIGNMENT: typ.Final = re.compile(r"^\w+\+?=")
_COMMAND_BREAK: typ.Final = re.compile(r"&&|\|\||[;|&(){}]")
_ERREXIT: typ.Final = re.compile(r"(?:^|\s)-[A-Za-z]*e|errexit")
_SWALLOW: typ.Final = re.compile(r"\|\|\s*(?:true|:)(?=\s*(?:;|&&|\)|$))")
_COMPOUND: typ.Final = re.compile(
    r"(?:^|[;&|({]\s*)(?:if|for|while|until|case)\s|\$\$\?|\bexit\b|"
    r"\bset\s+-\w*e|\btrap\b|\bstatus=|\brc="
)
_PROBE: typ.Final = re.compile(r"\b(?:command\s+-v|which)\b|(?<![\w-])--version\b")


class Masked(typ.TypedDict):
    """A gate recipe line whose failure does not fail the target."""

    line: int
    target: str
    how: str


class MakeFacts(typ.TypedDict):
    """What the Makefile walk found, and what it could not read."""

    masked: list[Masked]
    problems: list[str]


@dataclasses.dataclass(frozen=True, slots=True)
class _Shell:
    """How the Makefile runs its recipes."""

    values: cabc.Mapping[str, str]
    is_oneshell: bool
    stops_early: bool

    @property
    def loses_statuses(self) -> bool:
        """Whether a one-shell recipe can pass over a failed command."""
        return self.is_oneshell and not self.stops_early


def _flatten(text: str, values: cabc.Mapping[str, str]) -> str:
    """Join continuations, expand variables and blank quoted text."""
    joined = re.sub(r"\\\n\s*", " ", text)
    text = blank_quoted(expand(joined, values).text)
    return without_substitutions(text).lstrip("@+- \t")


def _is_preamble(word: str) -> bool:
    """Return whether a word comes before the command it belongs to."""
    return word in _KEYWORDS or bool(_ASSIGNMENT.match(word))


def _tool_name(word: str) -> str:
    """Return the tool a word names, without its path or version."""
    return word.rsplit("/", 1)[-1].split("==")[0].split("@")[0]


def _command_runs_tool(words: list[str]) -> bool:
    """Return whether one simple command executes a gate tool."""
    while words and _is_preamble(words[0].lstrip("@+-")):
        words = words[1:]
    if not words:
        return False
    head = _tool_name(words[0].lstrip("@+-"))
    if head == "go":
        return bool({"test", "vet", "build"} & set(words[1:2]))
    # `python -c` runs its string; what follows is only its arguments.
    launches = head in _LAUNCHERS and not (head.startswith("python") and "-c" in words)
    candidates = words[1:] if launches else []
    return head in _TOOLS or any(_tool_name(word) in _TOOLS for word in candidates)


def _runs_tool(text: str) -> bool:
    """Return whether shell text runs a gate tool rather than probing for one."""
    return any(
        _command_runs_tool(command.split())
        for command in _COMMAND_BREAK.split(text)
        if not _PROBE.search(command)
    )


def _swallowed(line: str) -> bool:
    """Return whether `|| true` covers a command that runs a gate tool."""
    return any(
        _runs_tool(re.split(r";|&&", line[: match.start()])[-1])
        for match in _SWALLOW.finditer(line)
    )


def _sequenced(line: str) -> bool:
    """Return whether `;` discards a gate tool's status."""
    if _COMPOUND.search(line):
        return False
    *earlier, last = [part.strip() for part in line.split(";")]
    return bool(last) and any(_runs_tool(part.split("&&")[-1]) for part in earlier)


def _line_faults(
    recipe: cabc.Mapping[str, object], line: str, shell: _Shell
) -> list[str]:
    """Return how one recipe line hides a failure."""
    ignored = bool(recipe.get("ignore_errors")) and _runs_tool(line)
    checks = (
        (ignored, "the `-` prefix ignores the exit status"),
        (_swallowed(line), "`|| true` discards the exit status"),
        # A shell with `-e` stops at the failing command, `;` or not.
        (
            not shell.stops_early and _sequenced(line),
            "`;` discards the exit status",
        ),
    )
    return [how for holds, how in checks if holds]


def _oneshell_fault(lines: list[str]) -> bool:
    """Return whether a one-shell recipe without `-e` loses an earlier status."""
    # A comment line is not the command whose status the recipe ends with.
    lines = [line for line in lines if line and not line.startswith("#")]
    if any(map(_COMPOUND.search, lines)):
        return False
    return any(map(_runs_tool, lines[:-1]))


def _rule_faults(
    rule: cabc.Mapping[str, typ.Any], target: str, shell: _Shell
) -> cabc.Iterator[Masked]:
    """Yield the faults of one reached rule's recipes."""
    lines: list[str] = []
    for recipe in rule["recipes"]:
        line = _flatten(recipe["text"], shell.values)
        lines.append(line)
        number = recipe["location"]["start_line"]
        for how in _line_faults(recipe, line, shell):
            yield Masked(line=number, target=target, how=how)
    if shell.loses_statuses and _oneshell_fault(lines):
        yield Masked(
            line=rule["recipes"][0]["location"]["start_line"],
            target=target,
            how="`.ONESHELL` without `-e` discards earlier statuses",
        )


def _ignores_a_gate(rule: cabc.Mapping[str, typ.Any], reached: set[str]) -> bool:
    """Return whether a rule is an `.IGNORE` that covers a gate target."""
    if ".IGNORE" not in rule["targets"] or not reached:
        return False
    ignored = set(rule["prerequisites"])
    return not ignored or bool(ignored & reached)


def _stops_early(
    variables: cabc.Iterable[cabc.Mapping[str, object]],
    values: cabc.Mapping[str, str],
) -> bool:
    """Return whether `.SHELLFLAGS` asks for errexit, or may do."""
    flags = (
        expand(str(variable.get("raw_value", "")), values)
        for variable in variables
        if variable.get("name") == ".SHELLFLAGS"
    )
    # Unsettled flags could hold `-e`, so nothing is claimed about them.
    return any(
        not flag.is_resolved or _ERREXIT.search(flag.text) is not None for flag in flags
    )


def _unread(facts: MakefileFacts) -> list[str]:
    """Return why the Makefile was not read in full."""
    checks = (
        (facts.status != "complete", "the Makefile did not parse completely"),
        (
            bool(facts.report["includes"]),
            "the Makefile includes files this rule does not read",
        ),
    )
    return [why for holds, why in checks if holds]


def masked_recipes(makefile: pathlib.Path, *, inspect: MakefileInspector) -> MakeFacts:
    """Return the gate recipe lines that hide a failure.

    Parameters
    ----------
    makefile:
        The path of the root Makefile, which exists.
    inspect:
        Reads the Makefile's facts.

    Returns
    -------
    MakeFacts
        The masked lines, and a sentence for each thing that was not read.
    """
    facts = inspect(makefile)
    report = facts.report
    values = single_assignments(report["variables"])
    index = rules_by_target(report)
    starts = [target for target in GATE_TARGETS if target in index]
    reached = set(reachable(index, values, starts).names)
    shell = _Shell(
        values=values,
        is_oneshell=shell_mode(index.keys(), values) is ShellMode.ONE_SHELL,
        stops_early=_stops_early(report["variables"], values),
    )
    masked: list[Masked] = []
    for rule in report["rules"]:
        if _ignores_a_gate(rule, reached):
            masked.append(
                Masked(line=0, target=".IGNORE", how="`.IGNORE` covers a gate")
            )
        if targets := [t for t in rule["targets"] if t in reached]:
            masked.extend(_rule_faults(rule, targets[0], shell))
    return MakeFacts(masked=masked, problems=_unread(facts))
