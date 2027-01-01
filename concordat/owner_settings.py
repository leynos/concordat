"""Shared GitHub owner grammar and optional setting normalization."""

import re
import typing as typ

from .errors import ConcordatError

# GitHub owner names: alphanumerics and internal hyphens only.
_OWNER_PATTERN: typ.Final = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?$")

ERROR_INVALID_OWNER = (
    "invalid GitHub owner name {owner!r}: expected alphanumerics and "
    "internal hyphens only"
)


def validate_owner(owner: str) -> str:
    """Return *owner* unchanged, raising when it is not a valid owner name."""
    if not _OWNER_PATTERN.match(owner or ""):
        message = ERROR_INVALID_OWNER.format(owner=owner)
        raise ConcordatError(message)
    return owner


def normalise_owner(owner: str | None) -> str | None:
    """Strip surrounding whitespace from ``owner``, or return None if none remains."""
    if owner is None:
        return None
    trimmed = owner.strip()
    return trimmed or None
