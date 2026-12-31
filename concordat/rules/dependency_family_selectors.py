"""Dispatch a declared selector to the reader for its kind.

A `.concordat` derived input names each copied value by kind, so one small
registry keeps the kinds and their resolvers together. Comparing the resolved
value with the canonical one and carrying any reviewed override happen here,
once, for every kind.
"""

from __future__ import annotations

import typing as typ

from .dependency_family_contract import text
from .dependency_family_coverage import mapping, sequence
from .dependency_family_makefile import makefile_recipe, makefile_variable
from .dependency_family_selector_facts import (
    RESOLVED,
    UNRESOLVED,
    Canonical,
    Selector,
    matches,
)
from .dependency_family_workflow import (
    action_input,
    action_ref,
    workflow_env,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

type SelectorResolver = cabc.Callable[[pathlib.Path, dict[str, object]], Selector]

_SELECTORS: typ.Final[dict[str, SelectorResolver]] = {
    "makefile-variable": makefile_variable,
    "makefile-recipe": makefile_recipe,
    "workflow-env": workflow_env,
    "action-input": action_input,
    "action-ref": action_ref,
}


def _apply_override(selector: Selector, table: dict[str, object]) -> None:
    """Record a reviewed override beside the selector it covers."""
    override = text(table.get("override"))
    if override is None:
        return
    selector["override"] = override
    selector["override_rationale"] = text(table.get("override_rationale"))
    selector["override_review_trigger"] = text(table.get("override_review_trigger"))


def _record_match(found: Selector, canonical: Canonical, comparator: str) -> Selector:
    """Return *found* carrying its comparison, or the reason it has none.

    A comparison the audit cannot evaluate is not a match. Leaving it as a
    resolved selector with no verdict would let a `satisfies` clause this
    module does not implement pass silently, so the fact becomes unresolved
    and the policy reports it (DF-006).

    Returns
    -------
    Selector
        The selector, unresolved when its comparison is unknown.
    """
    outcome = matches(canonical, found, comparator)
    found["matches"] = outcome
    if outcome is not None or found["status"] != RESOLVED:
        return found
    return {
        **found,
        "status": UNRESOLVED,
        "reason": "the comparison against the canonical value is unknown",
    }


def selector(
    checkout: pathlib.Path,
    entry: object,
    canonical: Canonical,
    comparator: str,
) -> Selector | None:
    """Return one selector fact, or None when its declaration is malformed."""
    table = mapping(entry)
    if table is None:
        return None
    resolver = _SELECTORS.get(text(table.get("kind")) or "")
    if resolver is None:
        return None
    found = _record_match(resolver(checkout, table), canonical, comparator)
    _apply_override(found, table)
    return found


def selector_list(
    checkout: pathlib.Path,
    value: object,
    canonical: Canonical,
    comparator: str,
) -> list[Selector]:
    """Return every selector of a known kind, dropping the unknown ones."""
    return [
        found
        for entry in sequence(value) or []
        if (found := selector(checkout, entry, canonical, comparator)) is not None
    ]
