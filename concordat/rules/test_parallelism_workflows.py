"""Read the test and lint commands the workflows and composite actions run.

Each `run` step is read once per matrix combination, with `${{ matrix.name }}`
filled in. A step's environment is the workflow's, then the job's, then the
step's own: `PYTEST_ADDOPTS` there reaches every pytest command in the step,
and `NEXTEST_TEST_THREADS: 1` pins the step's tests to one thread.

A job whose matrix is computed by an expression cannot be filled in; if it
looks like it runs tests it is a problem fact rather than a silent skip.
"""

from __future__ import annotations

import re
import typing as typ

from .gate_scope_matrix import fill
from .gate_scope_workflow_model import Place, StepRun, places, step_runs
from .interrogate_invocation import lex_segments
from .make_commands import blank_references
from .makefile_expansion import joined
from .test_parallelism_commands import (
    KIND_SERIAL_LANE,
    RUNS_TESTS,
    SERIAL,
    Config,
    Use,
    uses_in,
)
from .test_parallelism_make import distinct

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .markdown_envelope import WorkflowFile

_STEP_NUMBER: typ.Final = re.compile(r"step (\d+)\)$")
_SERIAL_ENVIRONMENT: typ.Final = ("NEXTEST_TEST_THREADS", "RUST_TEST_THREADS")


def _environment(*scopes: object, combination: dict[str, object]) -> dict[str, str]:
    """Return the merged `env` of the scopes given, outermost first."""
    merged: dict[str, str] = {}
    for scope in scopes:
        env = scope.get("env") if isinstance(scope, dict) else None
        if isinstance(env, dict):
            merged.update({
                str(name): fill(str(value), combination) for name, value in env.items()
            })
    return merged


def _site(path: str, place: Place) -> str:
    """Return the name a policy exemption uses for a job or action."""
    return (
        f"{path}:{place.label.removeprefix('job ')}"
        if place.label != "action"
        else path
    )


def _raw_step(place: Place, run: StepRun) -> object:
    """Return the step mapping a `StepRun` was read from."""
    matched = _STEP_NUMBER.search(run.source)
    steps = place.steps if isinstance(place.steps, list) else []
    if matched is None or not 0 < int(matched.group(1)) <= len(steps):
        return None
    return steps[int(matched.group(1)) - 1]


def _step_uses(
    workflow: WorkflowFile,
    place: Place,
    run: StepRun,
    combination: dict[str, object],
    config: Config,
    problems: list[str],
) -> list[Use]:
    """Return the uses in one `run` step, with its environment applied."""
    parsed = workflow["parsed"]
    jobs = parsed.get("jobs") if isinstance(parsed, dict) else None
    job = jobs.get(place.label.removeprefix("job ")) if isinstance(jobs, dict) else None
    env = _environment(parsed, job, _raw_step(place, run), combination=combination)
    path = workflow["path"]
    site = _site(path, place)
    source = f"{path} {run.source}"
    found: list[Use] = []
    segments: list[list[str]] = []
    for line in run.lines:
        read = lex_segments(blank_references(joined(line)))
        if read is not None:
            segments.extend(read)
        elif RUNS_TESTS.search(line):
            problems.append(f"{source}: cannot read the command line {line.strip()!r}")
    found.extend(
        uses_in(
            segments,
            site=site,
            source=source,
            config=config,
            addopts=env.get("PYTEST_ADDOPTS", ""),
        )
    )
    found.extend(
        {
            "kind": KIND_SERIAL_LANE,
            "site": site,
            "source": source,
            "command": f"env {name}=1",
            "state": SERIAL,
            "detail": f"{name}=1",
        }
        for name in _SERIAL_ENVIRONMENT
        if env.get(name) == "1"
    )
    return found


def _place_uses(
    workflow: WorkflowFile, place: Place, config: Config, problems: list[str]
) -> list[Use]:
    """Return the uses in one job or action, once per matrix combination."""
    if place.combinations is None:
        if RUNS_TESTS.search(repr(place.steps)):
            problems.append(
                f"{workflow['path']} ({place.label}): the matrix is computed by an "
                "expression, so its commands cannot be filled in"
            )
        return []
    found: list[Use] = []
    for combination in place.combinations:
        found.extend(
            use
            for run in step_runs(place, combination)
            for use in _step_uses(workflow, place, run, combination, config, problems)
        )
    return found


def workflow_uses(
    files: cabc.Iterable[WorkflowFile], config: Config, problems: list[str]
) -> list[Use]:
    """Return the test and lint commands in every workflow and action given.

    Returns
    -------
    list[Use]
        One entry per recognised command, deduplicated.
    """
    found: list[Use] = []
    for workflow in files:
        if workflow["error"] is not None:
            problems.append(f"{workflow['path']}: {workflow['error']}")
            continue
        for place in places(workflow["parsed"]):
            found.extend(_place_uses(workflow, place, config, problems))
    return distinct(found)
