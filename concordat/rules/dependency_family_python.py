"""Collect the dependency declarations of every `pyproject.toml`.

The root project and each nested one (hidden and vendored trees excepted) are
read, each against the `uv.lock` beside it and the Dependabot entries for its
own directory. The ecosystem is chosen from the lock's presence: `uv` when
there is one, otherwise `pip`, so the monitoring fact names what Dependabot
would actually need rather than a preference the repository does not express.
"""

from __future__ import annotations

import pathlib
import re
import tomllib
import typing as typ
from itertools import starmap

from .dependency_family_coverage import (
    Target,
    coverage,
    declaration_type,
    mapping,
    normalise,
    sequence,
)
from .dependency_family_discovery import (
    WorkspaceInfo,
    loose_manifest,
    nested_files,
    workspace_includes,
)
from .dependency_family_facts import (
    Declaration,
    Monitoring,
    classify,
    monitoring_coverage,
    no_resolution,
    read_lock,
    representative,
    strings,
    text,
)
from .dependency_family_resolution import (
    PythonScope,
    Resolution,
    resolve_python,
)
from .dependency_family_uv_resolution import Lane
from .dependency_family_versions import known_floor
from .fs_probe import probe_file

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .dependabot_envelope import ConfigFile

_REQUIREMENT_NAME: typ.Final = re.compile(
    r"^\s*(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*"
    r"(?:\[(?P<extras>[^\]]*)\])?\s*"
    r"(?P<spec>[^;]*?)\s*"
    r"(?:;(?P<marker>.*))?$"
)


def python_declarations(
    checkout: pathlib.Path,
    config: ConfigFile | None,
    problems: list[str],
    member_names: cabc.Collection[str],
    *,
    branch: str | None = None,
) -> tuple[list[Declaration], list[Monitoring]]:
    """Return every dependency edge of every `pyproject.toml` in the checkout.

    The root project and each nested one (hidden and vendored trees excepted)
    are read, each against the governing `uv.lock` and the Dependabot entries
    for its own directory and workspace root.

    Returns
    -------
    tuple[list[Declaration], list[Monitoring]]
        One declaration per requirement, with its locked identity and
        coverage, and one monitoring fact per project.
    """
    manifests = _manifest_paths(checkout, problems)
    declarations: list[Declaration] = []
    monitoring: list[Monitoring] = []
    for manifest in manifests:
        parsed = _read_pyproject(checkout, manifest, problems)
        if parsed is None:
            continue
        found, fact = _project_declarations(
            _ProjectContext(checkout, config, branch),
            (manifest, parsed),
            member_names,
            problems,
        )
        declarations += found
        monitoring.append(fact)
    return declarations, monitoring


def _manifest_paths(checkout: pathlib.Path, problems: list[str]) -> list[str]:
    """Return the root and every nested `pyproject.toml`, relative to the root."""
    nested = nested_files(checkout, "pyproject.toml", problems)
    return ["pyproject.toml"] + [
        path.relative_to(checkout).as_posix() for path in nested
    ]


def _python_requirements(
    parsed: dict[str, object],
) -> list[tuple[str, str | None, str]]:
    """Return the `(section, extra, requirement)` strings of a pyproject."""
    project = mapping(parsed.get("project")) or {}
    found = _named_rows("dependencies", None, project.get("dependencies"))
    # A build backend such as maturin is declared here, not as a runtime
    # dependency, and it is just as capable of drifting from PyO3.
    build = mapping(parsed.get("build-system")) or {}
    found.extend(_named_rows("build-system", None, build.get("requires")))
    extras = mapping(project.get("optional-dependencies")) or {}
    groups = mapping(parsed.get("dependency-groups")) or {}
    found.extend(_group_rows(extras, "optional-dependencies"))
    found.extend(_group_rows(groups, "dependency-groups"))
    return found


def _group_rows(
    tables: dict[str, object], section: str
) -> list[tuple[str, str | None, str]]:
    """Return every requirement of one extra or dependency-group table."""
    found: list[tuple[str, str | None, str]] = []
    for name, items in tables.items():
        found.extend(_named_rows(section, str(name), items))
    return found


def _named_rows(
    section: str, name: str | None, items: object
) -> list[tuple[str, str | None, str]]:
    """Return the string requirements of one list as `(section, name, text)`."""
    return [
        (section, name, item) for item in sequence(items) or [] if isinstance(item, str)
    ]


