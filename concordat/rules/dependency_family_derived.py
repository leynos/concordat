"""Collect consumer-declared bounds and derived-input equality facts.

A relationship is only as strong as the places a repository copies its version
into. This module is the public face of the two `.concordat` readers: a
documented bound that must not be relaxed, and a canonical version or action
pin that scripts, workflows and action inputs must still match.

The readers live in `dependency_family_bounds` and `dependency_family_inputs`;
the selector readers they share live in `dependency_family_selectors`.
Selectors resolve outside policy; anything unestablished is indeterminate.
"""

from __future__ import annotations

from .dependency_family_bounds import (
    UNKNOWN_STATUS,
    ProtectedBound,
    protected_bounds,
)
from .dependency_family_inputs import DerivedInput, derived_inputs
from .dependency_family_selector_facts import (
    AMBIGUOUS,
    MISSING,
    RESOLVED,
    UNRESOLVED,
    Canonical,
    Selector,
)

__all__ = [
    "AMBIGUOUS",
    "MISSING",
    "RESOLVED",
    "UNKNOWN_STATUS",
    "UNRESOLVED",
    "Canonical",
    "DerivedInput",
    "ProtectedBound",
    "Selector",
    "derived_inputs",
    "protected_bounds",
]
