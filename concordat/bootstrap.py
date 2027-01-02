"""Bootstrap owner configuration only for commands that change state."""

from __future__ import annotations

import typing as typ
from functools import wraps

from .estate_config import migrate_legacy_config

if typ.TYPE_CHECKING:
    import collections.abc as cabc


def mutating_command[**P, T](command: cabc.Callable[P, T]) -> cabc.Callable[P, T]:
    """Migrate after argument parsing, before the command reads owner state."""

    @wraps(command)
    def invoke(*args: P.args, **kwargs: P.kwargs) -> T:
        """Keep migration failures ahead of any command effects."""
        migrate_legacy_config()
        return command(*args, **kwargs)

    return invoke
