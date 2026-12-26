"""Collect the dependency declarations of every governed Cargo manifest.

The envelope builder reports what a repository declares, not what it should
declare. This module produces the Cargo declaration facts for the
dependency-family rule: every edge of each governed manifest, including
workspace-inherited, target-specific, optional and renamed edges, plus the
workspace members read through a governed root. Python projects are collected
by `dependency_family_python`.

The facts stay evidence: each declaration records its manifest path, section,
target and feature context, the published package identity, the declared range
and the exact locked identity, or the reason the identity is unknown.
"""

from __future__ import annotations

import pathlib
import posixpath
import typing as typ
from urllib.parse import quote

from concordat.errors import OperationalRuleError

from .dependency_family_coverage import (
    CoverageContext,
    Target,
    coverage,
    directories_of,
    mapping,
)
from .dependency_family_discovery import (
    ProblemQuery,
    cargo_tables,
    inherited_workspace,
    loose_manifest,
    nested_files,
    published_name,
    ungoverned_problems,
)
from .dependency_family_facts import (
    CollectionContext,
    Declaration,
    Monitoring,
    classify,
    monitoring_coverage,
    no_resolution,
    read_lock,
    representative,
    text,
)
from .dependency_family_features import cargo_features, feature_lanes
from .dependency_family_membership import (
    all_member_manifests,
    cargo_directories,
    membership_by_root,
)
from .dependency_family_resolution import (
    CargoScope,
    Resolution,
    parse_cargo_version,
    resolve_cargo,
)
from .dependency_family_versions import known_floor
from .dependency_family_workspaces import inherited_tables
from .fs_probe import probe_file
from .rust_surfaces import resolve_rust_surfaces

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .dependabot_envelope import ConfigFile

_DEFAULT_SECTIONS: typ.Final = frozenset({"dependencies", "build-dependencies"})


def _cargo_requirement(value: object) -> tuple[str, bool]:
    """Return a Cargo requirement's text and whether it is workspace-inherited."""
    if isinstance(value, str):
        return value, False
    table = mapping(value) or {}
    if table.get("workspace") is True:
        return "", True
    version = table.get("version")
    return (version if isinstance(version, str) else ""), False


def _is_path_only(value: object, inherited: dict[str, object], key: str) -> bool:
    """Return whether a dependency is a local path with no registry version.

    Dependabot never offers an update for a crate that resolves from a path, so
    it cannot drift from its family and is not a declaration to judge. A path
    dependency that also names a `version` is published and stays collected, as
    does one inherited from `[workspace.dependencies]` whose entry has a version.

    Returns
    -------
    bool
        True for a table with `path` and neither `version` nor a versioned
        workspace inheritance.
    """
    table = mapping(value) or {}
    if table.get("workspace") is True:
        table = mapping(inherited.get(key)) or {}
    return "path" in table and not isinstance(table.get("version"), str)


def _cargo_lock(
    checkout: pathlib.Path,
    manifest: str,
    parsed: dict[str, object],
    membership: dict[pathlib.PurePosixPath, set[pathlib.Path]],
) -> tuple[pathlib.Path | None, str | None]:
    """Return the `Cargo.lock` that governs *manifest*.

    Cargo uses the lock of the workspace the manifest belongs to: the root its
    `package.workspace` names, else the nearest ancestor workspace whose
    membership, explicit or implicit, includes it. A manifest in neither is a
    package in its own right, governed only by the lock in its own directory.
    A stale lock between a member and its workspace root is not the member's
    lock.

    A named workspace is refused when it resolves outside the checkout. The
    lexical `..` check alone is not enough: a symbolic link inside the checkout
    can name an outside directory, and reading that directory's lock would make
    another repository's versions part of this repository's facts.

    Returns
    -------
    tuple[pathlib.Path | None, str | None]
        The governing lock's path, which may not exist, or None and the reason
        the lock cannot be named.
    """
    parent = pathlib.PurePosixPath(manifest).parent
    named = (mapping(parsed.get("package")) or {}).get("workspace")
    if isinstance(named, str):
        directory = pathlib.PurePosixPath(posixpath.normpath(str(parent / named)))
        if directory.is_absolute() or ".." in directory.parts:
            # A named workspace outside the checkout is not a fallback: the
            # manifest belongs to it, so its own lock is not the governing one
            # and reading it would judge the manifest against the wrong graph.
            return None, (
                f"package.workspace names {directory.as_posix()}, "
                "which is outside the checkout"
            )
        root = checkout / directory
        if not root.resolve().is_relative_to(checkout.resolve()):
            return None, (
                f"{directory.as_posix()} is named by package.workspace "
                "but resolves outside the checkout"
            )
        return root / "Cargo.lock", None
    directories = cargo_directories(checkout, manifest, membership)
    owner = directories[1] if len(directories) > 1 else directories[0]
    return checkout / (owner.strip("/") or ".") / "Cargo.lock", None


