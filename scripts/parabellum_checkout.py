"""Git and temporary checkout adapters for the Parabellum sweep."""

from __future__ import annotations

import dataclasses
import pathlib
import subprocess
import tempfile
import typing as typ

from concordat.errors import OperationalRuleError
from concordat.operations import Operation, observe
from concordat.rules import RuleRunResult, run_rule
from scripts.parabellum_ledger import RULE_PACKAGE
from scripts.parabellum_manifest import (
    _OWNER_PATTERN,
    _REPO_NAME_PATTERN,
    _validated_identifier,
)

GIT_TIMEOUT: typ.Final = 300.0


def _git(
    args: list[str],
    *,
    cwd: pathlib.Path | None = None,
    operation: str,
    resource: str,
) -> str:
    """Run git with fixed arguments and return its standard output.

    Returns
    -------
    str
        The standard output of the git command.

    Raises
    ------
    OperationalRuleError
        If git is not found on PATH, times out, or exits non-zero. The error is
        tagged with the operation and resource.
    """
    event = {
        "resolve-git-head": Operation.HEAD,
        "clone-repository": Operation.CLONE,
    }.get(operation, Operation.GIT)
    with observe(event, resource):
        try:
            completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, no shell
                ["git", *args],  # ruff: ignore[start-process-with-partial-path] - resolved from PATH
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=GIT_TIMEOUT,
                check=False,
            )
        except FileNotFoundError as error:
            message = "git is required but was not found on PATH"
            raise OperationalRuleError(
                message,
                operation=operation,
                tool="git",
                resource=resource,
            ) from error
        except subprocess.TimeoutExpired as error:
            message = f"git {args[0]} timed out after {GIT_TIMEOUT}s"
            raise OperationalRuleError(
                message,
                operation=operation,
                tool="git",
                resource=resource,
            ) from error
        if completed.returncode != 0:
            detail = (completed.stderr or "").strip()
            message = f"git {args[0]} failed: {detail}"
            raise OperationalRuleError(
                message,
                operation=operation,
                tool="git",
                resource=resource,
            )
        return completed.stdout


def resolve_head(owner: str, name: str) -> str:
    """Return the default-branch head SHA without cloning."""
    repository = f"{owner}/{name}"
    output = _git(
        ["ls-remote", f"https://github.com/{owner}/{name}", "HEAD"],
        operation="resolve-git-head",
        resource=repository,
    )
    try:
        return output.split()[0]
    except IndexError as error:
        message = f"could not resolve HEAD for {repository}"
        raise OperationalRuleError(
            message,
            operation="resolve-git-head",
            tool="git",
            resource=repository,
        ) from error


def _checkout(repository: str, checkout: pathlib.Path) -> str:
    """Shallow-clone into a validated path and read the resulting commit."""
    _git(
        [
            "clone",
            "--depth",
            "1",
            "--quiet",
            f"https://github.com/{repository}",
            str(checkout),
        ],
        operation="clone-repository",
        resource=repository,
    )
    return _git(
        ["rev-parse", "HEAD"],
        cwd=checkout,
        operation="clone-repository",
        resource=repository,
    ).strip()


@dataclasses.dataclass(frozen=True, slots=True)
class GitTransport:
    """Resolve remote heads and create shallow checkouts."""

    head: typ.Callable[[str, str], str]
    checkout: typ.Callable[[str, pathlib.Path], str]


DEFAULT_GIT: typ.Final = GitTransport(resolve_head, _checkout)


def clone_and_audit(
    owner: str,
    name: str,
    package: str = RULE_PACKAGE,
    *,
    transport: GitTransport = DEFAULT_GIT,
) -> tuple[str, RuleRunResult]:
    """Shallow-clone the repository, audit it, and return (sha, result).

    Parameters
    ----------
    owner, name:
        The repository to audit.
    package:
        Rule package to evaluate, defaulting to the campaign package.
    transport:
        Git operations for the temporary checkout.

    Returns
    -------
    tuple[str, RuleRunResult]
        The checked-out commit and the package's result for it.

    Raises
    ------
    OperationalRuleError
        If an identifier is invalid, the clone destination escapes the scratch
        root, or a git invocation fails.
    """
    repository = f"{owner}/{name}"
    _validated_identifier(owner, _OWNER_PATTERN, "owner", repository)
    _validated_identifier(name, _REPO_NAME_PATTERN, "repository name", repository)
    with tempfile.TemporaryDirectory(prefix="parabellum-") as scratch:
        root = pathlib.Path(scratch).resolve()
        checkout = (root / name).resolve()
        # `load_estate` already rejects separators and dot segments, so this
        # cannot trigger today; it is here so a caller reaching
        # `clone_and_audit` directly cannot write outside the scratch root.
        if not checkout.is_relative_to(root):
            message = f"clone destination for {repository} escapes {root}"
            raise OperationalRuleError(
                message,
                operation="clone-repository",
                resource=repository,
            )
        sha = transport.checkout(repository, checkout)
        result = run_rule(package, checkout)
        return sha, result
