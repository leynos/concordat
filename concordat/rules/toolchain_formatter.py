"""Find the dated nightly a Makefile reserves for the formatter.

A repository can build on a stable pin and still format with a nightly, because
its rustfmt configuration uses nightly-only options. That second toolchain is
not competing with the pin when it is named exactly and only formatting uses it.
The Makefile shape that proves this is a variable whose name ends in
`TOOLCHAIN`, assigned a dated nightly, and referenced only as the `+toolchain`
override of `cargo fmt`.
"""

from __future__ import annotations

import re
import typing as typ

from .fs_probe import probe_file

if typ.TYPE_CHECKING:
    import pathlib

_ASSIGNMENT: typ.Final = re.compile(
    r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*TOOLCHAIN)\s*(?:\?=|:=|::=|=)\s*"
    r"(?P<value>nightly-\d{4}-\d{2}-\d{2})\s*(?:#.*)?$",
    re.MULTILINE,
)
_MAKEFILE_NAMES: typ.Final = ("Makefile", "makefile", "GNUmakefile")


def _ref(name: str) -> str:
    """Return a pattern for a `$(NAME)` or `${NAME}` reference."""
    return rf"[$][({{]{re.escape(name)}[)}}]"


# The command that carries a `+toolchain` override: `cargo` itself, or a Make
# variable standing for it such as `$(CARGO)`.
_CARGO: typ.Final = r"(?:\bcargo|[$][({][A-Za-z_]*CARGO[A-Za-z_]*[)}])"
# Where a command may start: a recipe or line start (with Make's `@`, `-` and
# `+` prefixes), after a shell separator or a command substitution, or as the
# value of a variable assignment. `echo cargo +x fmt` starts nothing.
_START: typ.Final = (
    r"(?:^[ \t]*[@+-]*[ \t]*|[;&|(][ \t]*|[$][(]shell[ \t]+"
    r"|^[A-Za-z_][A-Za-z0-9_]*[ \t]*(?:\?=|:=|::=|=)[ \t]*)"
)
# The exact `fmt` subcommand, so `fmt-check` and `fmt_all` do not qualify.
_FMT: typ.Final = r"[ \t]+fmt(?![\w-])"


def _used_only_to_format(text: str, name: str) -> bool:
    """Return whether every reference to *name* is a `+toolchain` override of fmt.

    The override may be written directly (`cargo +$(NAME) fmt`) or through one
    alias variable (`FMT_CARGO = cargo +$(NAME)`) whose every use is followed by
    the exact `fmt` argument. Each reference is judged on its own, so one
    formatting use cannot excuse another command on the same line.

    Returns
    -------
    bool
        True when *name* is referenced and every reference is such an override.
    """
    total = len(re.findall(_ref(name), text))
    direct = len(
        re.findall(rf"{_START}{_CARGO}[ \t]+\+{_ref(name)}{_FMT}", text, re.MULTILINE)
    )
    aliased = 0
    for alias in re.finditer(
        rf"^(?P<alias>[A-Za-z_][A-Za-z0-9_]*)\s*(?:\?=|:=|::=|=)[ \t]*"
        rf"{_CARGO}[ \t]+\+{_ref(name)}[ \t]*(?:#.*)?$",
        text,
        re.MULTILINE,
    ):
        uses = len(re.findall(_ref(alias["alias"]), text))
        formatting = len(
            re.findall(_START + _ref(alias["alias"]) + _FMT, text, re.MULTILINE)
        )
        aliased += int(uses > 0 and uses == formatting)
    return total > 0 and total == direct + aliased


def formatter_nightlies(checkout: pathlib.Path) -> list[str]:
    """Return the dated nightlies the root Makefile reserves for formatting.

    Returns
    -------
    list[str]
        The distinct dated nightlies, sorted; empty when the Makefile is absent
        or unreadable, so the policy then judges every workflow nightly.
    """
    found: set[str] = set()
    for name in _MAKEFILE_NAMES:
        path = checkout / name
        probe = probe_file(path)
        if probe.read_error is not None or not probe.present:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found.update(
            match["value"]
            for match in _ASSIGNMENT.finditer(text)
            if _used_only_to_format(text, match["name"])
        )
    return sorted(found)
