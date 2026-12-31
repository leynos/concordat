"""Read systemd-run arguments without running a shell or inspecting payload words."""

from __future__ import annotations

import hashlib
import shlex
import typing as typ
from pathlib import PurePosixPath

import tree_sitter_bash
from tree_sitter import Language, Parser

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from tree_sitter import Node

BASH = Language(tree_sitter_bash.language())
_VALUE_FLAGS = frozenset({
    "--unit",
    "-p",
    "--property",
    "--slice",
    "--description",
    "--uid",
    "--gid",
    "--working-directory",
    "--setenv",
    "-E",
    "--nice",
    "--service-type",
    "--host",
    "-H",
    "--machine",
    "-M",
})
_PREFIXES = frozenset({"sudo", "exec", "command", "env"})
# Wrapper options whose value is the next word, not the wrapped command.
_WRAPPER_VALUE_FLAGS = {
    "sudo": frozenset({"-u", "--user", "-g", "--group"}),
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
}


class Scope(typ.TypedDict):
    """One launch, including whether its shell can swallow failure."""

    path: str
    line: int
    digest: str
    collection: str
    masked: bool
    wait: bool


def _commands(root: Node) -> cabc.Iterator[Node]:
    """Visit command nodes, including those in substitutions and pipelines."""
    pending = [root]
    while pending:
        node = pending.pop()
        if node.type == "command":
            yield node
        pending.extend(reversed(node.named_children))


def _arguments(node: Node) -> list[str]:
    """Return shell words including flags, omitting assignments and redirects."""
    words = []
    for child in node.named_children:
        if child.type in {"variable_assignment", "file_redirect", "comment"}:
            continue
        raw = (child.text or b"").decode()
        try:
            parts = shlex.split(raw)
        except ValueError:
            parts = []
        words.append(parts[0] if len(parts) == 1 else "$unknown")
    return _unwrapped(words)


def _unwrapped(words: list[str]) -> list[str]:
    """Drop `sudo`, `env` and similar wrappers with their options."""
    while words and (name := PurePosixPath(words[0]).name) in _PREFIXES:
        words = words[1:]
        value_flags = _WRAPPER_VALUE_FLAGS.get(name, frozenset())
        while words and (
            words[0].startswith("-") or (name == "env" and "=" in words[0])
        ):
            words = words[2:] if words[0] in value_flags else words[1:]
    return words


def _options(words: list[str]) -> list[str]:
    """Stop at the executable, including when it is followed by collector flags."""
    options = []
    pending = iter(words)
    for word in pending:
        if word.startswith("--unit="):
            continue
        if "$" in word or "`" in word:
            options.append("$unknown")
            break
        if not word.startswith("-") or word == "--":
            break
        if word in _VALUE_FLAGS:
            word = f"{word}={next(pending, '')}"
        options.append(word)
    return options


def _collection(options: list[str]) -> str:
    """Resolve only unambiguous lifetime requests."""
    modes = {
        item.split("=", 2)[-1]
        for item in options
        if item.startswith((
            "-p=CollectMode=",
            "--property=CollectMode=",
            "-pCollectMode=",
        ))
    }
    if "$unknown" in options or len(modes) > 1:
        return "unknown"
    if modes:
        return "automatic" if modes == {"inactive-or-failed"} else "manual"
    return "automatic" if {"-G", "--collect"}.intersection(options) else "manual"


def _masked(node: Node) -> bool:
    """Detect a pipeline or fallback that can replace the command's status."""
    parent = node.parent
    if parent is not None and parent.type == "redirected_statement":
        parent = parent.parent
    if parent is None:
        return False
    if parent.type == "pipeline":
        previous = parent.prev_named_sibling
        return previous is None or previous.text != b"set -o pipefail"
    return parent.type == "list" and b"||" in (parent.text or b"")


def shell_scopes(
    text: str, path: str, line: int, *, script: bool = False
) -> cabc.Iterator[Scope]:
    """Yield scope facts and bind approved evidence to a whole script only."""
    source = text.encode()
    root = Parser(BASH).parse(source).root_node
    digest = hashlib.sha256(source).hexdigest() if script else ""
    if root.has_error and "systemd-run" in text:
        yield Scope(
            path=path,
            line=line,
            digest="",
            collection="unknown",
            masked=False,
            wait=False,
        )
        return
    for node in _commands(root):
        words = _arguments(node)
        if not words or PurePosixPath(words[0]).name != "systemd-run":
            continue
        flags = _options(words[1:])
        if "--scope" not in flags and "$unknown" not in flags:
            continue
        yield Scope(
            path=path,
            line=line + node.start_point.row,
            digest=digest,
            collection=_collection(flags),
            masked=_masked(node),
            wait="--wait" in flags,
        )
