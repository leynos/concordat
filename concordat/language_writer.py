"""Write the language fields into a round-trip `.concordat` document.

Values are replaced, never edited in place: a YAML alias can make another key
share the same object.
"""

from __future__ import annotations

import typing as typ

from ruamel.yaml.comments import CommentedMap, CommentedSeq

if typ.TYPE_CHECKING:
    import collections.abc as cabc


def _children(node: object) -> cabc.Iterable[object]:
    """Return the values directly inside *node*."""
    if isinstance(node, dict):
        return node.values()
    return node if isinstance(node, list) else ()


def is_shared(document: object, target: object) -> bool:
    """Return whether more than one place in *document* holds *target*.

    Returns
    -------
    bool
        Whether a YAML alias shares the object.
    """
    references = 0
    pending = [document]
    seen: set[int] = set()
    while pending:
        node = pending.pop()
        for child in _children(node):
            references += child is target
            if id(child) not in seen:
                seen.add(id(child))
                pending.append(child)
    return references > 1


def _copy_item_comments(old: CommentedSeq, new: CommentedSeq) -> None:
    """Carry the comment of each retained item to its new position."""
    for position, name in enumerate(new):
        if name in old and (comment := old.ca.items.get(old.index(name))):
            new.ca.items[position] = comment


def _replacement(current: object, others: tuple[str, ...]) -> CommentedSeq:
    """Return a fresh list of *others* in the style of *current*."""
    fresh = CommentedSeq(others)
    if isinstance(current, CommentedSeq):
        _copy_item_comments(current, fresh)
        if current.fa.flow_style():
            fresh.fa.set_flow_style()
    return fresh


def _write_others(mapping: CommentedMap, others: tuple[str, ...]) -> None:
    """Make `language.others` equal to *others*."""
    current = mapping.get("others")
    if current is None:
        if others:
            mapping.insert(1, "others", list(others))
    elif current != list(others):
        mapping["others"] = _replacement(current, others)


def write_languages(
    document: dict[str, object], primary: str, others: tuple[str, ...]
) -> None:
    """Set the two language fields of *document*.

    The caller has checked that the `language` mapping is not shared.
    """
    language = document.get("language")
    if language is None:
        language = document["language"] = CommentedMap()
    mapping = typ.cast("CommentedMap", language)
    # New fields go first: a comment after the block stays after it.
    if "primary" not in mapping:
        mapping.insert(0, "primary", primary)
    elif mapping["primary"] != primary:
        mapping["primary"] = primary
    _write_others(mapping, others)
