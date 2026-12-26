"""Build the facts for the `rust-consumer-compatibility` rule (FC-001).

A publicly distributed Rust library says so in its own manifest, in
`[package.metadata.df12.consumer]`, which also tells the consumer check what to
build. This builder reads that table beside `publish` and `rust-version` for
every package of every governed Cargo surface, walking the workspace members
itself so that a `.concordat` need not list them. It reads files only and never
runs Cargo.
"""

from __future__ import annotations

import glob
import os
import pathlib
import typing as typ

from .consumer_exceptions import ConsumerException, declared_exceptions
from .consumer_features import FeatureFacts, feature_facts
from .documentation_rust import RUST_PRUNED_DIRECTORIES
from .fs_probe import probe_file
from .markdown_envelope import resolved_root
from .nested_cargo import origin_slug
from .rust_surfaces import resolve_rust_surfaces
from .test_environment_members import member_directories
from .test_environment_types import CARGO_MANIFEST, Reader, strings, table

if typ.TYPE_CHECKING:
    import datetime as dt

ENVELOPE_SCHEMA_VERSION: typ.Final = 1
ENVELOPE_KIND: typ.Final = "policy-input/rust-consumer-compatibility"


class ConsumerCrate(typ.TypedDict):
    """What one package's manifest says about being consumed."""

    path: str
    name: str
    is_library: bool
    publish: str
    has_table: bool
    rust_version: str | None
    features: FeatureFacts


class ConsumerEnvelope(typ.TypedDict):
    """The evidence evaluated by the `rust-consumer-compatibility` rule."""

    schema_version: int
    kind: str
    repository: dict[str, str | None]
    evaluated_on: str
    crates: list[ConsumerCrate]
    exceptions: list[ConsumerException]
    unreadable: list[str]


def _inherited(
    package: dict[str, object], shared: dict[str, object], key: str
) -> object:
    """Return *key*, following `key.workspace = true` to the workspace's value."""
    value = package.get(key)
    if isinstance(value, dict) and value.get("workspace") is True:
        return shared.get(key)
    return value


def _publish_state(value: object) -> str:
    """Return `never`, `registry` (a named registry list) or `unset`."""
    if value is False or value == []:
        return "never"
    return "registry" if isinstance(value, list) else "unset"


def _is_library(
    reader: Reader, directory: pathlib.Path, manifest: dict[str, object]
) -> bool:
    """Return whether Cargo builds a library target for the package.

    A `src/lib.rs` that cannot be inspected is recorded as unreadable, because
    it is neither present nor absent.

    Returns
    -------
    bool
        True for a `[lib]` table, or a `src/lib.rs` that Cargo discovers.
    """
    if "lib" in manifest:
        return True
    if table(manifest.get("package")).get("autolib") is False:
        return False
    source = directory / "src" / "lib.rs"
    probe = probe_file(source)
    if probe.read_error:
        reader.unreadable.append(f"{reader.relative(source)}: {probe.read_error}")
    return probe.present


def _crate(
    reader: Reader,
    directory: pathlib.Path,
    manifest: dict[str, object],
    shared: dict[str, object],
) -> ConsumerCrate:
    """Return the facts for one package manifest."""
    package = table(manifest.get("package"))
    metadata = table(table(package.get("metadata")).get("df12"))
    consumer = metadata.get("consumer")
    version = _inherited(package, shared, "rust-version")
    name = package.get("name")
    path = directory / CARGO_MANIFEST
    return {
        "path": path.relative_to(reader.root).as_posix(),
        "name": name if isinstance(name, str) else "",
        "is_library": _is_library(reader, directory, manifest),
        "publish": _publish_state(_inherited(package, shared, "publish")),
        "has_table": isinstance(consumer, dict),
        "rust_version": version if isinstance(version, str) else None,
        "features": feature_facts(
            manifest, table(consumer) if isinstance(consumer, dict) else None
        ),
    }


def _is_pruned(path: pathlib.Path, root: pathlib.Path) -> bool:
    """Return whether *path* is in a vendored or sample tree, which is not judged."""
    # Folded lexically: `vendor/../crates/one` is not in `vendor`.
    folded = pathlib.Path(os.path.normpath(path))
    return folded.is_relative_to(root) and bool(
        RUST_PRUNED_DIRECTORIES.intersection(folded.relative_to(root).parts)
    )


