"""Find the command behind `sudo`, `env` and similar wrappers."""

from __future__ import annotations

from pathlib import PurePosixPath

_PREFIXES = frozenset({"sudo", "exec", "command", "env"})
# Wrapper options whose value is the next word, not the wrapped command.
_VALUE_FLAGS = {
    "sudo": frozenset({"-u", "--user", "-g", "--group"}),
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
}


def unwrapped(words: list[str]) -> list[str]:
    """Return *words* from the wrapped command on, without wrapper options.

    Returns
    -------
    list[str]
        The command and its arguments.
    """
    while words and (name := PurePosixPath(words[0]).name) in _PREFIXES:
        words = _after_options(name, words[1:])
    return words


def _after_options(name: str, words: list[str]) -> list[str]:
    """Drop the options of wrapper *name*, and `env`'s assignments."""
    value_flags = _VALUE_FLAGS.get(name, frozenset())
    while words and _belongs_to(name, words[0]):
        words = words[2:] if words[0] in value_flags else words[1:]
    return words


def _belongs_to(name: str, word: str) -> bool:
    """Return whether *word* configures wrapper *name*."""
    if word.startswith("-"):
        return True
    return name == "env" and "=" in word
