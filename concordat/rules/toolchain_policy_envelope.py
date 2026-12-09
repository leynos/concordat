"""Build the Rust toolchain facts for the toolchain-policy rule.

The policy (RT-022 to RT-028) judges several things about a repository's Rust
toolchain, and no single file holds them all: the pin lives in
`rust-toolchain.toml`, the minimum supported Rust version (MSRV) in the Cargo
manifests, the means of moving the pin in `.github/dependabot.yml`, and the
evidence that CI exercises either in the workflows and the root Makefile. The
envelope gathers each as a small fact so the policy stays a comparison rather
than a parser.

Three decisions are made here rather than in the policy, because Rego has no
good way to make them:

* "today" is an input. The nightly-age clause needs a clock, and a policy that
  reads the clock cannot be tested. The caller supplies the date; the command
  boundary (`packages.py`) supplies the UTC date.
* workflow files are walked as data, not searched as text. A toolchain named
  in a comment or a step's display name must not count as CI using it.
* the governed packages come from the shared Rust surface resolver, so a
  workspace's members are judged only where `.concordat` declares them, as for
  every other Rust rule package. A virtual root with no declared members has no
  package of its own to judge.

A document that cannot be decoded stays a fact with its reason, so the policy
reports it as indeterminate rather than as a clean absence.
"""

from __future__ import annotations

import typing as typ

from .dependabot_envelope import build_dependabot_envelope
from .envelope import DEFAULT_EXCEPTION_DOCUMENTS
from .exception_docs import DocumentScan, find_exception_sections
from .fs_probe import probe_file
from .makefile_facts import MakefileInspector, inspect_makefile
from .rust_surfaces import resolve_rust_surfaces
from .toolchain import (
    CHANNEL_VERSION,
    TOOLCHAIN_FILENAME,
    ToolchainFacts,
    inspect_toolchain,
)
from .toolchain_ci_facts import CiFacts, ci_facts, minor_of
from .toolchain_literal_facts import ToolchainLiteralFacts, toolchain_literal_facts

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import datetime as dt
    import pathlib

    from .codescene_coverage_envelope import Repository
    from .rust_surfaces import CargoSurface

ENVELOPE_SCHEMA_VERSION: typ.Final = 1
ENVELOPE_KIND: typ.Final = "policy-input/rust-toolchain-policy"
DEFAULT_EXCEPTION_KEYWORD: typ.Final = "Toolchain policy"
ROOT_DIRECTORY: typ.Final = "/"


class CrateFacts(typ.TypedDict):
    """Store what the policy needs to know about one Cargo package.

    Attributes
    ----------
    path:
        The manifest's path relative to the checkout, in POSIX form.
    name:
        The package name, or None when the manifest names none.
    is_publishable:
        True unless the manifest sets `publish = false` or an empty registry
        list. Cargo's default is publishable, so absence means yes.
    has_lib:
        True when the package builds a library: a `[lib]` table or a
        `src/lib.rs` beside the manifest.
    lib_read_error:
        Why `src/lib.rs` could not be examined (an occupied path, a dangling
        link, a refusal), or None. Never read as the library's absence: the
        policy reports the crate as indeterminate instead.
    rust_version:
        The package's own `rust-version`, or None.
    inherits_workspace:
        True when the package writes `rust-version.workspace = true`.
    """

    path: str
    name: str | None
    is_publishable: bool
    has_lib: bool
    lib_read_error: str | None
    rust_version: str | None
    inherits_workspace: bool


class DependabotFacts(typ.TypedDict):
    """Store the `rust-toolchain` entries of the Dependabot configuration.

    Attributes
    ----------
    present:
        True when the repository has a Dependabot configuration at all.
    error:
        Why the configuration could not be decoded, or None.
    entries:
        Each `rust-toolchain` update entry as its directories, normalised to
        `/`-rooted form, and its schedule interval.
    """

    present: bool
    error: str | None
    entries: list[DependabotEntry]


class DependabotEntry(typ.TypedDict):
    """One `rust-toolchain` update entry."""

    directories: list[str]
    interval: str | None


