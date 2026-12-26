"""Resolve workflow selectors: environment values, action inputs and action pins.

A canonical value also reaches CI: a workflow environment entry, a `with:`
input to a reused action, or the SHA an action is pinned to. The reader walks
steps in document order, resolves the value that actually reaches each step and
records the job and step it came from, or why nothing could be established.
"""

from __future__ import annotations

import typing as typ

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .dependency_family_contract import text
from .dependency_family_coverage import mapping, sequence
from .dependency_family_selector_facts import (
    UNRESOLVED,
    canonical_from_selector,
    missing_canonical,
    selector_base,
    single_value,
)

if typ.TYPE_CHECKING:
    import pathlib

    from .dependency_family_selector_facts import Canonical, Selector

_yaml = YAML(typ="safe")


def _job_steps(
    job_name: str, job: object
) -> typ.Iterator[tuple[str, str, dict[str, object]]]:
    """Yield one job's steps with the job name and index."""
    steps = sequence((mapping(job) or {}).get("steps")) or []
    for index, step in enumerate(steps):
        table = mapping(step)
        if table is not None:
            yield job_name, str(index), table


def workflow_steps(
    document: object,
) -> typ.Iterator[tuple[str, str, dict[str, object]]]:
    """Yield each workflow step with its job name and index."""
    jobs = mapping((mapping(document) or {}).get("jobs")) or {}
    for job_name, job in jobs.items():
        yield from _job_steps(str(job_name), job)


def load_workflow(path: pathlib.Path) -> tuple[object | None, str | None]:
    """Return one workflow document, or why it could not be decoded."""
    try:
        return _yaml.load(path.read_text(encoding="utf-8")), None
    except (OSError, UnicodeDecodeError, YAMLError) as error:
        return None, str(error)


def _is_workflow(entry: pathlib.Path) -> bool:
    """Return whether *entry* is a workflow document."""
    return entry.suffix in {".yml", ".yaml"} and entry.is_file()


def workflow_paths(checkout: pathlib.Path, path: str | None) -> list[pathlib.Path]:
    """Return the named workflow, or every workflow when no path is named."""
    if path is not None:
        return [checkout / path]
    directory = checkout / ".github" / "workflows"
    try:
        return sorted(entry for entry in directory.iterdir() if _is_workflow(entry))
    except OSError:
        return []


def _workflow_documents(
    checkout: pathlib.Path, path: str | None
) -> typ.Iterator[tuple[pathlib.Path, dict[str, object]]]:
    """Yield each readable workflow with its decoded document."""
    for workflow in workflow_paths(checkout, path):
        document, error = load_workflow(workflow)
        if error is None:
            yield workflow, mapping(document) or {}


def _step_location(
    checkout: pathlib.Path, workflow: pathlib.Path, job: str, index: object
) -> str:
    """Return the location text for one step."""
    relative = workflow.relative_to(checkout).as_posix()
    return f"{relative} job {job} step {index}"


def _action_refs(
    checkout: pathlib.Path, workflow: pathlib.Path, document: object, prefix: str
) -> typ.Iterator[tuple[str, str]]:
    """Yield each reference to *prefix* and where it was read.

    A floating reference is yielded too: a workflow that pins one occurrence
    to a SHA and leaves another on `v4` has not copied one identity, and
    dropping the floating one would let the derived input read as settled.

    Yields
    ------
    tuple[str, str]
        Each reference's text and the location it was read from.
    """
    for job, index, step in workflow_steps(document):
        uses = text(step.get("uses"))
        if uses is None or not uses.startswith(f"{prefix}@"):
            continue
        yield (
            uses.removeprefix(f"{prefix}@"),
            _step_location(checkout, workflow, job, index),
        )


def action_canonical(checkout: pathlib.Path, entry: dict[str, object]) -> Canonical:
    """Return the canonical action SHA one workflow's step pins."""
    path = text(entry.get("path"))
    prefix = text(entry.get("uses")) or text(entry.get("uses_prefix"))
    if prefix is None:
        return missing_canonical(
            "action",
            "the canonical action names no uses prefix",
            location=path,
        )
    refs = [
        occurrence
        for workflow, document in _workflow_documents(checkout, path)
        for occurrence in _action_refs(checkout, workflow, document, prefix)
    ]
    selector = single_value(selector_base("action-ref", path or ""), refs)
    return canonical_from_selector("action", selector)


def _step_env(
    workflow_env: dict[str, object],
    job_env: dict[str, object],
    step_table: dict[str, object],
) -> dict[str, object]:
    """Return the environment that reaches one step."""
    return {
        **workflow_env,
        **job_env,
        **(mapping(step_table.get("env")) or {}),
    }


def _step_runs_tool(step_table: dict[str, object], tool: str | None) -> bool:
    """Return whether a step runs the named tool, or whether no tool is named."""
    return tool is None or tool in str(step_table.get("run", ""))


class _EnvQuery(typ.NamedTuple):
    """The variable and optional tool one workflow-environment selector names."""

    variable: str
    tool: str | None


class _JobContext(typ.NamedTuple):
    """One workflow job's document facts and where it was read."""

    checkout: pathlib.Path
    workflow: pathlib.Path
    job_name: str
    job_table: dict[str, object]
    workflow_env: dict[str, object]


