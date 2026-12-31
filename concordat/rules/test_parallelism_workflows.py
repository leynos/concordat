"""Read the test and lint commands the workflows and composite actions run.

Each `run` step is read once per matrix combination, with `${{ matrix.name }}`
filled in. A step's environment is the workflow's, then the job's, then the
step's own: `PYTEST_ADDOPTS` there reaches every pytest command in the step,
and `NEXTEST_TEST_THREADS: 1` pins the step's tests to one thread.

When a matrix is computed, literal commands remain visible. References to
unknown matrix values stay unresolved.
"""

from __future__ import annotations

import re
import typing as typ

from .checkout_reader import within_checkout
from .gate_scope_matrix import fill
from .gate_scope_workflow_model import Place, StepRun, is_never, places, step_runs
from .interrogate_invocation import lex_segments
from .make_commands import blank_references
from .makefile_expansion import joined
from .test_parallelism_commands import (
    KIND_SERIAL_LANE,
    RUNS_TESTS,
    SERIAL,
    Config,
    Use,
    Where,
    uses_in,
)
from .test_parallelism_files import (
    declares_pytest,
    pylint_config_jobs,
    pytest_config_parallel,
)
from .test_parallelism_make import distinct

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    from .checkout_reader import WorkflowFile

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


class _Settings(typ.NamedTuple):
    """Cache tool settings by the working directory selected by Actions."""

    root: pathlib.Path
    cache: dict[tuple[pathlib.Path, pathlib.Path], Config]
    problems: list[str]

    def for_step(self, run: StepRun) -> Config:
        """Look up the nearest configuration without leaving the checkout."""
        path = self.root / (run.directory or ".")
        if not within_checkout(self.root, path, "read-test-settings"):
            self.problems.append(f"{run.source}: cannot resolve working directory")
            return Config(pytest_parallel=False, pylint_jobs=False)
        start = path.resolve()
        found = (self._nearest(start, declares_pytest), self._nearest(start, _has_file))
        if found not in self.cache:
            pytest_at, pylint_at = found
            self.cache[found] = Config(
                pytest_config_parallel(pytest_at, self.problems),
                pylint_config_jobs(pylint_at, self.problems),
            )
        return self.cache[found]

    def _nearest(
        self,
        directory: pathlib.Path,
        holds: cabc.Callable[[pathlib.Path], bool],
    ) -> pathlib.Path:
        """Return the first directory from *directory* up that *holds* settings."""
        while directory != self.root and not holds(directory):
            directory = directory.parent
        return directory


def _has_file(directory: pathlib.Path) -> bool:
    """Return whether *directory* holds a file the pylint reader consults."""
    names = ("pyproject.toml", "setup.cfg", "tox.ini", ".pylintrc", "pylintrc")
    return any((directory / name).is_file() for name in names)


class _Context(typ.NamedTuple):
    """One workflow job or action in one matrix combination."""

    workflow: WorkflowFile
    place: Place
    combination: dict[str, object]
    config: _Settings
    problems: list[str]


def _segments(run: StepRun, source: str, problems: list[str]) -> list[list[str]]:
    """Return the simple commands of *run*, recording each line it cannot read."""
    segments: list[list[str]] = []
    for line in run.lines:
        read = lex_segments(blank_references(joined(line)))
        if read is not None:
            segments.extend(read)
        elif RUNS_TESTS.search(line):
            problems.append(f"{source}: cannot read the command line {line.strip()!r}")
    return segments


def _overridden(segments: list[list[str]], name: str) -> bool:
    """Return whether a command sets *name* to something other than one."""
    return any(
        word.startswith(f"{name}=") and word != f"{name}=1"
        for words in segments
        for word in words
    )


def _serial_environment(
    env: dict[str, str], where: Where, segments: list[list[str]]
) -> list[Use]:
    """Return a serial lane for each thread-count variable pinned to one.

    A command-level assignment replaces the inherited value for that command,
    so a variable some command overrides is not reported as pinned.

    Returns
    -------
    list[Use]
        One serial lane per variable pinned to one and not overridden.
    """
    return [
        {
            "kind": KIND_SERIAL_LANE,
            "site": where.site,
            "source": where.source,
            "command": f"env {name}=1",
            "state": SERIAL,
            "detail": f"{name}=1",
        }
        for name in _SERIAL_ENVIRONMENT
        if env.get(name) == "1" and not _overridden(segments, name)
    ]


def _step_uses(context: _Context, run: StepRun) -> list[Use]:
    """Return the uses in one `run` step, with its environment applied."""
    workflow, place = context.workflow, context.place
    parsed = workflow["parsed"]
    jobs = parsed.get("jobs") if isinstance(parsed, dict) else None
    job = jobs.get(place.label.removeprefix("job ")) if isinstance(jobs, dict) else None
    env = _environment(
        parsed, job, _raw_step(place, run), combination=context.combination
    )
    where = Where(_site(workflow["path"], place), f"{workflow['path']} {run.source}")
    segments = _segments(run, where.source, context.problems)
    addopts = env.get("PYTEST_ADDOPTS", "")
    return [
        *uses_in(segments, where, context.config.for_step(run), addopts),
        *_serial_environment(env, where, segments),
    ]


_COVERAGE = "leynos/shared-actions/.github/actions/generate-coverage@"


def _worker_input(step: object) -> str | None:
    """Read only explicit overrides on the shared coverage generator."""
    if not isinstance(step, dict) or is_never(step.get("if")):
        return None
    if not str(step.get("uses", "")).startswith(_COVERAGE):
        return None
    inputs = step.get("with")
    if not isinstance(inputs, dict) or "pytest-workers" not in inputs:
        return None
    value = inputs.get("pytest-workers")
    return "" if value is None else str(value).strip()


def _coverage_uses(context: _Context) -> list[Use]:
    """Read the action input as an explicit xdist count, independent of addopts."""
    path = context.workflow["path"]
    place = context.place
    steps = place.steps if isinstance(place.steps, list) else []
    found: list[Use] = []
    for number, step in enumerate(steps, 1):
        raw = _worker_input(step)
        if raw is None:
            continue
        count = fill(raw, context.combination).removeprefix("-n").strip() or "0"
        where = Where(_site(path, place), f"{path} ({place.label}, step {number})")
        found.extend(
            uses_in(
                [["pytest", "-n", count]],
                where,
                Config(pytest_parallel=False, pylint_jobs=False),
            )
        )
    return found


def _place_uses(
    workflow: WorkflowFile, place: Place, config: _Settings, problems: list[str]
) -> list[Use]:
    """Return the uses in one job or action, once per matrix combination."""
    found: list[Use] = []
    combinations = [{}] if place.combinations is None else place.combinations
    for combination in combinations:
        context = _Context(workflow, place, combination, config, problems)
        found.extend(_coverage_uses(context))
        found.extend(
            use
            for run in step_runs(place, combination)
            for use in _step_uses(context, run)
        )
    return found


def workflow_uses(
    files: cabc.Iterable[WorkflowFile], root: pathlib.Path, problems: list[str]
) -> list[Use]:
    """Return the test and lint commands in every workflow and action given.

    Returns
    -------
    list[Use]
        One entry per recognised command, deduplicated.
    """
    found: list[Use] = []
    config = _Settings(root, {}, problems)
    for workflow in files:
        if workflow["error"] is not None:
            problems.append(f"{workflow['path']}: {workflow['error']}")
            continue
        for place in places(workflow["parsed"]):
            found.extend(_place_uses(workflow, place, config, problems))
    return distinct(found)