def _loose_documents(
    checkout: pathlib.Path, problems: list[str]
) -> dict[pathlib.PurePosixPath, dict[str, object]]:
    """Return every nested Cargo manifest that decodes, by relative path."""
    documents: dict[pathlib.PurePosixPath, dict[str, object]] = {}
    for nested in nested_files(checkout, "Cargo.toml", problems):
        relative = pathlib.PurePosixPath(nested.relative_to(checkout).as_posix())
        document, error = loose_manifest(nested)
        if error is None:
            documents[relative] = document
    return documents


def _root_document(
    checkout: pathlib.Path,
) -> tuple[pathlib.PurePosixPath, dict[str, object]] | None:
    """Return the checkout root's decoded manifest, when it has one."""
    root = checkout / "Cargo.toml"
    if not probe_file(root).present:
        return None
    document, error = loose_manifest(root)
    if error is not None:
        return None
    return pathlib.PurePosixPath("Cargo.toml"), document


def _surface_documents(
    surfaces: list[dict[str, object]],
) -> dict[pathlib.PurePosixPath, dict[str, object]]:
    """Return each governed surface's decoded document, by relative path."""
    found: dict[pathlib.PurePosixPath, dict[str, object]] = {}
    for surface in surfaces:
        document = mapping(surface.get("parsed"))
        if document is not None:
            path = pathlib.PurePosixPath(str(surface["path"]))
            found[path] = document
    return found


def _workspace_documents(
    checkout: pathlib.Path,
    surfaces: list[dict[str, object]],
    problems: list[str],
) -> dict[pathlib.PurePosixPath, dict[str, object]]:
    """Return every Cargo manifest a workspace lookup may have to walk.

    Governed surfaces use the resolver's decoded document. Every other
    manifest, including a workspace root outside the declared surfaces, is
    read loosely: only a `[workspace.dependencies]` table is needed from it.

    Returns
    -------
    dict[pathlib.PurePosixPath, dict[str, object]]
        Each manifest's decoded document, by checkout-relative path.
    """
    documents = _loose_documents(checkout, problems)
    root = pathlib.PurePosixPath("Cargo.toml")
    if root not in documents and (loaded := _root_document(checkout)) is not None:
        documents[loaded[0]] = loaded[1]
    documents.update(_surface_documents(surfaces))
    return documents


class DeclarationScope(typ.NamedTuple):
    """The relationship members and deliberate exclusions a declaration reads."""

    members: cabc.Collection[str]
    unmonitored: cabc.Collection[str]


def _resolve_surfaces(
    checkout: pathlib.Path, problems: list[str]
) -> tuple[list[dict[str, object]], bool] | None:
    """Return the resolver's Cargo surfaces and whether they were declared."""
    try:
        resolution = resolve_rust_surfaces(checkout)
    except OperationalRuleError as error:
        detail = str(error).replace(str(checkout), ".")
        problems.append(f"the Rust surfaces could not be resolved: {detail}")
        return None
    return [dict(surface) for surface in resolution.surfaces], resolution.declared


def _root_must_be_named(
    checkout: pathlib.Path, governed: set[str], listed: list[pathlib.Path]
) -> bool:
    """Return whether the checkout root manifest must join the candidate scan."""
    root = checkout / "Cargo.toml"
    if "Cargo.toml" in governed or root in listed:
        return False
    return probe_file(root).present


def _ungoverned_candidates(
    checkout: pathlib.Path,
    governed: set[str],
    listed: list[pathlib.Path],
    problems: list[str],
) -> list[pathlib.Path]:
    """Return the manifests no declared surface and no workspace claims."""
    candidates = nested_files(checkout, "Cargo.toml", problems)
    # `nested_files` excludes the checkout root, so a declaration that governs
    # only a subdirectory would otherwise leave a root manifest unread: it too
    # must be named when it declares a package a relationship names.
    if _root_must_be_named(checkout, governed, listed):
        candidates.append(checkout / "Cargo.toml")
    return [
        manifest
        for manifest in candidates
        if manifest.relative_to(checkout).as_posix() not in governed
        and manifest not in listed
    ]