def _step_env_value(
    context: _JobContext,
    job_env: dict[str, object],
    step_table: dict[str, object],
    query: _EnvQuery,
) -> object | None:
    """Return the variable's value for one step, when it sets one."""
    if not _step_runs_tool(step_table, query.tool):
        return None
    return _step_env(context.workflow_env, job_env, step_table).get(query.variable)


def _job_env_occurrences(
    context: _JobContext, query: _EnvQuery
) -> list[tuple[str, str]]:
    """Return one job's effective values of the query's variable."""
    job_env = {
        **context.workflow_env,
        **(mapping(context.job_table.get("env")) or {}),
    }
    found: list[tuple[str, str]] = []
    for index, step in enumerate(sequence(context.job_table.get("steps")) or []):
        value = _step_env_value(context, job_env, mapping(step) or {}, query)
        if value is not None:
            found.append((
                str(value),
                _step_location(
                    context.checkout, context.workflow, context.job_name, index
                ),
            ))
    return found


def _document_env_occurrences(
    checkout: pathlib.Path,
    workflow: pathlib.Path,
    root: dict[str, object],
    query: _EnvQuery,
) -> list[tuple[str, str]]:
    """Return one workflow document's effective values of the query."""
    workflow_env = mapping(root.get("env")) or {}
    found: list[tuple[str, str]] = []
    for job_name, job in (mapping(root.get("jobs")) or {}).items():
        context = _JobContext(
            checkout,
            workflow,
            str(job_name),
            mapping(job) or {},
            workflow_env,
        )
        found.extend(_job_env_occurrences(context, query))
    return found


def workflow_env_occurrences(
    checkout: pathlib.Path, path: str, variable: str, tool: str | None
) -> list[tuple[str, str]]:
    """Return each effective step value of *variable* and where it was read."""
    query = _EnvQuery(variable, tool)
    return [
        occurrence
        for workflow, root in _workflow_documents(checkout, path or None)
        for occurrence in _document_env_occurrences(checkout, workflow, root, query)
    ]


def workflow_env(checkout: pathlib.Path, table: dict[str, object]) -> Selector:
    """Resolve an environment variable's effective value for a step."""
    path = text(table.get("path")) or ""
    variable = text(table.get("variable"))
    tool = text(table.get("tool"))
    selector = selector_base("workflow-env", path, location=path or None)
    if variable is None:
        return {**selector, "reason": "the selector names no variable"}
    occurrences = workflow_env_occurrences(checkout, path, variable, tool)
    resolved = single_value(selector, occurrences)
    if resolved["value"] is not None and "${{" in resolved["value"]:
        return {
            **resolved,
            "status": UNRESOLVED,
            "reason": "the value is an expression the audit does not evaluate",
        }
    return resolved


def action_steps(
    checkout: pathlib.Path, path: str, prefix: str
) -> typ.Iterator[tuple[dict[str, object], str]]:
    """Yield each step using *prefix* and the location that names it."""
    for workflow, document in _workflow_documents(checkout, path or None):
        for job, index, step in workflow_steps(document):
            uses = text(step.get("uses"))
            if uses is None or not uses.startswith(f"{prefix}@"):
                continue
            yield step, _step_location(checkout, workflow, job, index)


def _action_base(
    kind: str, table: dict[str, object]
) -> tuple[Selector, str, str | None]:
    """Return a selector, its path and the action prefix it names."""
    path = text(table.get("path")) or ""
    prefix = text(table.get("uses")) or text(table.get("uses_prefix"))
    return selector_base(kind, path, location=path or None), path, prefix


def action_input(checkout: pathlib.Path, table: dict[str, object]) -> Selector:
    """Resolve one `with:` input of the steps that use an action."""
    selector, path, prefix = _action_base("action-input", table)
    input_name = text(table.get("input"))
    if prefix is None or input_name is None:
        return {**selector, "reason": "the selector names no action or input"}
    return single_value(
        selector, _input_occurrences(checkout, path, prefix, input_name)
    )


def _input_occurrences(
    checkout: pathlib.Path, path: str, prefix: str, input_name: str
) -> list[tuple[str, str]]:
    """Return each value the named action input is given and its location."""
    return [
        (str(value), where)
        for step, where in action_steps(checkout, path, prefix)
        if (value := (mapping(step.get("with")) or {}).get(input_name)) is not None
    ]


def action_ref(checkout: pathlib.Path, table: dict[str, object]) -> Selector:
    """Resolve the SHA an action reference is pinned to."""
    selector, path, prefix = _action_base("action-ref", table)
    if prefix is None:
        return {**selector, "reason": "the selector names no action"}
    return single_value(selector, _ref_occurrences(checkout, path, prefix))


def _ref_occurrences(
    checkout: pathlib.Path, path: str, prefix: str
) -> list[tuple[str, str]]:
    """Return each reference to the action and its location, floating or not."""
    return [
        (ref, where)
        for step, where in action_steps(checkout, path, prefix)
        if (ref := (text(step.get("uses")) or "").removeprefix(f"{prefix}@"))
    ]