def _read_pyproject(
    checkout: pathlib.Path, relative: str, problems: list[str]
) -> dict[str, object] | None:
    """Return the decoded `pyproject.toml` at *relative*, or None with the reason.

    Returns
    -------
    dict[str, object] | None
        The decoded document, or None when absent or unreadable.
    """
    path = checkout / relative
    if _escapes(path, checkout):
        # A link could point outside the checkout, where its contents are not
        # this repository's evidence.
        problems.append(f"{relative} is reached through a symbolic link; not read")
        return None
    probe = probe_file(path)
    if probe.read_error is not None:
        problems.append(f"cannot read {relative}: {probe.read_error}")
        return None
    if not probe.present:
        return None
    return _decoded(path, relative, problems)


def _escapes(path: pathlib.Path, checkout: pathlib.Path) -> bool:
    """Return whether *path* is reached through a link or leaves the checkout."""
    if path.is_symlink():
        return True
    try:
        return not path.resolve().is_relative_to(checkout.resolve())
    except OSError:
        return True


def _decoded(
    path: pathlib.Path, relative: str, problems: list[str]
) -> dict[str, object] | None:
    """Return one decoded TOML document, or record why it could not be read."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as error:
        problems.append(f"cannot parse {relative}: {error}")
        return None


class _ProjectContext(typ.NamedTuple):
    """The checkout, configuration and audited branch one project is read under."""

    checkout: pathlib.Path
    config: ConfigFile | None
    branch: str | None


class _PythonEvidence(typ.NamedTuple):
    """The configuration, branch and resolutions one declaration is judged by."""

    config: ConfigFile | None
    branch: str | None
    ecosystem: str
    resolutions: dict[ResolutionKey, Resolution]


def _project_declarations(
    context: _ProjectContext,
    project: tuple[str, dict[str, object]],
    member_names: cabc.Collection[str],
    problems: list[str],
) -> tuple[list[Declaration], Monitoring]:
    """Return the dependency edges and monitoring fact of one `pyproject.toml`."""
    manifest, parsed = project
    parent = pathlib.PurePosixPath(manifest).parent
    lock_name, owner, workspace_root = _uv_workspace(context.checkout, manifest)
    ecosystem = "uv" if lock_name else "pip"
    valid = _requirement_rows(manifest, parsed, problems)
    resolutions = _resolutions(
        _LockContext(context.checkout, (lock_name, owner), problems),
        valid,
        member_names,
    )
    directory = "/" if str(parent) == "." else f"/{parent.as_posix()}"
    directories = _directories(directory, workspace_root)
    # Dependabot merges every requirement of one package in a project into one
    # dependency, which then reads the groups of all of them. A package named
    # in both `dependencies` and an extra is therefore production, and
    # classifying each row alone would let a development-only group appear to
    # take it.
    kinds = _effective_kinds(ecosystem, valid)
    declarations = [
        _python_declaration(
            (match, section, extra),
            _PythonEvidence(context.config, context.branch, ecosystem, resolutions),
            (manifest, directories, kinds[normalise(match.group("name"))]),
        )
        for match, section, extra in valid
    ]
    fact = _ProjectFact(manifest, directory, ecosystem)
    return declarations, _monitoring(context.config, fact, directories, context.branch)


def _directories(directory: str, workspace_root: str | None) -> list[str]:
    """Return the member directory and the workspace root that covers it."""
    if workspace_root is None:
        return [directory]
    return [directory, workspace_root]


class _ProjectFact(typ.NamedTuple):
    """The manifest, directory and native ecosystem one project reports."""

    manifest: str
    directory: str
    ecosystem: str


def _monitoring(
    config: ConfigFile | None,
    project: _ProjectFact,
    directories: list[str],
    branch: str | None,
) -> Monitoring:
    """Return one project's native-ecosystem monitoring fact."""
    covered, reason = monitoring_coverage(
        config, directories, native=project.ecosystem, branch=branch
    )
    return {
        "manifest": project.manifest,
        "directory": project.directory,
        "native": project.ecosystem,
        "covered": covered,
        "duplicate": "pip" in covered and "uv" in covered,
        "reason": reason,
    }


