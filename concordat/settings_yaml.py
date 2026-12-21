"""Create an independent YAML codec per configuration operation."""

from __future__ import annotations

import contextlib
import os
import tempfile
import typing as typ
from pathlib import Path

from filelock import BaseFileLock, FileLock
from ruamel.yaml import YAML


def settings_yaml(*, headline: bool = False) -> YAML:
    """Keep headline ordering and the existing safe estate serialization."""
    codec = YAML(typ="rt" if headline else "safe")
    codec.default_flow_style = False
    if not headline:
        codec.explicit_start = False
        codec.explicit_end = False
        codec.indent(mapping=2, sequence=4, offset=2)
        codec.sort_base_mapping_type_on_output = False
    return codec


def settings_lock(path: Path) -> BaseFileLock:
    """Share one reentrant advisory lock across nested migration steps."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return FileLock(str(path.resolve()) + ".lock", is_singleton=True)


def replace_settings(
    path: Path, data: dict[str, typ.Any], *, headline: bool = False
) -> None:
    """Publish complete YAML by replacing a sibling file on the same volume."""
    path = path.resolve()
    with contextlib.ExitStack() as cleanup:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
        ) as stream:
            temporary = Path(stream.name)
            cleanup.callback(temporary.unlink, missing_ok=True)
            settings_yaml(headline=headline).dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
