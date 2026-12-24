"""Edit a checkout's `.concordat` without losing what it already says.

Every edit is a round trip that keeps other keys, comments, quoting and the
YAML directive.
"""

from __future__ import annotations

import dataclasses
import re
import typing as typ
from io import StringIO

from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.scalarbool import ScalarBoolean

from .errors import ConcordatError
from .language_proposal import propose_languages
from .languages import (
    RUST,
    Manifest,
    ManifestError,
    language_name,
    read_manifest,
    surface_conflict,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path

CONCORDAT_FILENAME: typ.Final = ".concordat"
_DIRECTIVE: typ.Final = re.compile(r"^%YAML", re.MULTILINE)
# A key that opens a block sequence, to read how far its items are indented.
_NESTED_SEQUENCE: typ.Final = re.compile(
    r"^(?P<key> *)[^\s#-][^\n]*:[ \t]*\n(?P<dash> *)- ", re.MULTILINE
)


@dataclasses.dataclass(frozen=True, slots=True)
class LanguageRequest:
    """The languages asked for on the command line."""

    primary: str | None = None
    others: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Refuse a name the schema would reject."""
        for name in (self.primary, *self.others):
            if name is not None:
                language_name(name)

    @property
    def is_explicit(self) -> bool:
        """Whether any language was named."""
        return self.primary is not None or bool(self.others)


@dataclasses.dataclass(frozen=True, slots=True)
class Declaration:
    """What enrolment did to the language fields."""

    changed: bool = False
    note: str | None = None


def _invalid_document_error(
    specification: str, detail: object = None
) -> ConcordatError:
    """Return the error for a concordat document that does not follow the schema."""
    message = f"Repository {specification!r} has an invalid concordat document."
    if detail:
        message = f"{message} {detail}"
    return ConcordatError(message)


def _round_trip_yaml(source: str) -> YAML:
    """Return a loader and dumper that keep *source* laid out as it was written.

    Long lines are not refolded, block sequences keep their indentation, and
    the version directive is written only where there is one, or where there
    is no document yet.

    Returns
    -------
    YAML
        The configured loader and dumper.
    """
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = 1 << 20
    if not source.strip() or _DIRECTIVE.search(source):
        yaml.version = (1, 2)
    if found := _NESTED_SEQUENCE.search(source):
        offset = len(found["dash"]) - len(found["key"])
        yaml.indent(mapping=2, sequence=offset + 2, offset=offset)
    return yaml


def _load(
    path: Path, specification: str, *, allow_missing: bool
) -> tuple[YAML, dict[str, object]]:
    """Load the document, treating a blank or permitted missing file as empty."""
    try:
        source = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        if not allow_missing:
            message = f"Cannot read {path}: {error}"
            raise ConcordatError(message) from error
        source = ""
    except (OSError, UnicodeError) as error:
        message = f"Cannot read {path}: {error}"
        raise ConcordatError(message) from error
    yaml = _round_trip_yaml(source)
    try:
        document = yaml.load(source) if source.strip() else {}
    except YAMLError as error:
        message = f"Cannot read {path}: {error}"
        raise ConcordatError(message) from error
    if not isinstance(document, dict):
        raise _invalid_document_error(specification)
    return yaml, typ.cast("dict[str, object]", document)


def _save(path: Path, yaml: YAML, document: dict[str, object]) -> None:
    """Finish serializing before the existing document is opened for writing."""
    output = StringIO()
    yaml.dump(document, output)
    path.write_text(output.getvalue(), encoding="utf-8")


def set_enrolled_value(location: Path, *, value: bool, specification: str) -> bool:
    """Update only the enrolment flag, retaining repository policy and comments.

    Returns
    -------
    bool
        Whether the document changed.

    Raises
    ------
    _invalid_document_error
        Builds the ConcordatError raised when the document cannot be
        disenrolled because it is not a mapping with a boolean flag.
    """
    destination = location / CONCORDAT_FILENAME
    yaml, mapping = _load(destination, specification, allow_missing=value)
    current = mapping.get("enrolled")
    # Anchored YAML booleans carry metadata on an int subclass.
    if isinstance(current, ScalarBoolean):
        current = bool(current)
    if not value and not isinstance(current, bool):
        raise _invalid_document_error(specification)
    if current is value:
        return False
    # A declaration written for a new enrolment follows the flag.
    if list(mapping) == ["language"]:
        typ.cast("CommentedMap", mapping).insert(0, "enrolled", value)
    else:
        mapping["enrolled"] = value
    _save(destination, yaml, mapping)
    return True


def _proposal(manifest: Manifest, tracked: cabc.Iterable[str]) -> tuple[str, ...]:
    """Propose languages that agree with any declared Rust surfaces."""
    proposed = propose_languages(tracked)
    if manifest.rust_surfaces is None:
        return proposed
    if not manifest.rust_surfaces:
        return tuple(name for name in proposed if name != RUST)
    return proposed if RUST in proposed else (*proposed, RUST)


def _wanted(
    manifest: Manifest, request: LanguageRequest, tracked: cabc.Iterable[str]
) -> tuple[str | None, tuple[str, ...], bool]:
    """Return the languages to record and whether they were proposed."""
    if not request.is_explicit:
        # An existing declaration, or an enrolment already made, stays as it is.
        if manifest.enrolled or manifest.languages:
            return manifest.primary, manifest.others, False
        proposed = _proposal(manifest, tracked)
        return (proposed[0] if proposed else None), proposed[1:], True
    primary = request.primary or manifest.primary
    others = request.others or manifest.others
    unique = tuple(name for name in dict.fromkeys(others) if name != primary)
    return primary, unique, False


def _write_languages(
    document: dict[str, object], primary: str, others: tuple[str, ...]
) -> None:
    """Set the two language fields, editing an existing list in place."""
    language = document.get("language")
    if language is None:
        language = document["language"] = CommentedMap()
    mapping = typ.cast("CommentedMap", language)
    # New fields go first: a comment after the block stays after it.
    if "primary" not in mapping:
        mapping.insert(0, "primary", primary)
    elif mapping["primary"] != primary:
        mapping["primary"] = primary
    current = typ.cast("list[str] | None", mapping.get("others"))
    if current is None:
        if others:
            mapping.insert(1, "others", list(others))
        return
    for index in reversed(range(len(current))):
        if current[index] not in others:
            del current[index]
    current.extend([name for name in others if name not in current])


def _note(primary: str, others: tuple[str, ...], *, proposed: bool) -> str:
    """Describe the languages written."""
    note = f"{'proposed' if proposed else 'declared'} primary language {primary}"
    return f"{note} (others: {', '.join(others)})" if others else note


def declare_languages(
    location: Path,
    request: LanguageRequest,
    *,
    tracked: cabc.Iterable[str],
    specification: str,
) -> Declaration:
    """Record the requested languages, or propose them for a new enrolment.

    Returns
    -------
    Declaration
        Whether the document changed, and what to tell the user.

    Raises
    ------
    ConcordatError
        If an explicit request names no primary language. Nothing is written.
    _invalid_document_error
        Builds the ConcordatError raised when the document is invalid or the
        request disagrees with its declared Rust surfaces. Nothing is written.
    """
    destination = location / CONCORDAT_FILENAME
    yaml, document = _load(destination, specification, allow_missing=True)
    try:
        manifest = read_manifest(document)
    except ManifestError as error:
        # Without options there is nothing to add, so enrolment proceeds.
        if not request.is_explicit:
            return Declaration()
        raise _invalid_document_error(specification, error) from error
    primary, others, proposed = _wanted(manifest, request, tracked)
    if primary is None:
        if request.is_explicit:
            message = f"{specification}: --primary-language is required here."
            raise ConcordatError(message)
        if manifest.enrolled:
            return Declaration()
        return Declaration(note="no language proposed; pass --primary-language")
    wanted = dataclasses.replace(manifest, primary=primary, others=others)
    if wanted == manifest:
        return Declaration()
    if conflict := surface_conflict(wanted):
        raise _invalid_document_error(specification, conflict)
    _write_languages(document, primary, others)
    _save(destination, yaml, document)
    return Declaration(changed=True, note=_note(primary, others, proposed=proposed))
