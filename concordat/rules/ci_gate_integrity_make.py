"""Find gate recipes that hide a failure.

Only the recipes the `test`, `lint`, `typecheck` and `build` targets reach are
read, and only a command that runs a gate tool counts, so that a tolerated
clean-up (`rm ... || true`) is not a finding.
"""

from __future__ import annotations

import re
import typing as typ

from .make_shell_mode import ShellMode, shell_mode
from .makefile_expansion import expand, single_assignments
from .makefile_reach import reachable, rules_by_target

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .makefile_facts import MakefileInspector

GATE_TARGETS: typ.Final = ("test", "lint", "typecheck", "build")
_TOOLS: typ.Final = re.compile(
    r"(?<![\w.-])(?:cargo|clippy-driver|whitaker|nextest|pytest|ruff|ty|pylint|mypy|"
    r"pyright|interrogate|tsc|eslint|biome|markdownlint(?:-cli2)?|yamllint|"
    r"actionlint|go\s+(?:test|vet|build))(?![\w.-])"
)
_QUOTED: typ.Final = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
# The expansion writes `$$`, a literal dollar, as a NUL.
_SUBSTITUTION: typ.Final = re.compile(r"[$\x00]\(")
_ERREXIT: typ.Final = re.compile(r"(?:^|\s)-[A-Za-z]*e|errexit")
_SWALLOW: typ.Final = re.compile(r"\|\|\s*(?:true|:)(?=\s*(?:;|&&|\)|$))")
_COMPOUND: typ.Final = re.compile(
    r"(?:^|[;&|({]\s*)(?:if|for|while|until|case)\s|\$\$\?|\bexit\b|"
    r"\bset\s+-\w*e|\btrap\b|\bstatus=|\brc="
)
_PROBE: typ.Final = re.compile(r"\b(?:command\s+-v|which|--version)\b")


class Masked(typ.TypedDict):
    """A gate recipe line whose failure does not fail the target."""

    line: int
    target: str
    how: str


class MakeFacts(typ.TypedDict):
    """What the Makefile walk found, and what it could not read."""

    masked: list[Masked]
    problems: list[str]


def _closing(text: str, opening: int) -> int:
    """Return the index of the parenthesis closing the one at *opening*."""
    depth = 0
    for index in range(opening, len(text)):
        depth += {"(": 1, ")": -1}.get(text[index], 0)
        if not depth:
            return index
    return len(text) - 1


def without_substitutions(text: str) -> str:
    """Blank `$(shell ...)` and `$$(...)`, whose statuses are their own."""
    while match := _SUBSTITUTION.search(text):
        end = _closing(text, match.end() - 1)
        text = f"{text[: match.start()]}V{text[end + 1 :]}"
    return text


def _flatten(text: str, values: cabc.Mapping[str, str]) -> str:
    """Join continuations, expand variables and blank quoted text."""
    joined = re.sub(r"\\\n\s*", " ", text)
    text = blank_quoted(expand(joined, values).text)
    return without_substitutions(text).lstrip("@+- \t")


def blank_quoted(text: str) -> str:
    """Replace each quoted string, which holds no command of the line's own."""
    return _QUOTED.sub("Q", text)


def _runs_tool(command: str) -> bool:
    """Return whether shell text runs a gate tool rather than probing for one."""
    return bool(_TOOLS.search(command)) and not _PROBE.search(command)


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


def _line_faults(recipe: cabc.Mapping[str, object], line: str) -> list[str]:
    """Return how one recipe line hides a failure."""
    checks = (
        (
            bool(recipe.get("ignore_errors")) and _runs_tool(line),
            "the `-` prefix ignores the exit status",
        ),
        (_swallowed(line), "`|| true` discards the exit status"),
        (_sequenced(line), "`;` discards the exit status"),
    )
    return [how for holds, how in checks if holds]


def _oneshell_fault(lines: list[str]) -> bool:
    """Return whether a one-shell recipe without `-e` loses an earlier status."""
    if any(_COMPOUND.search(line) for line in lines):
        return False
    return any(_runs_tool(line) for line in lines[:-1])


def masked_recipes(
    checkout_makefile: object, *, inspect: MakefileInspector
) -> MakeFacts:
    """Return the gate recipe lines that hide a failure.

    Parameters
    ----------
    checkout_makefile:
        The path of the root Makefile, which exists.
    inspect:
        Reads the Makefile's facts.

    Returns
    -------
    MakeFacts
        The masked lines, and a sentence for each thing that was not read.
    """
    facts = inspect(typ.cast("typ.Any", checkout_makefile))
    report = facts.report
    problems: list[str] = []
    if facts.status != "complete":
        problems.append("the Makefile did not parse completely")
    if report["includes"]:
        problems.append("the Makefile includes files this rule does not read")
    values = single_assignments(report["variables"])
    index = rules_by_target(report)
    reached = reachable(index, values, [t for t in GATE_TARGETS if t in index]).names
    is_oneshell = shell_mode(index.keys(), values) is ShellMode.ONE_SHELL
    stops_early = any(
        _ERREXIT.search(str(variable.get("raw_value", "")))
        for variable in report["variables"]
        if variable.get("name") == ".SHELLFLAGS"
    )
    masked: list[Masked] = []
    for rule in report["rules"]:
        targets = [t for t in rule["targets"] if t in reached]
        if ".IGNORE" in rule["targets"]:
            ignored = set(rule["prerequisites"])
            if not ignored or ignored & set(reached):
                masked.append(
                    Masked(line=0, target=".IGNORE", how="`.IGNORE` covers a gate")
                )
        if not targets:
            continue
        lines: list[str] = []
        for recipe in rule["recipes"]:
            line = _flatten(recipe["text"], values)
            lines.append(line)
            masked.extend(
                Masked(
                    line=recipe["location"]["start_line"], target=targets[0], how=how
                )
                for how in _line_faults(recipe, line)
            )
        if is_oneshell and not stops_early and _oneshell_fault(lines):
            masked.append(
                Masked(
                    line=rule["recipes"][0]["location"]["start_line"],
                    target=targets[0],
                    how="`.ONESHELL` without `-e` discards earlier statuses",
                )
            )
    return MakeFacts(masked=masked, problems=problems)
