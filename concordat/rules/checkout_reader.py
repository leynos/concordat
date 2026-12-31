"""Read checkout files and workflows consistently across rule envelopes."""

from __future__ import annotations

import pathlib
import typing as typ

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from concordat.errors import OperationalRuleError

from . import fs_probe
from .workflow_evidence import json_safe

WORKFLOWS_DIRECTORY: typ.Final = pathlib.PurePosixPath(".github/workflows")
WORKFLOW_SUFFIXES: typ.Final = frozenset({".yml", ".yaml"})
OPERATION_READ_WORKFLOW: typ.Final = "read-workflow"
OPERATION_SCAN_MARKDOWN: typ.Final = "scan-markdown-files"
OPERATION_RESOLVE_CHECKOUT: typ.Final = "resolve-checkout"
OPERATION_LIST_WORKFLOWS: typ.Final = "list-workflows"


# Directories that never hold governed prose: version-control internals,
# virtual environments, dependency and build trees, and tool caches.
PRUNED_DIRECTORIES: typ.Final = frozenset({
    ".git",
    ".venv",
    "node_modules",
    "target",
    ".uv-cache",
    ".uv-tools",
    ".terraform",
    ".vtcode",
    "memories",
    "__pycache__",
    ".pytest_cache",
})


OPERATION_PROBE_PATH: typ.Final = "probe-path"
OPERATION_READ_MAKEFILE: typ.Final = "read-makefile"


class Repository(typ.TypedDict):
    """Repository identity carried by the envelope."""

    path: str
    name: str | None


class WorkflowFile(typ.TypedDict):
    """One GitHub Actions workflow file, decoded or carrying its error."""

    path: str
    parsed: object | None
    error: str | None


def resolved_root(checkout: pathlib.Path) -> pathlib.Path:
    """Return the checkout's fully resolved path.

    Returns
    -------
    pathlib.Path
        The checkout with every symbolic link in its own path resolved.

    Raises
    ------
    OperationalRuleError
        If the checkout path itself cannot be resolved.
    """
    try:
        return checkout.resolve(strict=True)
    except OSError as error:
        message = f"cannot resolve checkout {checkout}: {error}"
        raise OperationalRuleError(
            message, operation=OPERATION_RESOLVE_CHECKOUT, resource=checkout
        ) from error


def within_checkout(root: pathlib.Path, path: pathlib.Path, operation: str) -> bool:
    """Return whether *path* resolves to a location inside *root*.

    Every policy input is read through this guard. The readers follow
    symbolic links, so without it a checkout could aim its `Makefile`,
    markdownlint configuration, or a workflow file at a readable file
    elsewhere on the machine and carry that file's contents into the
    envelope, which the audit then reports and may publish.

    Returns
    -------
    bool
        Whether the path exists and resolves inside the checkout. A path
        that does not exist at all returns ``False``.

    Raises
    ------
    OperationalRuleError
        If the path exists but resolves outside the checkout.
    """
    if not _exists(path, operation):
        return False
    try:
        resolved = path.resolve(strict=True)
    except OSError as error:
        message = f"cannot resolve {path}: {error}"
        raise OperationalRuleError(
            message, operation=operation, resource=path
        ) from error
    if resolved == root or resolved.is_relative_to(root):
        return True
    message = (
        f"{path} resolves to {resolved}, outside the checkout {root}; "
        "refusing to read a policy input from outside the audited tree"
    )
    raise OperationalRuleError(message, operation=operation, resource=path)


def _require(probe: fs_probe.FileProbe, path: pathlib.Path, operation: str) -> bool:
    """Return the probe's answer, raising when the filesystem refused to give one.

    `fs_probe` reports a refusal rather than raising, so each caller can decide
    what a refusal means. For this audit it always means the same thing: a
    policy input the audit could not examine is not a policy input that is
    absent, and reporting it as absent is the one answer a fail-closed audit
    must never give by accident.

    Returns
    -------
    bool
        Whether the path is present and of the kind probed.

    Raises
    ------
    OperationalRuleError
        If the filesystem refused to describe the path.
    """
    if probe.read_error is not None:
        message = f"cannot examine {path}: {probe.read_error}"
        raise OperationalRuleError(message, operation=operation, resource=path)
    return probe.present


def _exists(path: pathlib.Path, operation: str) -> bool:
    """Return whether anything exists at the path, raising on a refusal."""
    return _require(fs_probe.probe_any(path), path, operation)


def is_file(path: pathlib.Path, operation: str) -> bool:
    """Return whether the path is a regular file, raising on a refusal.

    Absence is an answer (``False``); anything that stops the probe from
    answering, such as a permission error, is a refusal and raises, because
    reading it as absence would report a broken checkout as compliant.

    Returns
    -------
    bool
        Whether *path* is a regular file. A refused probe raises an
        `OperationalRuleError` naming *operation*.
    """
    return _require(fs_probe.probe_file(path), path, operation)


def is_dir(path: pathlib.Path, operation: str) -> bool:
    """Return whether the path is a directory, raising on a refusal."""
    return _require(fs_probe.probe_dir(path), path, operation)


