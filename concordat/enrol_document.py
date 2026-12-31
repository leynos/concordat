"""Edit a checkout's `.concordat` without losing what it already says.

Every edit is a round trip that keeps other keys, comments, quoting and the
YAML directive.
"""

from __future__ import annotations

import dataclasses
import typing as typ

from ruamel.yaml.scalarbool import ScalarBoolean

from .errors import ConcordatError
from .language_proposal import propose_languages
from .language_writer import is_shared, write_languages
from .languages import (
    RUST,
    Manifest,
    ManifestError,
    language_name,
    read_manifest,
    surface_conflict,
)
from .yaml_document import load_document, save_document

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path

    from ruamel.yaml import YAML
    from ruamel.yaml.comments import CommentedMap

CONCORDAT_FILENAME: typ.Final = ".concordat"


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


def _load(
    path: Path, specification: str, *, allow_missing: bool
) -> tuple[YAML, dict[str, object]]:
    """Load the document, which must be a mapping.

    Returns
    -------
    tuple[YAML, dict[str, object]]
        The dumper that preserves the layout, and the document.

    Raises
    ------
    _invalid_document_error
        Builds the ConcordatError raised when the document is not a mapping.
    """
    yaml, document = load_document(path, allow_missing=allow_missing)
    if not isinstance(document, dict):
        raise _invalid_document_error(specification)
    return yaml, typ.cast("dict[str, object]", document)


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
    save_document(destination, yaml, mapping)
    return True


def _proposal(manifest: Manifest, tracked: cabc.Iterable[str]) -> tuple[str, ...]:
    """Propose languages that agree with any declared Rust surfaces."""
    proposed = propose_languages(tracked)
    if manifest.rust_surfaces is None:
        return proposed
    if not manifest.rust_surfaces:
        return tuple(name for name in proposed if name != RUST)
    return proposed if RUST in proposed else (*proposed, RUST)


def _requested(
    manifest: Manifest, request: LanguageRequest
) -> tuple[str | None, tuple[str, ...]]:
    """Merge the explicit options over the existing declaration."""
    primary = request.primary or manifest.primary
    others = request.others or manifest.others
    return primary, tuple(name for name in dict.fromkeys(others) if name != primary)


def _wanted(
    manifest: Manifest, request: LanguageRequest, tracked: cabc.Iterable[str]
) -> tuple[str | None, tuple[str, ...], bool]:
    """Return the languages to record and whether they were proposed."""
    if request.is_explicit:
        return (*_requested(manifest, request), False)
    # An existing declaration, or an enrolment already made, stays as it is.
    if manifest.enrolled or manifest.languages:
        return manifest.primary, manifest.others, False
    proposed = _proposal(manifest, tracked)
    return (proposed[0] if proposed else None), proposed[1:], True


def _note(primary: str, others: tuple[str, ...], *, proposed: bool) -> str:
    """Describe the languages written."""
    note = f"{'proposed' if proposed else 'declared'} primary language {primary}"
    return f"{note} (others: {', '.join(others)})" if others else note


def _existing_declaration(
    document: dict[str, object], request: LanguageRequest, specification: str
) -> Manifest | None:
    """Read the declaration, or return ``None`` to leave a bad one alone."""
    try:
        return read_manifest(document)
    except ManifestError as error:
        # Without options there is nothing to add, so enrolment proceeds.
        if request.is_explicit:
            raise _invalid_document_error(specification, error) from error
        return None


def _refuse_conflict(
    wanted: Manifest, request: LanguageRequest, specification: str
) -> None:
    """Refuse to enrol, or to amend into, a self-contradicting declaration.

    A repository already enrolled and not being amended is left as it is.

    Raises
    ------
    _invalid_document_error
        Builds the ConcordatError raised when the surfaces and languages
        disagree.
    """
    if wanted.enrolled and not request.is_explicit:
        return
    if conflict := surface_conflict(wanted):
        raise _invalid_document_error(specification, conflict)


def _without_primary(
    manifest: Manifest, request: LanguageRequest, specification: str
) -> Declaration:
    """Answer when no primary language is named, declared or proposed."""
    if request.is_explicit:
        message = f"{specification}: --primary-language is required here."
        raise ConcordatError(message)
    if manifest.enrolled:
        return Declaration()
    return Declaration(note="no language proposed; pass --primary-language")


def _record(
    document: dict[str, object],
    primary: str,
    others: tuple[str, ...],
    specification: str,
) -> None:
    """Write the fields unless a YAML alias would carry the edit elsewhere.

    Raises
    ------
    _invalid_document_error
        Builds the ConcordatError raised when `language` is shared.
    """
    language = document.get("language")
    if language is not None and is_shared(document, language):
        detail = "language is shared through a YAML alias; write it out in full."
        raise _invalid_document_error(specification, detail)
    write_languages(document, primary, others)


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

    Nothing is written when the helpers raise `ConcordatError`: the document
    is invalid, shares `language` through an alias, disagrees with its declared
    Rust surfaces, or an explicit request names no primary language.
    """
    destination = location / CONCORDAT_FILENAME
    yaml, document = _load(destination, specification, allow_missing=True)
    manifest = _existing_declaration(document, request, specification)
    if manifest is None:
        return Declaration()
    primary, others, proposed = _wanted(manifest, request, tracked)
    wanted = dataclasses.replace(manifest, primary=primary, others=others)
    if primary is None:
        answer = _without_primary(manifest, request, specification)
        _refuse_conflict(wanted, request, specification)
        return answer
    _refuse_conflict(wanted, request, specification)
    if wanted == manifest:
        return Declaration()
    _record(document, primary, others, specification)
    save_document(destination, yaml, document)
    return Declaration(changed=True, note=_note(primary, others, proposed=proposed))
