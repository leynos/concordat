"""The languages a `.concordat` document declares.

`language.primary` and `language.others` are the only source of a repository's
languages (design table 2). This module reads and checks a decoded document; it
never looks at repository contents.
"""

from __future__ import annotations

import dataclasses
import pathlib
import re
import typing as typ

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarbool import ScalarBoolean

from .errors import ConcordatError, OperationalRuleError
from .rules.rust_surfaces import declared_surface_declarations

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .rules.rust_surfaces import SurfaceDeclaration

RUST: typ.Final = "rust"
_LANGUAGE_NAME: typ.Final = re.compile(r"[a-z0-9][a-z0-9+#._-]*")
_DOCUMENT_PATH: typ.Final = pathlib.Path(".concordat")


class ManifestError(ConcordatError):
    """A `.concordat` document does not follow the schema."""


@dataclasses.dataclass(frozen=True, slots=True)
class Manifest:
    """The enrolment flag and language declaration of one repository.

    ``rust_surfaces`` is ``None`` when no surface list is declared, and empty
    when the repository declares that it governs no Rust.
    """

    enrolled: bool = False
    primary: str | None = None
    others: tuple[str, ...] = ()
    rust_surfaces: tuple[SurfaceDeclaration, ...] | None = None

    @property
    def languages(self) -> tuple[str, ...]:
        """The declared languages, the primary one first."""
        primary = () if self.primary is None else (self.primary,)
        return primary + self.others


def language_name(value: object) -> str:
    """Return *value* when it is a lowercase language name.

    Returns
    -------
    str
        The language name.

    Raises
    ------
    ManifestError
        If *value* is not a lowercase name without spaces.
    """
    if isinstance(value, str) and _LANGUAGE_NAME.fullmatch(value):
        return value
    message = f"a language must be a lowercase name, not {value!r}"
    raise ManifestError(message)


def parse_manifest(text: str) -> Manifest:
    """Parse the text of a `.concordat` document.

    Returns
    -------
    Manifest
        The declaration; an empty document declares nothing.

    Raises
    ------
    ManifestError
        If the text is not YAML or does not follow the schema.
    """
    yaml = YAML(typ="safe", pure=True)
    yaml.version = (1, 2)
    try:
        document: object = yaml.load(text)
    except (YAMLError, ValueError, RecursionError) as error:
        message = f"invalid YAML: {' '.join(str(error).split())}"
        raise ManifestError(message) from error
    if document is None:
        return Manifest()
    if not isinstance(document, dict):
        message = "the document must be a mapping"
        raise ManifestError(message)
    return read_manifest(typ.cast("dict[str, object]", document))


def _enrolled_flag(document: cabc.Mapping[str, object]) -> bool:
    """Return the enrolment flag, which defaults to false."""
    enrolled = document.get("enrolled", False)
    # A round-trip load wraps an anchored boolean in an `int` subclass.
    if not isinstance(enrolled, bool | ScalarBoolean):
        message = "enrolled must be a boolean"
        raise ManifestError(message)
    return bool(enrolled)


def _language_mapping(document: cabc.Mapping[str, object]) -> dict[str, object]:
    """Return the `language` mapping, empty when there is none."""
    language = document.get("language")
    if language is None:
        return {}
    if not isinstance(language, dict):
        message = "language must be a mapping"
        raise ManifestError(message)
    return typ.cast("dict[str, object]", language)


def _other_languages(language: cabc.Mapping[str, object]) -> tuple[str, ...]:
    """Return the names in `language.others`."""
    others = language.get("others")
    if others is None:
        return ()
    if not isinstance(others, list):
        message = "language.others must be a list"
        raise ManifestError(message)
    return tuple(language_name(item) for item in others)


def _surfaces(
    document: cabc.Mapping[str, object],
) -> tuple[SurfaceDeclaration, ...] | None:
    """Return the declared Rust surfaces, checked as the audit checks them."""
    try:
        return declared_surface_declarations(dict(document), _DOCUMENT_PATH)
    except OperationalRuleError as error:
        raise ManifestError(str(error)) from error


def read_manifest(document: cabc.Mapping[str, object]) -> Manifest:
    """Read the declaration from a decoded `.concordat` document.

    A field of the wrong shape raises `ManifestError` from the helpers.

    Returns
    -------
    Manifest
        The enrolment flag and the declared languages.
    """
    enrolled = _enrolled_flag(document)
    language = _language_mapping(document)
    others = _other_languages(language)
    surfaces = _surfaces(document)
    primary = language.get("primary")
    return Manifest(
        enrolled=enrolled,
        primary=None if primary is None else language_name(primary),
        others=others,
        rust_surfaces=surfaces,
    )


def surface_conflict(manifest: Manifest) -> str | None:
    """Return how the Rust surfaces disagree with the languages, if they do.

    Returns
    -------
    str | None
        The disagreement, or ``None`` when the two agree.
    """
    surfaces = manifest.rust_surfaces
    if surfaces is None:
        return None
    names_rust = RUST in manifest.languages
    if surfaces and not names_rust:
        return (
            "language.rust.surfaces has entries, but neither language.primary "
            "nor language.others names rust"
        )
    if not surfaces and names_rust:
        return "rust is declared, but language.rust.surfaces is empty"
    return None
