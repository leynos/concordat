"""Share the `.concordat` declaration helpers the contract readers use.

A bound and a derived input are both declared in the same `dependencies`
section, and both must refuse a malformed container rather than read it as an
empty declaration. Keeping the small text and list helpers here means the two
readers agree on what counts as present, blank or unusable.
"""

from __future__ import annotations

import typing as typ

from .dependency_family_coverage import sequence

if typ.TYPE_CHECKING:
    import collections.abc as cabc


def text(value: object) -> str | None:
    """Return a non-blank scalar as text, or None."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def strings(value: object) -> list[str]:
    """Return a list's non-blank string items, in order."""
    return [
        item.strip()
        for item in sequence(value) or []
        if isinstance(item, str) and item.strip()
    ]


def evidence(value: object) -> list[str]:
    """Return an evidence field as a list of non-blank strings."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    return strings(value)


def required_text(
    table: dict[str, object] | None, names: cabc.Sequence[str]
) -> tuple[str, ...] | None:
    """Return the named fields as text, or None when any is missing.

    Returns
    -------
    tuple[str, ...] | None
        The fields in order, or None when any is missing.
    """
    if table is None:
        return None
    values = tuple(text(table.get(name)) for name in names)
    if any(value is None for value in values):
        return None
    return typ.cast("tuple[str, ...]", values)


def contract_list(
    section: dict[str, object], key: str, problems: list[str]
) -> list[object]:
    """Return one `.concordat` dependencies list, or report its shape.

    A container of another shape, such as a mapping, must not read as an empty
    list: the entries it was meant to carry would vanish from the facts and a
    broken document would become a pass. An omitted key stays valid.

    Returns
    -------
    list[object]
        The entries, or an empty list when the key is omitted or unusable.
    """
    raw = section.get(key)
    listed = sequence(raw)
    if raw is not None and listed is None:
        problems.append(f"dependencies.{key} in .concordat is not a list")
        return []
    return listed or []