def _cargo_surfaces(
    checkout: pathlib.Path,
    problems: list[str],
    scope: DeclarationScope,
) -> tuple[list[dict[str, object]], dict[pathlib.PurePosixPath, dict[str, object]]]:
    """Return the governed Cargo surfaces and their workspace documents.

    Every nested manifest is scanned. One that declares a package a recorded
    relationship names, and that no declared surface governs, is a problem
    even when the surface list is explicit: an explicit list that omits a
    consuming crate would otherwise hide the family it consumes.

    Returns
    -------
    tuple[list[dict[str, object]], dict[pathlib.PurePosixPath, dict[str, object]]]
        The governed surfaces and the documents a workspace lookup needs.
    """
    resolved = _resolve_surfaces(checkout, problems)
    if resolved is None:
        return [], {}
    surfaces, _declared = resolved
    documents = _workspace_documents(checkout, surfaces, problems)
    listed = all_member_manifests(checkout, surfaces, documents)
    governed = {str(surface["path"]) for surface in surfaces}
    ungoverned = _ungoverned_candidates(checkout, governed, listed, problems)
    governed_table = inherited_workspace(pathlib.PurePosixPath("Cargo.toml"), documents)
    problems.extend(
        ungoverned_problems(
            checkout,
            ungoverned,
            ProblemQuery(scope.members, governed_table, scope.unmonitored, documents),
        )
    )
    members = _member_surfaces(checkout, listed, documents, problems)
    return surfaces + members, documents


def _member_surfaces(
    checkout: pathlib.Path,
    listed: list[pathlib.Path],
    documents: dict[pathlib.PurePosixPath, dict[str, object]],
    problems: list[str],
) -> list[dict[str, object]]:
    """Return the readable workspace members as surfaces for dependency facts.

    A member's own dependencies are the repository's declarations even though
    Dependabot updates them through the workspace root, so they count towards
    whether a relationship is declared. A member that cannot be decoded is a
    problem, never an empty set of edges. The dicts stay in this module: they
    are not handed to another rule, which would judge a member as a project
    root.

    Returns
    -------
    list[dict[str, object]]
        One surface-shaped dict per member that decoded.
    """
    surfaces: list[dict[str, object]] = []
    for manifest in listed:
        relative = manifest.relative_to(checkout).as_posix()
        document = documents.get(pathlib.PurePosixPath(relative))
        if document is None:
            document, error = loose_manifest(manifest)
            if error is not None:
                problems.append(
                    f"{relative} is a member of a governed Cargo workspace and "
                    f"cannot be read: {error}"
                )
                continue
        documents[pathlib.PurePosixPath(relative)] = document
        surfaces.append({
            "path": relative,
            "role": "workspace-member",
            "parsed": document,
        })
    return surfaces


def cargo_declarations(
    collection: CollectionContext,
    scope: DeclarationScope,
) -> tuple[list[Declaration], list[Monitoring]]:
    """Return every dependency edge and monitoring fact of the Cargo surfaces."""
    checkout, config, branch, problems = collection
    surfaces, documents = _cargo_surfaces(checkout, problems, scope)
    # Membership feeds both the lock a manifest resolves against and the
    # Dependabot entry that covers it, so it is resolved once for the run.
    membership = membership_by_root(checkout, documents)
    # The workspace reader resolves inheritance against the nearest workspace,
    # honouring `package.workspace`, and refuses a root it cannot reach safely.
    inherited_by_path = inherited_tables(checkout, surfaces, problems)
    context = SurfaceContext(
        checkout, config, branch, membership, scope.members, problems
    )
    declarations: list[Declaration] = []
    monitoring: list[Monitoring] = []
    for surface in sorted(surfaces, key=lambda item: str(item["path"])):
        manifest = str(surface["path"])
        parsed = mapping(surface.get("parsed"))
        if parsed is None:
            problems.append(f"{manifest} could not be parsed")
            continue
        inherited = inherited_by_path.get(manifest, {})
        # A workspace member is monitored through its workspace root's entry,
        # which the root surface already contributes, so only a surface that
        # Dependabot can update in its own right carries a monitoring fact.
        if surface.get("role") != "workspace-member":
            covered, reason = monitoring_coverage(
                CoverageContext(config, branch),
                cargo_directories(checkout, manifest, membership),
                native="cargo",
            )
            monitoring.append({
                "manifest": manifest,
                "directory": directories_of(manifest)[0],
                "native": "cargo",
                "covered": covered,
                "duplicate": False,
                "reason": reason,
            })
        declarations.extend(
            _surface_declarations(context, (manifest, parsed), inherited, problems)
        )
    return declarations, monitoring


