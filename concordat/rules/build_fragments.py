"""Associate file-backed Cargo overrides with the Make recipes selecting them."""

from __future__ import annotations

import typing as typ

from .cargo_config import CargoConfigFacts, inspect_config_file
from .interrogate_invocation import lex_segments
from .make_commands import command_start
from .makefile_expansion import expand, single_assignments
from .markdown_envelope import is_file, within_checkout

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    from .makefile_facts import MakeutilReport


class ConfigSite(typ.TypedDict):
    """Identify a configuration by its recipe line for the policy's gate walk."""

    line: int
    config: CargoConfigFacts


def _operands(text: str) -> cabc.Iterator[str]:
    """Yield file operands, excluding inline TOML and test program arguments."""
    for words in lex_segments(text.lstrip("@-+")) or []:
        start = command_start(words)
        if words[start : start + 1] != ["cargo"]:
            continue
        yield from _config_values(words[start + 1 :])


def _config_values(words: list[str]) -> cabc.Iterator[str]:
    """Stop reading Cargo options at the test program argument delimiter."""
    arguments = iter(words)
    for word in arguments:
        if word == "--":
            break
        if word == "--config":
            yield next(arguments, "")
        elif word.startswith("--config="):
            yield word.removeprefix("--config=")


def _references(report: MakeutilReport) -> cabc.Iterator[tuple[int, str]]:
    """Keep only literal candidate paths after Make expansion."""
    values = single_assignments(report["variables"])
    recipes = (recipe for rule in report["rules"] for recipe in rule["recipes"])
    for recipe in recipes:
        reading = expand(recipe["text"], values)
        for operand in _operands(reading.text):
            if operand and not {"=", "$"}.intersection(operand):
                yield recipe["location"]["start_line"], operand


def config_sites(
    checkout: pathlib.Path, root: pathlib.Path, report: MakeutilReport
) -> list[ConfigSite]:
    """Read each referenced file once and leave reachability to the policy."""
    sites: list[ConfigSite] = []
    cache: dict[pathlib.Path, CargoConfigFacts] = {}
    for line, operand in _references(report):
        path = checkout / operand
        if not within_checkout(root, path, "read Cargo fragment") or not is_file(
            path, "read Cargo fragment"
        ):
            continue
        if path not in cache:
            cache[path] = inspect_config_file(checkout, path)
        sites.append({"line": line, "config": cache[path]})
    return sites
