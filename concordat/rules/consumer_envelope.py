"""Build the facts for the `rust-consumer-compatibility` rule (FC-001).

A publicly distributed Rust library says so in its own manifest, in
`[package.metadata.df12.consumer]`, which also tells the consumer check what to
build. This builder reads that table beside `publish` and `rust-version` for
every package of every governed Cargo surface, walking the workspace members
itself so that a `.concordat` need not list them. It reads files only and never
runs Cargo.
"""

from __future__ import annotations

import typing as typ

from .consumer_exceptions import ConsumerException, declared_exceptions
from .consumer_features import FeatureFacts, feature_facts
from .documentation_rust import RUST_PRUNED_DIRECTORIES
from .fs_probe import probe_file
from .markdown_envelope import resolved_root
from .nested_cargo import origin_slug
from .rust_surfaces import resolve_rust_surfaces
from .test_environment_members import member_directories
from .test_environment_types import CARGO_MANIFEST, Reader, table

if typ.TYPE_CHECKING:
    import datetime as dt
    import pathlib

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
        "is_library": "lib" in manifest
        or probe_file(directory / "src" / "lib.rs").present,
        "publish": _publish_state(_inherited(package, shared, "publish")),
        "has_table": isinstance(consumer, dict),
        "rust_version": version if isinstance(version, str) else None,
        "features": feature_facts(
            manifest, table(consumer) if isinstance(consumer, dict) else None
        ),
    }


def _surface_crates(
    root: pathlib.Path,
    surface_path: str,
    manifest: dict[str, object],
    unreadable: list[str],
) -> list[ConsumerCrate]:
    """Return the facts for a surface's own package and its workspace members."""
    directory = (root / surface_path).parent
    reader = Reader(checkout=directory, root=root)
    shared = table(table(manifest.get("workspace")).get("package"))
    members = member_directories(reader, manifest)
    if "package" in manifest and directory not in members:
        members.append(directory)
    crates = []
    for member in members:
        # A vendored or sample crate is not one the repository publishes.
        if RUST_PRUNED_DIRECTORIES.intersection(member.relative_to(root).parts):
            continue
        found = reader.toml(member / CARGO_MANIFEST)
        if found is not None and "package" in found:
            crates.append(_crate(reader, member, found, shared))
    unreadable.extend(reader.unreadable)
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
    # Workspaces first, so a member that is also declared as a surface keeps
    # the values it inherits.
    for surface in sorted(surfaces, key=lambda s: "workspace" not in s["parsed"]):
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