def _package_requirement(
    key: str, value: object, inherited: dict[str, object]
) -> tuple[str, str, bool]:
    """Return one entry's published package, requirement and inheritance.

    Returns
    -------
    tuple[str, str, bool]
        The published name, the declared or inherited requirement, and whether
        the entry inherits from `[workspace.dependencies]`.
    """
    requirement, workspace = _cargo_requirement(value)
    package = published_name(key, value, inherited)
    if workspace and inherited.get(key) is not None:
        requirement, _ = _cargo_requirement(inherited[key])
    return package, requirement, workspace


def _requirements_by_package(
    manifest: str,
    table_rows: list[tuple[str, str | None, dict[str, object]]],
    inherited: dict[str, object],
    problems: list[str],
) -> dict[tuple[str, str | None], set[str]]:
    """Return every requirement each published package has in one manifest.

    A package may appear in several tables, such as a normal dependency and a
    target-specific or development one, with a different requirement each. The
    set keeps them apart so each declaration resolves against its own range
    rather than borrowing the last one read. The key carries the declared
    source too: two aliases of one package can name different registries.

    Returns
    -------
    dict[tuple[str, str | None], set[str]]
        Each published package and source's distinct declared requirements.
    """
    requirements: dict[tuple[str, str | None], set[str]] = {}
    for _, _, table in table_rows:
        for key, value in table.items():
            if _is_path_only(value, inherited, key):
                continue
            package, requirement, workspace = _package_requirement(
                key, value, inherited
            )
            if workspace and inherited.get(key) is None:
                problems.append(
                    f"{manifest} inherits {key} from its workspace, "
                    "but no ancestor defines it"
                )
            source = _declared_source(value, inherited, key)
            requirements.setdefault((package, source), set()).add(requirement)
    return requirements


def _declared_source(
    value: object, inherited: dict[str, object], key: str
) -> str | None:
    """Return the alternative source a dependency table names, canonicalised.

    Cargo names an alternative source with `git` or `registry`, and its lock
    records one as `git+URL` or `registry+URL`. A git declaration's reference
    is recorded as a query and the resolved commit as a fragment, so the
    declaration's `branch`, `tag` or `rev` is carried here too. A registry name
    is not a URL: the lock's URL comes from the Cargo configuration, which this
    audit does not read, so the name distinguishes declarations without
    narrowing the entries they may resolve to.

    Returns
    -------
    str | None
        `git+URL` with any declared reference as a query, `registry:name`, or
        None when the dependency comes from the default source.
    """
    table = mapping(value) or {}
    if table.get("workspace") is True:
        table = mapping(inherited.get(key)) or table
    git = table.get("git")
    if isinstance(git, str):
        # Cargo records the reference the declaration names as a query on the
        # locked source, percent-encoding it there, so a different branch of
        # one repository stays a different source. The reference is encoded
        # here for the same reason: a raw `#` in a branch name would otherwise
        # read as the start of the commit fragment when the source is parsed.
        reference = "&".join(
            f"{kind}={quote(str(table[kind]), safe='')}"
            for kind in ("branch", "tag", "rev")
            if isinstance(table.get(kind), str)
        )
        return f"git+{git}" + (f"?{reference}" if reference else "")
    registry = table.get("registry")
    return f"registry:{registry}" if isinstance(registry, str) else None


class SurfaceContext(typ.NamedTuple):
    """The checkout, configuration and problem list one surface is read against."""

    checkout: pathlib.Path
    config: ConfigFile | None
    branch: str | None
    membership: dict[pathlib.PurePosixPath, set[pathlib.Path]]
    member_names: cabc.Collection[str]
    problems: list[str]


