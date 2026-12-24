"""Write the language fields into a round-trip `.concordat` document.

Values are replaced, never edited in place: a YAML alias can make another key
share the same object.
"""

from __future__ import annotations

import typing as typ

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import CommentMark
from ruamel.yaml.tokens import CommentToken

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


def _comment_slots(text: str, column: int) -> list[object]:
    """Return ruamel's comment slots holding *text* after a value."""
    return [CommentToken(text, CommentMark(column), None), None, None, None]


def _item_comment(sequence: CommentedSeq, position: int) -> tuple[str, int]:
    """Return the comment text after an item, and its column."""
    slots = sequence.ca.items.get(position)
    if not slots or slots[0] is None:
        return "", 0
    return slots[0].value, slots[0].column


def _copy_item_comments(old: CommentedSeq, new: CommentedSeq) -> str:
    """Carry the comment of each retained item to its new position.

    ruamel stores the lines that follow a list with its last item, so those
    lines are held back.

    Returns
    -------
    str
        The lines that follow the list, for the caller to place after it.
    """
    last = len(old) - 1
    text, _ = _item_comment(old, last)
    following = text.partition("\n")[2]
    for position, name in enumerate(new):
        if name not in old:
            continue
        source = old.index(name)
        text, column = _item_comment(old, source)
        kept = text.removesuffix(following) if source == last else text
        if kept.strip():
            new.ca.items[position] = _comment_slots(kept, column)
    return following


def _replacement(current: object, others: tuple[str, ...]) -> tuple[CommentedSeq, str]:
    """Return a list of *others* styled as *current*, and the lines after it."""
    fresh = CommentedSeq(others)
    following = ""
    if isinstance(current, CommentedSeq):
        following = _copy_item_comments(current, fresh)
        if current.fa.flow_style():
            fresh.fa.set_flow_style()
    return fresh, following


def _place_after_empty_list(mapping: CommentedMap, following: str) -> None:
    """Write every comment around `others` after its empty list.

    ruamel joins later lines when a comment stands between a key and an empty
    list, which makes the file invalid.
    """
    slots = mapping.ca.items.get("others") or [None, None, None, None]
    beside, above = slots[2], slots[3] or []
    text = beside.value if beside else "\n"
    text += "".join(" " * token.column + token.value for token in above)
    text += following
    column = beside.column if beside else 0
    kept = CommentToken(text, CommentMark(column), None) if text.strip() else None
    mapping.ca.items["others"] = [None, None, kept, None]


def _replace_others(mapping: CommentedMap, others: tuple[str, ...]) -> None:
    """Replace the list, keeping the lines after it after the new one."""
    fresh, following = _replacement(mapping["others"], others)
    mapping["others"] = fresh
    if not fresh:
        _place_after_empty_list(mapping, following)
    elif following:
        last = len(fresh) - 1
        text, column = _item_comment(fresh, last)
        fresh.ca.items[last] = _comment_slots((text or "\n") + following, column)


def _write_others(mapping: CommentedMap, others: tuple[str, ...]) -> None:
    """Make `language.others` equal to *others*."""
    current = mapping.get("others")
    if current is None:
        if others:
            mapping.insert(1, "others", list(others))
    elif current != list(others):
        _replace_others(mapping, others)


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
