"""Build the facts the CI gate integrity policy evaluates.

Four ways a gate reads green without checking anything: a gate step that cannot
fail the run, a `uses:` that is not a full commit, doctests that nothing runs,
and a gate recipe that discards an exit status.
"""

from __future__ import annotations

import typing as typ

from .ci_gate_integrity_doctests import (
    Doctests,
    any_script_runs_doctests,
    library_doctests,
    makefile_runs_doctests,
)
from .ci_gate_integrity_make import Masked, masked_recipes
from .ci_gate_integrity_workflows import (
    SoftStep,
    Unpinned,
    soft_steps,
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


def _run_scripts(files: list[WorkflowFile]) -> list[str]:
    """Return every `run` script of the workflows and composite actions."""
    scripts: list[str] = []
    for workflow in files:
        parsed = workflow["parsed"]
        if not isinstance(parsed, dict):
            continue
        holders = [parsed.get("runs")]
        jobs = parsed.get("jobs")
        if isinstance(jobs, dict):
            holders.extend(jobs.values())
        for holder in holders:
            steps = holder.get("steps") if isinstance(holder, dict) else None
            scripts.extend(
                step["run"]
                for step in steps or []
                if isinstance(step, dict) and isinstance(step.get("run"), str)
            )
    return scripts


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
    problems = [
        f"{entry['path']}: {entry['error']}" for entry in files if entry["error"]
    ]
    makefile = checkout / "Makefile"
    masked: list[Masked] = []
    # Without a root Makefile the gate is something the rule cannot read, so
    # it does not claim that doctests go unrun.
    runs_doctests = True
    if makefile.is_file() and makefile.resolve().is_relative_to(root):
        found = masked_recipes(makefile, inspect=inspect)
        masked, problems = found["masked"], problems + found["problems"]
        runs_doctests = any_script_runs_doctests(
            _run_scripts(files)
        ) or makefile_runs_doctests(makefile, inspect(makefile))
    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "kind": ENVELOPE_KIND,
        "repository": {"name": origin_slug(checkout)},
        "soft_steps": soft_steps(workflows),
        "unpinned": unpinned_references(files),
        "unrun_doctests": []
        if runs_doctests
        else library_doctests(checkout),
        "masked": masked,
        "problems": problems,
    }


def build_rule_envelope(
    checkout: pathlib.Path, _parameters: object = None
) -> CiGateIntegrityEnvelope:
    """Build the envelope with the registry's builder signature.

    Returns
    -------
    CiGateIntegrityEnvelope
        The `policy-input/ci-gate-integrity` document for *checkout*.
    """
    return build_ci_gate_integrity_envelope(checkout)