class ToolchainPolicyEnvelope(typ.TypedDict):
    """Store the evidence evaluated by the toolchain-policy rule.

    Attributes
    ----------
    schema_version:
        The envelope's schema version, which the policy checks.
    kind:
        The policy-input identifier, which the policy checks.
    repository:
        The audited checkout's identity.
    applicable:
        True when the checkout has governed Rust surfaces. A repository with
        none is outside the rule.
    evaluated_on:
        The ISO date the nightly-age clause measures against.
    toolchain:
        The pinned channel facts, or None when there is no pin.
    pin_minor:
        The `major.minor` of a numeric pin, or None.
    workspace_rust_version:
        The workspace's shared `rust-version`, or None.
    crates:
        Every governed surface that has a `[package]` table. Workspace
        members are included only where `.concordat` declares them.
    dependabot:
        The `rust-toolchain` update entries.
    ci:
        The toolchains the workflows name.
    literals:
        The dated nightlies the workflows and root Makefile select. RT-028
        judges whether one of them restates the pin's date.
    exceptions:
        Recorded toolchain-policy exception sections, by document.
    """

    schema_version: int
    kind: str
    repository: Repository
    applicable: bool
    evaluated_on: str
    toolchain: ToolchainFacts | None
    pin_minor: str | None
    workspace_rust_version: str | None
    crates: list[CrateFacts]
    dependabot: DependabotFacts
    ci: CiFacts
    literals: ToolchainLiteralFacts
    exceptions: list[DocumentScan]


def _is_package_publishable(
    package: dict[str, object], workspace_publish: object
) -> bool:
    """Return whether Cargo would let this package be published.

    `publish.workspace = true` inherits the workspace's value, as
    `rust-version.workspace = true` does.

    Returns
    -------
    bool
        False for `publish = false`, an empty registry list, or an inherited
        one of those; True otherwise.
    """
    publish = package.get("publish", True)
    if isinstance(publish, dict) and publish.get("workspace") is True:
        publish = workspace_publish
    return publish is not False and publish != []


def _rust_version(package: dict[str, object]) -> tuple[str | None, bool]:
    """Return a package's own `rust-version` and whether it inherits one."""
    value = package.get("rust-version")
    if isinstance(value, str):
        return value, False
    inherits = isinstance(value, dict) and value.get("workspace") is True
    return None, inherits


def _crate_facts(
    checkout: pathlib.Path, surface: CargoSurface, workspace_publish: object
) -> CrateFacts | None:
    """Return the package facts for one manifest, or None for a virtual root."""
    parsed = surface["parsed"]
    package = parsed.get("package")
    if not isinstance(package, dict):
        return None
    typed = typ.cast("dict[str, object]", package)
    rust_version, inherits = _rust_version(typed)
    manifest_dir = (checkout / surface["path"]).parent
    lib_probe = probe_file(manifest_dir / "src" / "lib.rs")
    has_lib = "lib" in parsed or lib_probe.present
    lib_read_error = None if "lib" in parsed else lib_probe.read_error
    name = typed.get("name")
    return {
        "path": surface["path"],
        "name": name if isinstance(name, str) else None,
        "is_publishable": _is_package_publishable(typed, workspace_publish),
        "has_lib": has_lib,
        "lib_read_error": lib_read_error,
        "rust_version": rust_version,
        "inherits_workspace": inherits,
    }


def _workspace_package(surface: CargoSurface) -> dict[str, object]:
    """Return a manifest's `[workspace.package]` table, or an empty one."""
    workspace = surface["parsed"].get("workspace")
    package = workspace.get("package") if isinstance(workspace, dict) else None
    return typ.cast("dict[str, object]", package) if isinstance(package, dict) else {}


def _workspace_package_value(
    surfaces: cabc.Iterable[CargoSurface], key: str, *, default: object
) -> object:
    """Return the first `[workspace.package]` *key* among *surfaces*, or *default*."""
    shared = (_workspace_package(surface) for surface in surfaces)
    return next((package[key] for package in shared if key in package), default)


def _workspace_rust_version(surfaces: cabc.Iterable[CargoSurface]) -> str | None:
    """Return the shared `[workspace.package] rust-version`, or None."""
    value = _workspace_package_value(surfaces, "rust-version", default=None)
    return value if isinstance(value, str) else None


def _pin_facts(
    checkout: pathlib.Path, surfaces: cabc.Iterable[CargoSurface]
) -> ToolchainFacts | None:
    """Return the root pin, or else the pin beside a governed surface.

    A repository whose Rust code lives in a subdirectory (a Python project with
    a `rust/` workspace) pins the toolchain there, and rustup reads that file
    for every build run from the surface. The root pin wins when it exists.

    Returns
    -------
    ToolchainFacts | None
        The pin facts, or ``None`` when neither the root nor a surface has one.
    """
    root = inspect_toolchain(checkout)
    if root is not None:
        return root
    directories = sorted({
        (checkout / surface["path"]).parent
        for surface in surfaces
        if (checkout / surface["path"]).parent != checkout
    })
    for directory in directories:
        beside = inspect_toolchain(directory)
        if beside is not None:
            relative = (directory / TOOLCHAIN_FILENAME).relative_to(checkout)
            return {**beside, "path": relative.as_posix()}
    return None