def _uv_workspace(
    checkout: pathlib.Path, manifest: str
) -> tuple[str, str | None, str | None]:
    """Return the `uv.lock` governing *manifest*, its owner path and root.

    A project an ancestor `[tool.uv.workspace]` lists as a member shares the
    root's lock, so the ancestors are consulted first: a lock left beside a
    member is stale, exactly as a `Cargo.lock` beside a workspace member is,
    and calling the project `pip` or reading that lock would resolve against a
    graph uv does not use. A project no workspace lists is its own lock's
    owner. The owner path is the member directory relative to the workspace
    root, which names its `uv.lock` entry.

    Returns
    -------
    tuple[str, str | None, str | None]
        The lock path relative to the checkout (empty when there is none), the
        member path relative to the lock, and the workspace root directory.
    """
    parent = pathlib.PurePosixPath(manifest).parent
    ancestor = _ancestor_lock(checkout, parent)
    if ancestor is not None:
        return ancestor
    own = parent / "uv.lock"
    probe = probe_file(checkout / own)
    # An entry that is there but is not a readable file leaves the project's
    # ecosystem and its resolutions unknown. Calling it `pip` would hide the
    # lock problem behind a plausible-looking classification, so the lock still
    # governs and `read_lock` reports why it cannot be used.
    if probe.present or probe.read_error is not None:
        return own.as_posix(), None, None
    return "", None, None


def _ancestor_lock(
    checkout: pathlib.Path, parent: pathlib.PurePosixPath
) -> tuple[str, str, str] | None:
    """Return the ancestor workspace's lock, owner path and directory."""
    for directory in parent.parents:
        info = _uv_workspace_info(checkout, directory)
        if info is None:
            continue
        relative = parent.relative_to(directory)
        if not workspace_includes(info, relative.as_posix()):
            continue
        root = "/" if str(directory) == "." else f"/{directory.as_posix()}"
        lock = (directory / "uv.lock").as_posix()
        return lock, relative.as_posix(), root
    return None


def _uv_workspace_info(
    checkout: pathlib.Path, directory: pathlib.PurePosixPath
) -> WorkspaceInfo | None:
    """Return a project's uv workspace membership, or None when it defines none.

    Returns
    -------
    WorkspaceInfo | None
        The member and exclude globs of `[tool.uv.workspace]`, when present.
    """
    path = checkout / directory / "pyproject.toml"
    if not probe_file(path).present:
        return None
    document, error = loose_manifest(path)
    if error is not None:
        return None
    workspace = _uv_workspace_table(document)
    if workspace is None:
        return None
    return {
        "members": _texts(workspace.get("members")),
        "exclude": _texts(workspace.get("exclude")),
    }


def _uv_workspace_table(document: dict[str, object]) -> dict[str, object] | None:
    """Return a pyproject's `[tool.uv.workspace]` table, when it defines one."""
    tool = mapping(document.get("tool")) or {}
    uv = mapping(tool.get("uv")) or {}
    return mapping(uv.get("workspace"))


def _texts(value: object) -> list[str]:
    """Return a list's items as text."""
    return [str(item) for item in sequence(value) or []]


def _requirement_rows(
    manifest: str, parsed: dict[str, object], problems: list[str]
) -> list[tuple[re.Match[str], str, str | None]]:
    """Return a project's matched requirements.

    A requirement string outside the supported grammar is reported as a
    problem, never dropped: an unreadable requirement must not shrink the
    declaration set the policy compares.

    Returns
    -------
    list[tuple[re.Match[str], str, str | None]]
        The matched `(match, section, extra)` rows.
    """
    rows = _python_requirements(parsed)
    matches = [
        (_REQUIREMENT_NAME.match(requirement), section, extra)
        for section, extra, requirement in rows
    ]
    problems.extend(
        f"cannot read the requirement {requirement!r} in {manifest}"
        for (match, _, _), (_, _, requirement) in zip(matches, rows, strict=True)
        if match is None
    )
    return [(match, section, extra) for match, section, extra in matches if match]


type ResolutionKey = tuple[str, str, str, str | None, str | None]
"""The package, specifier, lane and marker one declaration is resolved under."""


class _LockContext(typ.NamedTuple):
    """The checkout, governing lock and problem list one project resolves with."""

    checkout: pathlib.Path
    lock: tuple[str, str | None]
    problems: list[str]


def _resolution_key(
    match: re.Match[str], section: str, extra: str | None
) -> ResolutionKey:
    """Return the lane-specific key one requirement is resolved under.

    The lane and marker are part of the key because uv resolves per lane: two
    `pkg>=1` rows with disjoint markers, or a normal and an optional
    declaration of one range, can legitimately lock different versions. Keying
    on the specifier alone would give one row the other's identity.

    Returns
    -------
    ResolutionKey
        The package, specifier, lane and marker of one declaration.
    """
    return (
        normalise(match.group("name")),
        match.group("spec"),
        section,
        extra,
        text(match.group("marker")),
    )


