"""Resolve a declaration to the exact package identity a lock records.

A relationship between types is a statement about resolved identities, not
about names: two declarations of one package are compatible only when the lock
gives them one package entry. The same holds for a renamed bridge such as
`serde-pyobject`, whose identity must be the one the PyO3 edge resolves.

This module is the public face of the Cargo and uv readers; the lock
vocabulary they share lives in `dependency_family_resolution_facts`. It reads
an already-decoded lock document and performs no I/O. A name with two
plausible locked versions is `ambiguous`, never silently one of them.
"""

from __future__ import annotations

from .dependency_family_cargo_resolution import CargoScope, resolve_cargo
from .dependency_family_resolution_facts import (
    Resolution,
    package_id,
    parse_cargo_version,
)
from .dependency_family_uv_resolution import Lane, PythonScope, resolve_python

__all__ = [
    "CargoScope",
    "Lane",
    "PythonScope",
    "Resolution",
    "package_id",
    "parse_cargo_version",
    "resolve_cargo",
    "resolve_python",
]
