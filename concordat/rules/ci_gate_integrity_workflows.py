"""Read the workflow facts of the CI gate integrity rule.

Two facts come from workflows and composite actions: the steps that run a gate
target but cannot fail the run (or never run), and the `uses:` references to
another repository that are not a full commit.

The reading is deliberately narrow. A step counts as a gate step only when it
calls `make` with a test, lint or typecheck goal, and only a literal
`continue-on-error: true` or a constant-false `if` is reported. An expression
the reader cannot settle is not reported.
"""

from __future__ import annotations

import collections
import re
import typing as typ

from .gate_scope_workflow_model import is_never, logical_lines
from .interrogate_invocation import command_words, lex_segments

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .workflow_evidence import WorkflowFile

GATE_GOAL: typ.Final = re.compile(r"^(?:test|lint|typecheck)(?:-[\w-]+)?$")
_FULL_SHA: typ.Final = re.compile(r"^[0-9a-fA-F]{40}$")
# After these, `make` runs another Makefile; after those, a word is not a goal.
_ELSEWHERE: typ.Final = ("-C", "--directory", "-f", "--file", "--makefile")
_TAKES_VALUE: typ.Final = frozenset({
    "-I",
    "-o",
    "-W",
    "--include-dir",
    "--old-file",
    "--assume-old",
    "--what-if",
    "--assume-new",
    "--new-file",
})
_LOCAL_PREFIXES: typ.Final = ("./", "docker://")
_FIRST_PARTY: typ.Final = ("actions/", "github/", "leynos/")


class SoftStep(typ.TypedDict):
    """A gate step or job whose failure cannot fail the run."""

    path: str
    job: str
    step: str
    reason: str


class Unpinned(typ.TypedDict):
    """A reference to another repository that is not a full commit."""

    path: str
    uses: str
    count: int


def run_commands(script: str) -> cabc.Iterator[list[str]]:
    """Yield the words of each simple command in a `run` script.

    Yields
    ------
    list[str]
        A command's words, past any environment prefix.
    """
    for _number, line in logical_lines(script):
        for segment in lex_segments(line) or []:
            if words := command_words(segment):
                yield words


def _goals(arguments: list[str]) -> list[str]:
    """Return the goals among a `make` command's arguments."""
    if any(word.startswith(_ELSEWHERE) for word in arguments):
        return []
    return [
        word
        for previous, word in zip(["", *arguments], arguments, strict=False)
        if previous not in _TAKES_VALUE and not word.startswith("-") and "=" not in word
    ]


def make_goals(script: str) -> list[str]:
    """Return the goals of each `make` command in a script.

    A `make -C` or `make -f` call runs another Makefile, so its goals are left
    out.

    Returns
    -------
    list[str]
        The goals, in the order the script names them.
    """
    return [
        goal
        for words in run_commands(script)
        if words[0] == "make"
        for goal in _goals(words[1:])
    ]


def _jobs(workflow: WorkflowFile) -> cabc.Iterator[tuple[str, dict[str, object]]]:
    """Yield each job of a workflow that is a mapping."""
    parsed = workflow["parsed"]
    jobs = parsed.get("jobs") if isinstance(parsed, dict) else None
    if isinstance(jobs, dict):
        for name, job in jobs.items():
            if isinstance(job, dict):
                yield str(name), typ.cast("dict[str, object]", job)


def _steps(holder: object) -> list[dict[str, object]]:
    """Return the mapping steps of a job or a composite action's `runs`.

    Returns
    -------
    list[dict[str, object]]
        The steps, or none when *holder* has no step list.
    """
    steps = holder.get("steps") if isinstance(holder, dict) else None
    if not isinstance(steps, list):
        return []
    return [typ.cast("dict[str, object]", s) for s in steps if isinstance(s, dict)]


def _tolerates(holder: dict[str, object]) -> bool:
    """Return whether `continue-on-error` is literally true."""
    value = holder.get("continue-on-error")
    return value is True or (isinstance(value, str) and value.strip() == "true")


def _soft_reasons(job: dict[str, object], step: dict[str, object]) -> list[str]:
    """Return why a step of a job cannot fail the run, or never runs.

    A job that sets `continue-on-error` itself is not reported: GitHub still
    shows that job as failed, so nothing is hidden.

    Returns
    -------
    list[str]
        One sentence per reason.
    """
    checks = (
        (_tolerates(step), "the step sets continue-on-error"),
        (is_never(step.get("if")), "the step's `if` is constant false"),
        (is_never(job.get("if")), "the job's `if` is constant false"),
    )
    return [reason for holds, reason in checks if holds]


def _gate_label(position: int, step: dict[str, object]) -> str | None:
    """Return the label of a step that runs a gate target, else ``None``."""
    run = step.get("run")
    if not isinstance(run, str):
        return None
    goals = [goal for goal in make_goals(run) if GATE_GOAL.match(goal)]
    return f"step {position} (make {' '.join(goals)})" if goals else None


def _job_soft_steps(
    path: str, name: str, job: dict[str, object]
) -> cabc.Iterator[SoftStep]:
    """Yield the gate steps of one job that cannot fail the run."""
    for position, step in enumerate(_steps(job), start=1):
        if label := _gate_label(position, step):
            for reason in _soft_reasons(job, step):
                yield SoftStep(path=path, job=name, step=label, reason=reason)


def soft_steps(workflows: list[WorkflowFile]) -> list[SoftStep]:
    """Return every gate step whose failure cannot fail the run.

    Returns
    -------
    list[SoftStep]
        One entry per step and reason, in file order.
    """
    return [
        found
        for workflow in workflows
        for name, job in _jobs(workflow)
        for found in _job_soft_steps(workflow["path"], name, job)
    ]


def steps_of(workflow: WorkflowFile) -> cabc.Iterator[dict[str, object]]:
    """Yield every step of a workflow or composite action.

    Yields
    ------
    dict[str, object]
        Each step that is a mapping.
    """
    for _name, job in _jobs(workflow):
        yield from _steps(job)
    parsed = workflow["parsed"]
    yield from _steps(parsed.get("runs") if isinstance(parsed, dict) else None)


def _references(workflow: WorkflowFile) -> cabc.Iterator[object]:
    """Yield every `uses` value of a workflow or composite action."""
    for _name, job in _jobs(workflow):
        yield job.get("uses")
    for step in steps_of(workflow):
        yield step.get("uses")


def _is_unpinned(uses: str) -> bool:
    """Return whether a reference to another repository is not a full commit."""
    if uses.startswith(_LOCAL_PREFIXES):
        return False
    _, separator, ref = uses.rpartition("@")
    return not separator or not _FULL_SHA.match(ref)


def unpinned_references(files: list[WorkflowFile]) -> list[Unpinned]:
    """Return each external `uses` that is not a full commit, with its count per file.

    Returns
    -------
    list[Unpinned]
        The references, third-party owners first, then in file order.
    """
    counts = collections.Counter(
        (workflow["path"], uses.strip())
        for workflow in files
        for uses in _references(workflow)
        if isinstance(uses, str) and _is_unpinned(uses.strip())
    )
    found = [
        Unpinned(path=path, uses=uses, count=count)
        for (path, uses), count in counts.items()
    ]
    return sorted(found, key=lambda entry: entry["uses"].startswith(_FIRST_PARTY))
