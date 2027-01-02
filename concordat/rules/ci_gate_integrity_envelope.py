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
    calls_a_cargo_script,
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


def _run_scripts(steps: list[dict[str, object]]) -> list[str]:
    """Return the `run` script of each step that has one."""
    return [run for step in steps if isinstance(run := step.get("run"), str)]


def _owned_file(checkout: pathlib.Path, root: pathlib.Path, name: str) -> bool:
    """Return whether the checkout itself holds a root file of this name."""
    path = checkout / name
    return path.is_file() and path.resolve().is_relative_to(root)


class _Gate(typ.TypedDict):
    """What the root Makefile and Netsukefile show."""

    texts: list[str]
    runs_doctests: bool
    masked: list[Masked]
    problems: list[str]


def _read_netsukefile(path: pathlib.Path, gate: _Gate) -> None:
    """Add what a Netsukefile shows; one that cannot be read settles nothing."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        gate["problems"].append("Netsukefile: not read")
        gate["runs_doctests"] = True
        text = ""
    gate["texts"].append(text)
    gate["runs_doctests"] |= any_script_runs_doctests([text])


def _read_gate(
    checkout: pathlib.Path, root: pathlib.Path, inspect: MakefileInspector
) -> _Gate:
    """Read the root Makefile and Netsukefile, whichever the checkout has."""
    gate = _Gate(texts=[], runs_doctests=False, masked=[], problems=[])
    if _owned_file(checkout, root, "Netsukefile"):
        _read_netsukefile(checkout / "Netsukefile", gate)
    if _owned_file(checkout, root, "Makefile"):
        makefile = checkout / "Makefile"
        found = masked_recipes(makefile, inspect=inspect)
        gate["texts"].append(makefile.read_text(encoding="utf-8", errors="replace"))
        gate["masked"] = found["masked"]
        gate["problems"] += found["problems"]
        gate["runs_doctests"] |= makefile_runs_doctests(makefile, inspect(makefile))
    return gate


def _something_runs_doctests(
    checkout: pathlib.Path, files: list[WorkflowFile], gate: _Gate
) -> bool:
    """Return whether anything read may run doctests.

    Returns
    -------
    bool
        Whether anything may.
    """
    steps = [step for workflow in files for step in steps_of(workflow)]
    runs = _run_scripts(steps)
    evidence = (
        gate["runs_doctests"],
        any(map(_asks, steps)),
        any_script_runs_doctests(runs),
        calls_a_cargo_script(checkout, [*gate["texts"], *runs]),
    )
    return any(evidence)


def _why_unknown(files: list[WorkflowFile], gate: _Gate) -> str:
    """Return why what runs the doctests cannot be known, or nothing."""
    if any(workflow["error"] for workflow in files):
        return "a workflow or action was not read"
    return "" if gate["texts"] else "no Makefile or Netsukefile"


def _unrun_doctests(
    checkout: pathlib.Path, files: list[WorkflowFile], gate: _Gate
) -> tuple[list[Doctests], list[str]]:
    """Return the doctests nothing runs, and what could not be settled.

    Returns
    -------
    tuple[list[Doctests], list[str]]
        The unrun doctests, and a sentence for each crate left unchecked.
    """
    if _something_runs_doctests(checkout, files, gate):
        return [], []
    unrun, unread = library_doctests(checkout)
    why = _why_unknown(files, gate)
    if not why:
        return unrun, unread
    return [], unread + [
        f"{why}, so whether the doctests of {entry['manifest']} run is not known"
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
