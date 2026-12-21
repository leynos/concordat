"""Bounded debug events for estate operations, with no payload or error text."""

from __future__ import annotations

import contextlib
import dataclasses
import enum
import hashlib
import logging
import time
import typing as typ

from concordat.errors import OperationalRuleError

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_LOG = logging.getLogger(__name__)
_VERDICTS = frozenset({
    "success",
    "error",
    "excluded",
    "compliant",
    "noncompliant",
    "indeterminate",
})


class Operation(enum.Enum):
    """Closed labels keep command arguments outside event data."""

    RULE = ("rule", "run-rule", "conftest")
    HEAD = ("git", "resolve-git-head", "git")
    CLONE = ("git", "clone-repository", "git")
    GIT = ("git", "git-command", "git")
    SWEEP = ("sweep", "append-record", "ledger")
    CACHE = ("cache", "prepare-cache", "pygit2")
    ENVIRONMENT = ("cache", "prepare-environment", "tofu")


@dataclasses.dataclass(slots=True)
class Outcome:
    """The only result information an operation may publish."""

    verdict: str = "success"


def _error_class(error: Exception) -> str:
    """Limit failure labels even for dynamically named exceptions."""
    for kind in (OperationalRuleError, OSError, ValueError, RuntimeError):
        if isinstance(error, kind):
            return kind.__name__
    return "Exception"


@contextlib.contextmanager
def observe(
    operation: Operation, repository: str | None = None
) -> cabc.Iterator[Outcome]:
    """Time one operation without capturing arguments, return data or tracebacks."""
    outcome = Outcome()
    if not _LOG.isEnabledFor(logging.DEBUG):
        yield outcome
        return
    category, name, tool = operation.value
    started = time.monotonic()
    error_class = None
    try:
        yield outcome
    except Exception as error:
        category = "error"
        outcome.verdict = "error"
        error_class = _error_class(error)
        raise
    finally:
        # A repository may be a credential-bearing URL or an untrusted path.
        identifier = (
            hashlib.sha256(repository.encode(errors="replace")).hexdigest()[:16]
            if repository
            else None
        )
        event = {
            "category": category,
            "operation": name,
            "tool": tool,
            "repository": identifier,
            "elapsed_seconds": time.monotonic() - started,
            "verdict": outcome.verdict if outcome.verdict in _VERDICTS else "unknown",
            "error_class": error_class,
        }
        _LOG.debug("estate operation", extra={"event": event})