def _workspace_package(
    reader: Reader, member: pathlib.Path, manifest: dict[str, object]
) -> dict[str, object]:
    """Return `[workspace.package]` of the workspace that owns *member*.

    Cargo takes `package.workspace` when the member names it, and otherwise the
    nearest ancestor manifest with a `[workspace]` table. The workspace need not
    be a governed surface itself.

    Returns
    -------
    dict[str, object]
        The shared package keys, empty when no workspace owns the member.
    """
    pointer = table(manifest.get("package")).get("workspace")
    candidates = (
        [pathlib.Path(os.path.normpath(member / pointer))]
        if isinstance(pointer, str)
        else [member, *member.parents]
    )
    for directory in candidates:
        if not directory.is_relative_to(reader.root):
            break
        found = reader.toml(directory / CARGO_MANIFEST)
        if found is not None and "workspace" in found:
            return table(table(found["workspace"]).get("package"))
    return {}


def _from_root(discovery: Reader) -> list[str]:
    """Return a reader's refusals with paths measured from the repository root."""
    refusals = []
    for entry in discovery.unreadable:
        name, separator, reason = entry.partition(": ")
        relative = (discovery.checkout / name).relative_to(discovery.root)
        refusals.append(f"{relative.as_posix()}{separator}{reason}")
    return refusals


def _member_path(reader: Reader, name: str) -> pathlib.Path:
    """Return the directory a workspace entry names, with `..` folded away."""
    return pathlib.Path(os.path.normpath(reader.checkout / name))


def _excluded_paths(reader: Reader, workspace: dict[str, object]) -> set[pathlib.Path]:
    """Return what `exclude` matches, expanded as member discovery expands it."""
    return {
        _member_path(reader, name)
        for pattern in strings(workspace.get("exclude"))
        for name in glob.glob(pattern, root_dir=reader.checkout, recursive=True)  # ruff: ignore[glob] - Path.glob rejects "."
    }


def _missing_members(reader: Reader, manifest: dict[str, object]) -> list[str]:
    """Return a refusal for each member listed by name that has no manifest.

    Globs are left alone: they select only what is there.

    Returns
    -------
    list[str]
        One entry, from the repository root, for each missing manifest.
    """
    workspace = table(manifest.get("workspace"))
    listed = {
        _member_path(reader, name)
        for name in strings(workspace.get("members"))
        if not any(character in name for character in "*?[")
    }
    return [
        f"{(path / CARGO_MANIFEST).relative_to(reader.root).as_posix()}:"
        " a listed workspace member has no manifest"
        for path in sorted(listed - _excluded_paths(reader, workspace))
        if path.is_relative_to(reader.root)
        and not reader.skip(path)
        and not probe_file(path / CARGO_MANIFEST).present
    ]


def _surface_crates(
    root: pathlib.Path,
    surface_path: str,
    manifest: dict[str, object],
    unreadable: list[str],
) -> list[ConsumerCrate]:
    """Return the facts for a surface's own package and its workspace members."""
    directory = (root / surface_path).parent
    discovery = Reader(
        checkout=directory, root=root, skip=lambda path: _is_pruned(path, root)
    )
    members = member_directories(discovery, manifest)
    if "package" in manifest and directory not in members:
        members.append(directory)
    reader = Reader(checkout=root, root=root)
    crates = []
    for member in members:
        if _is_pruned(member, root):
            continue
        found = reader.toml(member / CARGO_MANIFEST)
        if found is not None and "package" in found:
            shared = _workspace_package(reader, member, found)
            crates.append(_crate(reader, member, found, shared))
    unreadable.extend(_from_root(discovery) + reader.unreadable)
    unreadable.extend(_missing_members(discovery, manifest))
    return crates


def build_consumer_envelope(
    checkout: pathlib.Path, *, today: dt.date
) -> ConsumerEnvelope:
    """Assemble the consumer-compatibility evidence for one checkout.

    Parameters
    ----------
    checkout:
        The repository checkout to describe.
    today:
        The date an exception's review date is compared with. The builder never
        reads a clock.

    Returns
    -------
    ConsumerEnvelope
        The facts the policy judges. An unreadable member manifest is listed,
        so that the policy answers indeterminate.
    """
    root = resolved_root(checkout)
    unreadable: list[str] = []
    crates: dict[str, ConsumerCrate] = {}
    surfaces = resolve_rust_surfaces(checkout).surfaces
    for surface in surfaces:
        manifest = surface["parsed"]
        for crate in _surface_crates(root, surface["path"], manifest, unreadable):
            crates.setdefault(crate["path"], crate)
    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "kind": ENVELOPE_KIND,
        "repository": {"path": ".", "name": origin_slug(checkout)},
        "evaluated_on": today.isoformat(),
        "crates": [crates[path] for path in sorted(crates)],
        "exceptions": declared_exceptions(checkout),
        "unreadable": sorted(set(unreadable)),
    }