def is_symlink(path: pathlib.Path, operation: str) -> bool:
    """Return whether the path is itself a symbolic link, raising on a refusal.

    The probe reads the link rather than its target, so a dangling link is
    still a link.

    Parameters
    ----------
    path:
        The path to examine.
    operation:
        The operation name an `OperationalRuleError` reports if the filesystem
        refuses to answer.

    Returns
    -------
    bool
        Whether *path* is itself a symbolic link. Absence is ``False``; a
        refused probe raises an `OperationalRuleError` naming *operation*.
    """
    return _require(fs_probe.probe_symlink(path), path, operation)


def raise_walk_error(error: OSError) -> typ.NoReturn:
    """Re-raise a directory-scan failure as an operational audit failure.

    `os.walk` swallows every `OSError` by default. A directory the audit
    cannot list would then contribute no Markdown files, and an unreadable
    tree would read as a repository with no governed prose: the rule would
    report `not-applicable` rather than admitting it could not look.

    Raises
    ------
    OperationalRuleError
        Always; the scan cannot continue over a directory it cannot read.
    """
    resource = pathlib.Path(error.filename) if error.filename else pathlib.Path()
    message = f"cannot scan {resource} for Markdown files: {error}"
    raise OperationalRuleError(
        message, operation=OPERATION_SCAN_MARKDOWN, resource=resource
    ) from error


def read_text(path: pathlib.Path, operation: str) -> str:
    """Return the file's text, or raise an operational error if unreadable.

    A text-decoding failure (`UnicodeDecodeError`) is deliberately left to
    propagate untranslated: undecodable bytes are a property of the file's
    content, which the caller records as a fact, whereas a file that cannot
    be opened at all is an audit failure.

    Returns
    -------
    str
        The file's text.

    Raises
    ------
    OperationalRuleError
        If the file cannot be opened or read.
    """
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        message = f"cannot read {path}: {error}"
        raise OperationalRuleError(
            message, operation=operation, resource=path
        ) from error


def _load_workflow(
    checkout: pathlib.Path, root: pathlib.Path, relative: pathlib.PurePosixPath
) -> WorkflowFile:
    """Return one decoded workflow file, or the file with its decoding error.

    An `OperationalRuleError` propagates from the containment guard if the
    file resolves outside the checkout.

    Returns
    -------
    WorkflowFile
        The workflow fact, decoded or carrying its decoding error.
    """
    fact: WorkflowFile = {"path": str(relative), "parsed": None, "error": None}
    path = checkout / relative
    within_checkout(root, path, OPERATION_READ_WORKFLOW)
    try:
        text = read_text(path, OPERATION_READ_WORKFLOW)
    except UnicodeDecodeError as error:
        fact["error"] = f"not UTF-8 text: {error}"
        return fact
    try:
        # ruamel does not guarantee that a loader which raised can handle
        # further input, so each document gets its own rather than sharing
        # module state across an audit.
        parsed: object = YAML(typ="safe").load(text)
    except (YAMLError, ValueError, TypeError) as error:
        # An out-of-range timestamp scalar, such as `2026-02-30`, raises
        # `ValueError` from the safe loader's constructor rather than a
        # `YAMLError`. An `!!omap` whose key is a sequence raises `TypeError`,
        # because the loader tries to build a Python mapping keyed by a list.
        # Both are still defects in this file's content, so they are reported
        # for this workflow instead of aborting the whole audit.
        fact["error"] = f"invalid YAML: {error}"
        return fact
    if not isinstance(parsed, dict):
        fact["error"] = "workflow document is not a mapping"
        return fact
    try:
        fact["parsed"] = json_safe(parsed)
    except (TypeError, ValueError) as error:
        # A key JSON cannot represent, such as a YAML date, raises `TypeError`.
        # It is a defect in this file's content, so it stays this file's
        # evidence instead of aborting the envelope.
        fact["error"] = f"workflow document is not JSON-safe: {error}"
    return fact


def load_workflows(checkout: pathlib.Path, root: pathlib.Path) -> list[WorkflowFile]:
    """Return every workflow file under `.github/workflows`, sorted by name.

    An `OperationalRuleError` propagates from the containment guard if the
    directory or any workflow file resolves outside the checkout.

    Returns
    -------
    list[WorkflowFile]
        One fact per workflow file, ordered by file name.

    Raises
    ------
    OperationalRuleError
        If the workflows directory exists but cannot be listed.
    """
    directory = checkout / WORKFLOWS_DIRECTORY
    if not within_checkout(root, directory, OPERATION_READ_WORKFLOW):
        return []
    if not is_dir(directory, OPERATION_LIST_WORKFLOWS):
        return []
    try:
        entries = sorted(directory.iterdir(), key=lambda entry: entry.name)
    except OSError as error:
        message = f"cannot list {directory}: {error}"
        raise OperationalRuleError(
            message, operation=OPERATION_LIST_WORKFLOWS, resource=directory
        ) from error
    return [
        _load_workflow(checkout, root, WORKFLOWS_DIRECTORY / entry.name)
        for entry in entries
        if is_file(entry, OPERATION_LIST_WORKFLOWS)
        and entry.suffix in WORKFLOW_SUFFIXES
    ]