def _cargo_resolutions(
    context: SurfaceContext,
    manifest: str,
    parsed: dict[str, object],
    requirements: dict[tuple[str, str | None], set[str]],
) -> dict[tuple[str, str | None, str], Resolution]:
    """Return the locked identity behind each distinct requirement of a manifest.

    The key carries the declared source as well as the package and range: two
    tables can name the same package and range through different aliases from
    different registries, and Cargo treats the source as part of the identity.

    Returns
    -------
    dict[tuple[str, str | None, str], Resolution]
        The resolution keyed by published package, requirement and source.
    """
    lock, problem = _cargo_lock(context.checkout, manifest, parsed, context.membership)
    keys = _resolution_keys(requirements)
    document, reason = _lock_document(context, manifest, lock, problem)
    if document is None:
        # A missing or unreadable lock is a problem fact of its own, recorded
        # by `_lock_document`. Returning only per-declaration reasons would let
        # a family whose coverage is grouped report clean, because the policy
        # judges update classes from the manifest requirement instead.
        unknown = reason or "the lock was not read"
        return {key: no_resolution(unknown, None) for key in keys}
    resolvable = _Resolvable(
        document,
        typ.cast("pathlib.Path", lock),
        context.checkout,
        _cargo_scope(context, parsed),
    )
    return _resolved_keys(resolvable, keys)


def _resolution_keys(
    requirements: dict[tuple[str, str | None], set[str]],
) -> set[tuple[str, str | None, str]]:
    """Return every package, source and range one manifest declares.

    Returns
    -------
    set[tuple[str, str | None, str]]
        One key per distinct declaration, unmatched to any locked entry yet.
    """
    return {
        (package, source, requirement)
        for (package, source), declared in requirements.items()
        for requirement in declared
    }


def _cargo_scope(context: SurfaceContext, parsed: dict[str, object]) -> CargoScope:
    """Return the reading manifest's own package identity and members."""
    package = mapping(parsed.get("package")) or {}
    return CargoScope(
        text(package.get("name")),
        parse_cargo_version(package.get("version")),
        context.member_names,
    )


class _Resolvable(typ.NamedTuple):
    """One decoded lock, where it sits, and what its readings are keyed by."""

    document: dict[str, object]
    lock: pathlib.Path
    checkout: pathlib.Path
    scope: CargoScope


def _resolved_keys(
    resolvable: _Resolvable,
    keys: cabc.Collection[tuple[str, str | None, str]],
) -> dict[tuple[str, str | None, str], Resolution]:
    """Return each requirement key resolved against *document*.

    Returns
    -------
    dict[tuple[str, str | None, str], Resolution]
        The keyed resolutions, in a stable order.
    """
    lock_name = resolvable.lock.relative_to(resolvable.checkout).as_posix()
    return {
        key: resolve_cargo(
            resolvable.document,
            lock_name,
            {(key[0], key[1]): key[2]},
            resolvable.scope,
        )[key[0], key[1]]
        for key in sorted(keys, key=lambda item: (item[0], item[2], item[1] or ""))
    }


def _lock_document(
    context: SurfaceContext,
    manifest: str,
    lock: pathlib.Path | None,
    problem: str | None,
) -> tuple[dict[str, object] | None, str | None]:
    """Return a manifest's decoded lock, reporting why it has none.

    The reason is reported once, as a problem fact, so the policy judges the
    manifest indeterminate rather than falling back to the declared range.

    Returns
    -------
    tuple[dict[str, object] | None, str | None]
        The decoded lock and None, or None and the reason it is unknown.
    """
    reason = problem or (None if lock is not None else "no lock can be named")
    if lock is not None:
        document, reason = _read_contained(context, lock)
        if reason is None:
            return document, None
    reason = reason or "no lock can be named"
    context.problems.append(f"{manifest} cannot be judged: {reason}")
    return None, reason


def _read_contained(
    context: SurfaceContext, lock: pathlib.Path
) -> tuple[dict[str, object] | None, str | None]:
    """Return a lock's decoded document, refusing one that leaves the checkout.

    A link in the workspace directory can point the lock outside the checkout,
    which would make another repository's versions this repository's evidence.

    Returns
    -------
    tuple[dict[str, object] | None, str | None]
        The decoded lock, or None and the reason it cannot be used.
    """
    if not lock.resolve().is_relative_to(context.checkout.resolve()):
        name = _relative(lock, context.checkout)
        return None, f"{name} resolves outside the checkout"
    return read_lock(lock)