def _resolution_sort(key: ResolutionKey) -> tuple[str, str, str, str, str]:
    """Return a total order over resolution keys, absent parts sorting first.

    Returns
    -------
    tuple[str, str, str, str, str]
        The key's parts, with the optional lane and marker filled in.
    """
    package, spec, section, extra, marker = key
    return (package, spec, section, extra or "", marker or "")


def _resolutions(
    context: _LockContext,
    rows: list[tuple[re.Match[str], str, str | None]],
    member_names: cabc.Collection[str],
) -> dict[ResolutionKey, Resolution]:
    """Return the locked identity behind each distinct requirement of a project.

    A package may be declared more than once, in several lanes or with a
    marker-specific requirement for each Python version. Each declaration is
    resolved in its own right, against the edges its own lane records, so one
    declaration's locked identity is never borrowed by another.

    Returns
    -------
    dict[ResolutionKey, Resolution]
        The resolution keyed by package, specifier, lane and marker.
    """
    keys = sorted(set(starmap(_resolution_key, rows)), key=_resolution_sort)
    lock_name, owner = context.lock
    if not lock_name:
        return {key: no_resolution("no supported lock", None) for key in keys}
    document, reason = _read_governing_lock(context, lock_name)
    if reason is not None:
        return {key: no_resolution(reason, None) for key in keys}
    return {
        key: resolve_python(
            document,
            lock_name,
            {key[0]: key[1]},
            PythonScope(member_names, owner, Lane(key[2], key[3], key[4])),
        )[key[0]]
        for key in keys
    }


def _read_governing_lock(
    context: _LockContext, lock_name: str
) -> tuple[dict[str, object], str | None]:
    """Return a project's governing lock, or why it could not be read.

    A governing lock that cannot be read leaves the identity unknown, so the
    family is indeterminate rather than judged from the manifest requirement.

    Returns
    -------
    tuple[dict[str, object], str | None]
        The decoded lock, or an empty one and the reason it is unknown.
    """
    lock_path = context.checkout / lock_name
    if _escapes(lock_path, context.checkout):
        reason = f"{lock_name} is reached through a symbolic link; not read"
        context.problems.append(reason)
        return {}, reason
    document, reason = read_lock(lock_path)
    if reason is not None:
        context.problems.append(f"{lock_name} cannot be read: {reason}")
    return document, reason


def _effective_kinds(
    ecosystem: str, rows: list[tuple[re.Match[str], str, str | None]]
) -> dict[str, str | None]:
    """Return the dependency type Dependabot reads for each package.

    One package may be declared in several places, and Dependabot merges its
    requirements into one dependency whose groups are the union. A package in
    a production group anywhere in the project is therefore production.

    Returns
    -------
    dict[str, str | None]
        Each normalised package name's effective type.
    """
    kinds: dict[str, str | None] = {}
    for match, section, extra in rows:
        package = normalise(match.group("name"))
        kind = declaration_type(
            ecosystem, section if extra is None else f"{section}:{extra}"
        )
        if kinds.get(package) != "production":
            kinds[package] = kind
    return kinds


def _python_declaration(
    requirement: tuple[re.Match[str], str, str | None],
    evidence: _PythonEvidence,
    where: tuple[str, cabc.Sequence[str], str | None],
) -> Declaration:
    """Return one `pyproject.toml` requirement as a declaration fact."""
    match, section, extra = requirement
    manifest, directories, dependency_type = where
    package = normalise(match.group("name"))
    spec = match.group("spec")
    kind, bounded = classify(spec)
    resolved = evidence.resolutions.get((
        package,
        spec,
        section,
        extra,
        text(match.group("marker")),
    )) or no_resolution(f"{package} was not resolved", None)
    extras = strings(match.group("extras").split(",") if match.group("extras") else [])
    marker = text(match.group("marker"))
    version = representative(spec, resolved)
    return {
        "manifest": manifest,
        "ecosystem": evidence.ecosystem,
        "section": section if extra is None else f"{section}:{extra}",
        "target": None,
        "optional": section == "optional-dependencies",
        "in_default": section == "dependencies",
        "activating_features": [],
        "in_default_feature": False,
        "default_features": True,
        "requested_features": [],
        "extras": extras,
        "markers": marker,
        "workspace_inherited": False,
        "declared_name": match.group("name"),
        "package": package,
        "requirement": spec,
        "requirement_kind": kind,
        "upper_bounded": bounded,
        "lowest_known": known_floor(spec, resolved["versions"]),
        "resolved": resolved,
        "coverage": coverage(
            evidence.config,
            evidence.ecosystem,
            directories,
            Target(package, version, dependency_type),
            branch=evidence.branch,
        ),
    }
