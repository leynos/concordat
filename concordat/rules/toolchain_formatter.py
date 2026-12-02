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


def _used_only_to_format(text: str, name: str) -> bool:
    """Return whether every reference to *name* is a `+toolchain` override of fmt.

    The override may be written directly (`cargo +$(NAME) fmt`) or through one
    alias variable (`FMT_CARGO = cargo +$(NAME)`) that is itself followed by
    `fmt` wherever it is used.

    Returns
    -------
    bool
        True when *name* is referenced and every reference is such an override.
    """
    total = len(re.findall(_ref(name), text))
    direct = len(re.findall(rf"\+{_ref(name)}[ \t]+(?:fmt|--version)\b", text))
    aliased = 0
    for alias in re.finditer(
        rf"^(?P<alias>[A-Za-z_][A-Za-z0-9_]*)\s*(?:\?=|:=|::=|=)\s*"
        rf"[^\n#]*\+{_ref(name)}\s*(?:#.*)?$",
        text,
        re.MULTILINE,
    ):
        uses = re.findall(_ref(alias["alias"]) + r"(?P<tail>[^\n]*)", text)
        if uses and all(re.match(r"[ \t]+(?:fmt|--version)\b", tail) for tail in uses):
            aliased += 1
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