def _normalise_directory(directory: str) -> str:
    """Return a Dependabot directory in `/`-rooted form without a trailing slash."""
    stripped = directory.strip("/")
    return f"/{stripped}" if stripped else ROOT_DIRECTORY


def _dependabot_facts(checkout: pathlib.Path) -> DependabotFacts:
    """Return the `rust-toolchain` entries of the Dependabot configuration."""
    config = build_dependabot_envelope(checkout)["config"]
    if config is None:
        return {"present": False, "error": None, "entries": []}
    if config["error"] is not None:
        return {"present": True, "error": config["error"], "entries": []}
    parsed = config["parsed"]
    updates = parsed.get("updates") if isinstance(parsed, dict) else None
    entries: list[DependabotEntry] = []
    for entry in updates if isinstance(updates, list) else []:
        if not isinstance(entry, dict) or entry.get("package-ecosystem") != (
            "rust-toolchain"
        ):
            continue
        listed = entry.get("directories")
        directories = (
            listed if isinstance(listed, list) else [entry.get("directory", "/")]
        )
        schedule = entry.get("schedule")
        interval = schedule.get("interval") if isinstance(schedule, dict) else None
        entries.append({
            "directories": [_normalise_directory(str(d)) for d in directories],
            "interval": interval if isinstance(interval, str) else None,
        })
    return {"present": True, "error": None, "entries": entries}


def _exception_documents(parameters: cabc.Mapping[str, object]) -> list[str]:
    """Return the documents to scan for a recorded exception."""
    declared = parameters.get("exception_documents")
    if isinstance(declared, list):
        return [
            item for item in typ.cast("list[object]", declared) if isinstance(item, str)
        ]
    return list(DEFAULT_EXCEPTION_DOCUMENTS)


def _exception_keyword(parameters: cabc.Mapping[str, object]) -> str:
    """Return the word an exception heading has to contain."""
    declared = parameters.get("exception_keyword")
    return declared if isinstance(declared, str) else DEFAULT_EXCEPTION_KEYWORD


def build_toolchain_policy_envelope(
    checkout: pathlib.Path,
    parameters: cabc.Mapping[str, object] | None = None,
    *,
    today: dt.date,
    inspect: MakefileInspector = inspect_makefile,
) -> ToolchainPolicyEnvelope:
    """Assemble the toolchain-policy input for one local checkout.

    Parameters
    ----------
    checkout:
        Path to the local checkout to audit.
    parameters:
        The rule manifest's parameter defaults. Only the exception-document
        list and keyword are read here; `window_days` and the other tunables
        are policy decisions and reach Conftest through `data.parameters`.
    today:
        The date the nightly-age clause measures against. Required: the
        builder never reads a clock, so the command boundary supplies the
        current UTC date and tests pass a fixed one.
    inspect:
        Reads the root Makefile's facts. The default is the pure query; the
        command boundary injects an observing one.

    Returns
    -------
    ToolchainPolicyEnvelope
        The policy input document assembled from the checkout.
    """
    resolved = parameters if parameters is not None else {}
    resolution = resolve_rust_surfaces(checkout)
    toolchain = _pin_facts(checkout, resolution.surfaces)
    workspace_publish = _workspace_package_value(
        resolution.surfaces, "publish", default=True
    )
    crates = [
        facts
        for surface in resolution.surfaces
        if (facts := _crate_facts(checkout, surface, workspace_publish)) is not None
    ]
    channel = toolchain["channel"] if toolchain is not None else None
    is_version = toolchain is not None and toolchain["channel_kind"] == CHANNEL_VERSION
    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "kind": ENVELOPE_KIND,
        "repository": {"path": str(checkout), "name": None},
        "applicable": bool(resolution.surfaces),
        "evaluated_on": today.isoformat(),
        "toolchain": toolchain,
        "pin_minor": minor_of(channel) if is_version and channel is not None else None,
        "workspace_rust_version": _workspace_rust_version(resolution.surfaces),
        "crates": crates,
        "dependabot": _dependabot_facts(checkout),
        "ci": ci_facts(checkout),
        "literals": toolchain_literal_facts(checkout, toolchain, inspect=inspect),
        "exceptions": find_exception_sections(
            checkout,
            _exception_documents(resolved),
            _exception_keyword(resolved),
        ),
    }