def _relative(path: pathlib.Path, checkout: pathlib.Path) -> str:
    """Return *path* relative to *checkout*, or its path when it is outside."""
    try:
        return path.relative_to(checkout).as_posix()
    except ValueError:
        return path.as_posix()


class CargoEntry(typ.NamedTuple):
    """One Cargo dependency table entry and the manifest it was declared in."""

    manifest: dict[str, object]
    section: str
    target: str | None
    key: str
    value: object
    inherited: dict[str, object]


def _surface_declarations(
    context: SurfaceContext,
    surface: tuple[str, dict[str, object]],
    inherited: dict[str, object],
    problems: list[str],
) -> list[Declaration]:
    """Return every dependency edge of one parsed Cargo manifest."""
    manifest, parsed = surface
    table_rows = cargo_tables(parsed)
    requirements = _requirements_by_package(manifest, table_rows, inherited, problems)
    resolutions = _cargo_resolutions(context, manifest, parsed, requirements)
    return [
        _cargo_declaration(
            context,
            manifest,
            CargoEntry(parsed, section, target, key, value, inherited),
            resolutions,
        )
        for section, target, table in table_rows
        for key, value in table.items()
        if not _is_path_only(value, inherited, key)
    ]


class _CargoEdge(typ.NamedTuple):
    """The facts one Cargo edge contributes to its declaration."""

    requirement: str
    workspace: bool
    package: str
    resolved: Resolution
    kind: str
    bounded: bool
    lowest_known: str | None
    optional: bool
    features: list[str]
    default_features: bool | None
    activating_features: list[str]
    in_default_feature: bool
    version: str | None


def _cargo_edge(
    key: str,
    value: object,
    inherited: dict[str, object],
    resolutions: dict[tuple[str, str | None, str], Resolution],
) -> _CargoEdge:
    """Return the requirement, identity and features of one Cargo entry."""
    package, requirement, workspace = _package_requirement(key, value, inherited)
    source = _declared_source(value, inherited, key)
    resolved = resolutions.get((package, source, requirement)) or no_resolution(
        f"{package} was not resolved", None
    )
    kind, bounded = classify(requirement)
    optional = (mapping(value) or {}).get("optional") is True
    features, default_features = cargo_features(value, key, inherited)
    return _CargoEdge(
        requirement=requirement,
        workspace=workspace,
        package=package,
        resolved=resolved,
        kind=kind,
        bounded=bounded,
        lowest_known=known_floor(requirement, resolved["versions"]),
        optional=optional,
        features=features,
        default_features=default_features,
        activating_features=[],
        in_default_feature=False,
        version=representative(requirement, resolved),
    )


def _cargo_declaration(
    context: SurfaceContext,
    manifest: str,
    entry: CargoEntry,
    resolutions: dict[tuple[str, str | None, str], Resolution],
) -> Declaration:
    """Return one Cargo dependency edge as a declaration fact."""
    section, target = entry.section, entry.target
    key, value, inherited = entry.key, entry.value, entry.inherited
    edge = _cargo_edge(key, value, inherited, resolutions)
    # Only an optional dependency's activation depends on the project's
    # feature lanes; a required one is always built.
    lanes, default_lane = (
        feature_lanes(entry.manifest, key) if edge.optional else ([], False)
    )
    # A required dependency in a default table is always built; an optional
    # one is built only when a default feature activates it.
    in_default = section in _DEFAULT_SECTIONS and target is None
    built_by_default = default_lane if edge.optional else True
    return {
        "manifest": manifest,
        "ecosystem": "cargo",
        "section": section,
        "target": target,
        "optional": edge.optional,
        "in_default": in_default and built_by_default,
        "activating_features": lanes,
        "in_default_feature": default_lane,
        "default_features": edge.default_features,
        "requested_features": edge.features,
        "extras": [],
        "markers": None,
        "workspace_inherited": edge.workspace,
        "declared_name": key,
        "package": edge.package,
        "requirement": edge.requirement,
        "requirement_kind": edge.kind,
        "upper_bounded": edge.bounded,
        "lowest_known": edge.lowest_known,
        "resolved": edge.resolved,
        "coverage": coverage(
            CoverageContext(context.config, context.branch),
            "cargo",
            cargo_directories(context.checkout, manifest, context.membership),
            Target(edge.package, edge.version),
        ),
    }
