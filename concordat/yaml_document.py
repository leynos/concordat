"""Load and save a `.concordat` without disturbing how it was written."""

from __future__ import annotations

import re
import typing as typ
from io import StringIO

from ruamel.yaml import YAML, YAMLError

from .errors import ConcordatError

if typ.TYPE_CHECKING:
    from pathlib import Path

_DIRECTIVE: typ.Final = re.compile(r"^%YAML", re.MULTILINE)
# A key that opens a block sequence, to read how far its items are indented.
_NESTED_SEQUENCE: typ.Final = re.compile(
    r"^(?P<key> *)[^\s#-][^\n]*:[ \t]*\n(?P<dash> *)- ", re.MULTILINE
)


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


def _read_error(path: Path, error: Exception) -> ConcordatError:
    """Return the error for a document that cannot be read."""
    message = f"Cannot read {path}: {error}"
    return ConcordatError(message)


def _read_source(path: Path, *, allow_missing: bool) -> str:
    """Return the text of *path*, or nothing for a permitted missing file."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        if allow_missing:
            return ""
        raise _read_error(path, error) from error
    except (OSError, UnicodeError) as error:
        raise _read_error(path, error) from error


def load_document(path: Path, *, allow_missing: bool) -> tuple[YAML, object]:
    """Load *path*, treating a blank or permitted missing file as empty.

    Returns
    -------
    tuple[YAML, object]
        The dumper that preserves the layout, and the decoded document.

    Raises
    ------
    _read_error
        Builds the ConcordatError raised when the file cannot be read or is
        not YAML.
    """
    source = _read_source(path, allow_missing=allow_missing)
    yaml = _round_trip_yaml(source)
    try:
        document = yaml.load(source) if source.strip() else {}
    except (YAMLError, ValueError, RecursionError) as error:
        raise _read_error(path, error) from error
    return yaml, document


def save_document(path: Path, yaml: YAML, document: object) -> None:
    """Finish serializing before the existing document is opened for writing."""
    output = StringIO()
    yaml.dump(document, output)
    path.write_text(output.getvalue(), encoding="utf-8")
