"""The small value readers every dependency-family collector shares.

`mapping` and `sequence` turn a decoded document's untyped values into the two
shapes the collectors branch on, and `normalise` is PEP 503's comparison form
for a Python package name. They live here rather than beside the coverage fact
so the modules that read Dependabot configuration can share them without an
import cycle.
"""

from __future__ import annotations

import re
import typing as typ


def mapping(value: object) -> dict[str, object] | None:
    """Return *value* as a string-keyed mapping, or None when it is not one."""
    return typ.cast("dict[str, object]", value) if isinstance(value, dict) else None


def sequence(value: object) -> list[object] | None:
    """Return *value* as a list, or None when it is not one."""
    return typ.cast("list[object]", value) if isinstance(value, list) else None


def normalise(name: str) -> str:
    """Return a Python package name in its comparison form (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()
