"""Gather transient scope launches from a checkout without executing its commands."""

from __future__ import annotations

import typing as typ

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from .makefile_expansion import expand, shown, single_assignments
from .makefile_facts import MakefileInspector, inspect_makefile
from .markdown_envelope import (
    OPERATION_READ_MAKEFILE,
    OPERATION_READ_WORKFLOW,
    Repository,
    load_workflows,
    read_text,
    resolved_root,
    within_checkout,
)
from .nested_cargo import origin_slug
from .nested_cargo_spawn import MAX_BYTES, SKIPPED_DIRECTORIES
from .scope_commands import Scope, shell_scopes
from .uv_gate_envelope import load_actions

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path

    from .markdown_envelope import WorkflowFile

ENVELOPE_KIND: typ.Final = "policy-input/transient-scope-lifecycle"


class ScopeEnvelope(typ.TypedDict):
    """Versioned shell command facts and paths the sensor could not read."""

    kind: str
    schema_version: int
    repository: Repository
    scopes: list[Scope]
    unreadable: list[str]


def _make_scopes(path: Path, inspect: MakefileInspector) -> cabc.Iterator[Scope]:
    """Expand only static assignments using the common Make reader."""
    report = inspect(path).report
    values = single_assignments(report["variables"])
    for rule in report["rules"]:
        for recipe in rule["recipes"]:
            text = shown(expand(recipe["text"], values).text)
            line = recipe["location"]["start_line"]
            for fact in shell_scopes(text, path.name, line):
                fact["masked"] |= recipe["ignore_errors"]
                yield fact


def _run_steps(document: CommentedMap) -> cabc.Iterator[CommentedMap]:
    """Read only job and composite steps, never descriptions or env strings."""
    jobs = document.get("jobs", {})
    blocks = list(jobs.values()) if isinstance(jobs, dict) else []
    blocks.append(document.get("runs"))
    for block in blocks:
        steps = block.get("steps") if isinstance(block, dict) else None
        if not isinstance(steps, list):
            continue
        for step in steps:
            if isinstance(step, CommentedMap) and isinstance(step.get("run"), str):
                yield step


def _workflow_scopes(checkout: Path, file: WorkflowFile) -> cabc.Iterator[Scope]:
    """Recover the source line from YAML nodes after guarded workflow loading."""
    text = read_text(checkout / file["path"], OPERATION_READ_WORKFLOW)
    if "systemd-run" not in text:
        return
    document = YAML(typ="rt").load(text)
    for step in _run_steps(document):
        line = step.lc.value("run")[0] + 1
        if getattr(step["run"], "style", None) in {"|", ">"}:
            line += 1
        for fact in shell_scopes(step["run"], file["path"], line):
            fact["masked"] |= step.get("continue-on-error") is True
            yield fact


def _scripts(checkout: Path) -> cabc.Iterator[Path]:
    """Skip build outputs, hidden caches and symlinks during script discovery."""
    for directory, children, files in checkout.walk():
        children[:] = [
            name
            for name in children
            if name not in SKIPPED_DIRECTORIES
            and (name == ".github" or not name.startswith("."))
        ]
        for name in files:
            path = directory / name
            if (
                path.suffix in {".bash", ".sh"}
                and not path.is_symlink()
                and path.is_file()
            ):
                yield path


def _script_scopes(checkout: Path, unreadable: list[str]) -> cabc.Iterator[Scope]:
    """Keep unreadable and oversized shell files visible to policy."""
    for path in _scripts(checkout):
        relative = path.relative_to(checkout).as_posix()
        try:
            if path.stat().st_size > MAX_BYTES:
                unreadable.append(relative)
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            unreadable.append(relative)
            continue
        if "systemd-run" in text:
            yield from shell_scopes(text, relative, 1, script=True)


def build_scope_envelope(
    checkout: Path, *, inspect: MakefileInspector = inspect_makefile
) -> ScopeEnvelope:
    """Build the read-only lifecycle survey for a repository."""
    root = resolved_root(checkout)
    unreadable: list[str] = []
    scopes = list(_script_scopes(checkout, unreadable))
    path = checkout / "Makefile"
    if within_checkout(root, path, OPERATION_READ_MAKEFILE) and path.is_file():
        scopes.extend(_make_scopes(path, inspect))
    for file in [*load_workflows(checkout, root), *load_actions(checkout, root)]:
        if file["error"]:
            unreadable.append(file["path"])
        else:
            scopes.extend(_workflow_scopes(checkout, file))
    return ScopeEnvelope(
        kind=ENVELOPE_KIND,
        schema_version=1,
        repository={"name": origin_slug(checkout), "path": str(checkout)},
        scopes=scopes,
        unreadable=sorted(unreadable),
    )
