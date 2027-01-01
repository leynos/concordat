"""Build the facts the CI gate integrity policy evaluates.

Four ways a gate reads green without checking anything: a gate step that cannot
fail the run, a `uses:` that is not a full commit, doctests that nothing runs,
and a gate recipe that discards an exit status.
"""

from __future__ import annotations

import typing as typ

from .ci_gate_integrity_crates import Doctests, library_doctests
from .ci_gate_integrity_doctests import (
    any_script_runs_doctests,
    makefile_runs_doctests,
)
from .ci_gate_integrity_make import Masked, masked_recipes
from .ci_gate_integrity_workflows import (
    SoftStep,
    Unpinned,
    soft_steps,
    steps_of,
    unpinned_references,
)
from .makefile_facts import MakefileInspector, inspect_makefile
from .markdown_envelope import load_workflows, resolved_root
from .nested_cargo import origin_slug
from .uv_gate_envelope import load_actions

if typ.TYPE_CHECKING:
    import pathlib

    from .workflow_evidence import WorkflowFile

ENVELOPE_SCHEMA_VERSION: typ.Final = 1
ENVELOPE_KIND: typ.Final = "policy-input/ci-gate-integrity"


class Repository(typ.TypedDict):
    """The checkout's identity."""

    name: str | None


class CiGateIntegrityEnvelope(typ.TypedDict):
    """The facts the CI gate integrity rule evaluates."""

    schema_version: int
    kind: str
    repository: Repository
    soft_steps: list[SoftStep]
    unpinned: list[Unpinned]
    unrun_doctests: list[Doctests]
    masked: list[Masked]
    problems: list[str]


def _asks(step: dict[str, object]) -> bool:
    """Return whether a step passes an action a true `doctests` input.

    The shared `generate-coverage` action takes one. An expression is unknown,
    so it counts.

    Returns
    -------
    bool
        Whether the step passes one.
    """
    inputs = step.get("with")
    value = inputs.get("doctests") if isinstance(inputs, dict) else None
    return value is not None and str(value).strip().lower() != "false"


def _workflows_run_doctests(files: list[WorkflowFile]) -> bool:
    """Return whether a workflow or composite action can run doctests."""
    steps = [step for workflow in files for step in steps_of(workflow)]
    scripts = (run for step in steps if isinstance(run := step.get("run"), str))
    return any(map(_asks, steps)) or any_script_runs_doctests(scripts)


def _owned_file(checkout: pathlib.Path, root: pathlib.Path, name: str) -> bool:
    """Return whether the checkout itself holds a root file of this name."""
    path = checkout / name
    return path.is_file() and path.resolve().is_relative_to(root)


class _Gate(typ.TypedDict):
    """What the root Makefile and Netsukefile show."""

    readable: bool
    runs_doctests: bool
    masked: list[Masked]
    problems: list[str]


def _read_gate(
    checkout: pathlib.Path, root: pathlib.Path, inspect: MakefileInspector
) -> _Gate:
    """Read the root Makefile and Netsukefile, whichever the checkout has."""
    gate = _Gate(readable=False, runs_doctests=False, masked=[], problems=[])
    if _owned_file(checkout, root, "Netsukefile"):
        text = (checkout / "Netsukefile").read_text("utf-8", errors="replace")
        gate["readable"] = True
        gate["runs_doctests"] = any_script_runs_doctests([text])
    if _owned_file(checkout, root, "Makefile"):
        makefile = checkout / "Makefile"
        found = masked_recipes(makefile, inspect=inspect)
        gate["readable"] = True
        gate["masked"], gate["problems"] = found["masked"], found["problems"]
        gate["runs_doctests"] = gate["runs_doctests"] or makefile_runs_doctests(
            makefile, inspect(makefile)
        )
    return gate


def _unrun_doctests(
    checkout: pathlib.Path, files: list[WorkflowFile], gate: _Gate
) -> tuple[list[Doctests], list[str]]:
    """Return the doctests nothing runs, or why that cannot be said.

    Returns
    -------
    tuple[list[Doctests], list[str]]
        The unrun doctests, and a sentence for each crate left unchecked.
    """
    if gate["runs_doctests"] or _workflows_run_doctests(files):
        return [], []
    unrun = library_doctests(checkout)
    if gate["readable"]:
        return unrun, []
    return [], [
        f"no Makefile or Netsukefile, so whether the doctests of "
        f"{entry['manifest']} run is not known"
        for entry in unrun
    ]


def build_ci_gate_integrity_envelope(
    checkout: pathlib.Path, *, inspect: MakefileInspector = inspect_makefile
) -> CiGateIntegrityEnvelope:
    """Assemble one checkout's gate facts.

    Parameters
    ----------
    checkout:
        The repository checkout to read.
    inspect:
        Reads the root Makefile's facts.

    Returns
    -------
    CiGateIntegrityEnvelope
        The `policy-input/ci-gate-integrity` document.
    """
    root = resolved_root(checkout)
    workflows = load_workflows(checkout, root)
    files = workflows + load_actions(checkout, root)
    gate = _read_gate(checkout, root, inspect)
    unrun, unchecked = _unrun_doctests(checkout, files, gate)
    unread = [f"{f['path']}: {f['error']}" for f in files if f["error"]]
    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "kind": ENVELOPE_KIND,
        "repository": {"name": origin_slug(checkout)},
        "soft_steps": soft_steps(workflows),
        "unpinned": unpinned_references(files),
        "unrun_doctests": unrun,
        "masked": gate["masked"],
        "problems": unread + gate["problems"] + unchecked,
    }
