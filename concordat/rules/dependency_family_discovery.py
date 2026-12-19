"""Discover Cargo manifests that no declared Rust surface governs.

A repository that has not declared `language.rust.surfaces` is read at its root
only by the shared surface resolver. This module finds the other `Cargo.toml`
files, reads them loosely (no resolver, no repository code), and reports the
ones that could matter: a manifest that cannot be read or decoded, or that
declares, or defines for its workspace, a package some recorded relationship
names. Everything else draws nothing, since no relationship could apply to it.

The members of a governed workspace root are read too, for dependency facts
only. A workspace lists its member crates, so governing the root governs them;
they are not Rust surfaces, which other rules judge as project roots.
"""

from __future__ import annotations

import os
import pathlib
import posixpath
import tomllib
import typing as typ

from .dependency_family_coverage import mapping, sequence

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_CARGO_SECTIONS: typ.Final = ("dependencies", "dev-dependencies", "build-dependencies")


def section_tables(
    body: dict[str, object], target: str | None
) -> list[tuple[str, str | None, dict[str, object]]]:
    """Return the dependency tables of one manifest body or target body."""
    found = ((section, mapping(body.get(section))) for section in _CARGO_SECTIONS)
    return [(section, target, table) for section, table in found if table is not None]


def cargo_tables(
    parsed: dict[str, object],
) -> list[tuple[str, str | None, dict[str, object]]]:
    """Return each dependency table with its section and target."""
    tables = section_tables(parsed, None)
    for target, raw in (mapping(parsed.get("target")) or {}).items():
        tables.extend(section_tables(mapping(raw) or {}, str(target)))
    return tables


def _is_contained_glob(pattern: object) -> typ.TypeGuard[str]:
    """Return whether *pattern* is text that stays below the workspace root."""
    if not isinstance(pattern, str):
        return False
    written = pathlib.PurePosixPath(pattern)
    if written.is_absolute() or not written.parts:
        return False
    return ".." not in written.parts


def _member_directories(
    checkout: pathlib.Path, root: pathlib.PurePosixPath, patterns: object
) -> set[pathlib.PurePosixPath]:
    """Return the directories a workspace's `members` or `exclude` globs name.

    The globs come from the repository, so one that is absolute, climbs out
    with `..`, or is not text is ignored rather than followed.

    Returns
    -------
    set[pathlib.PurePosixPath]
        Checkout-relative directories that exist.
    """
    base = checkout / root
    listed = patterns if isinstance(patterns, list) else []
    found: set[pathlib.PurePosixPath] = set()
    for pattern in filter(_is_contained_glob, listed):
        found |= _glob_directories(checkout, base, pattern)
    return found


def _glob_directories(
    checkout: pathlib.Path, base: pathlib.Path, pattern: str
) -> set[pathlib.PurePosixPath]:
    """Return the checkout-relative directories one contained glob names."""
    return {
        pathlib.PurePosixPath(match.relative_to(checkout).as_posix())
        for match in base.glob(pattern)
        if match.is_dir()
    }


def passes_through_link(
    checkout: pathlib.Path, relative: pathlib.PurePosixPath
) -> bool:
    """Return whether any component of *relative* is a symbolic link."""
    return any(
        (checkout / ancestor).is_symlink()
        for ancestor in (relative, *relative.parents)
        if str(ancestor) != "."
    )


def _listed_members(
    checkout: pathlib.Path, surface: dict[str, object], governed: set[str]
) -> list[pathlib.Path]:
    """Return the member manifests one governed workspace root lists.

    Returns
    -------
    list[pathlib.Path]
        Manifests of listed, non-excluded directories that hold a `Cargo.toml`,
        are not themselves governed, and are not reached through a link.
    """
    workspace = mapping((mapping(surface.get("parsed")) or {}).get("workspace"))
    if workspace is None:
        return []
    root = pathlib.PurePosixPath(str(surface["path"])).parent
    excluded = _member_directories(checkout, root, workspace.get("exclude"))
    listed = _member_directories(checkout, root, workspace.get("members")) - excluded
    return [
        manifest
        for directory in listed
        if (manifest := _listed_manifest(checkout, directory, governed)) is not None
    ]


def _listed_manifest(
    checkout: pathlib.Path,
    directory: pathlib.PurePosixPath,
    governed: set[str],
) -> pathlib.Path | None:
    """Return one listed member's manifest, or None when it is not read."""
    relative = directory / "Cargo.toml"
    if relative.as_posix() in governed:
        return None
    if passes_through_link(checkout, directory):
        return None
    manifest = checkout / relative
    return manifest if manifest.is_file() else None


def workspace_member_manifests(
    checkout: pathlib.Path, surfaces: cabc.Iterable[dict[str, object]]
) -> list[pathlib.Path]:
    """Return the member manifests of every governed workspace root.

    A member is a listed directory holding a `Cargo.toml` and not named by
    `exclude`. A path that runs through a symbolic link is left out: the link
    could lead outside the checkout, and the nested-manifest scan then names
    the manifest as ungoverned, so nothing is read unseen.

    Returns
    -------
    list[pathlib.Path]
        The member manifests, sorted, that are not themselves governed surfaces.
    """
    roots = list(surfaces)
    governed = {str(surface["path"]) for surface in roots}
    found = {
        manifest
        for surface in roots
        for manifest in _listed_members(checkout, surface, governed)
    }
    return sorted(found)


def loose_manifest(nested: pathlib.Path) -> tuple[dict[str, object], str | None]:
    """Return a nested manifest decoded without the surface resolver, or why not.

    A symbolic link is refused rather than followed: the resolver contains
    declared surfaces to the checkout, and a link could lead outside it.

    Returns
    -------
    tuple[dict[str, object], str | None]
        The decoded manifest, or an empty one and the reason it was not read.
    """
    if nested.is_symlink():
        return {}, "is a symbolic link"
    try:
        return tomllib.loads(nested.read_text(encoding="utf-8")), None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as error:
        return {}, str(error)


class WorkspaceInfo(typ.TypedDict):
    """The membership facts of one `[workspace]` manifest."""

    members: list[str]
    exclude: list[str]


def inherited_workspace(
    manifest: pathlib.PurePosixPath,
    documents: dict[pathlib.PurePosixPath, dict[str, object]],
    fallback: dict[str, object] | None = None,
    named: str | None = None,
) -> dict[str, object]:
    """Return the `[workspace.dependencies]` a manifest can inherit.

    Cargo resolves `workspace = true` from the workspace a member belongs to:
    the one its `package.workspace` names, else the nearest ancestor that
    defines a workspace, including the manifest's own directory when a package
    and workspace share one file. A named workspace may be a sibling rather
    than an ancestor, so it is resolved relative to the manifest's directory. A
    more distant workspace's table is never used, which is why this does not
    merge every governed workspace. The nearest workspace owns the lookup even
    when it has no `[workspace.dependencies]` table: treating that table as
    missing would let a key defined only outside it resolve, and only the
    checkout-root fallback used when no workspace exists at all supplies a
    table then.

    Returns
    -------
    dict[str, object]
        The workspace dependency table a member of *manifest* inherits from.
    """
    if named is not None:
        return _named_table(manifest, documents, named)
    for directory in manifest.parents:
        document = documents.get(directory / "Cargo.toml") or {}
        if workspace_info(document) is not None:
            return dict(_workspace_dependencies(directory, documents) or {})
    return fallback or {}


def _named_table(
    manifest: pathlib.PurePosixPath,
    documents: dict[pathlib.PurePosixPath, dict[str, object]],
    named: str,
) -> dict[str, object]:
    """Return the table of the workspace a `package.workspace` value names.

    The owning workspace is the only source. A root fallback describes a
    different workspace, and merging it would resolve an inherited key the
    owner never defined.

    Returns
    -------
    dict[str, object]
        The named workspace's dependency table, or an empty one when it cannot
        be read.
    """
    target = pathlib.PurePosixPath(posixpath.normpath(str(manifest.parent / named)))
    if target.is_absolute() or ".." in target.parts:
        # A named workspace outside the checkout is not this repository's; the
        # inherited names stay indeterminate rather than borrowing another
        # root's table.
        return {}
    listed = _workspace_dependencies(target, documents)
    if listed is None:
        return {}
    # Cargo inherits from the named workspace alone: the checkout root's table
    # describes a different workspace, so merging it in would resolve a key the
    # owning workspace never defines.
    return dict(listed)


def _workspace_dependencies(
    directory: pathlib.PurePosixPath,
    documents: dict[pathlib.PurePosixPath, dict[str, object]],
) -> dict[str, object] | None:
    """Return one directory's `[workspace.dependencies]` table, if it defines one."""
    workspace = mapping(
        (documents.get(directory / "Cargo.toml") or {}).get("workspace")
    )
    return mapping((workspace or {}).get("dependencies"))


def _text_list(value: object) -> list[str]:
    """Return a list's items as text, in order."""
    return [str(item) for item in sequence(value) or []]


def workspace_info(document: dict[str, object]) -> WorkspaceInfo | None:
    """Return a manifest's workspace membership, or None when it defines none."""
    workspace = mapping(document.get("workspace"))
    if workspace is None:
        return None
    return {
        "members": _text_list(workspace.get("members")),
        "exclude": _text_list(workspace.get("exclude")),
    }


def workspace_includes(info: WorkspaceInfo, relative: str) -> bool:
    """Return whether a workspace's globs list *relative* and no exclude removes it.

    Parameters
    ----------
    info:
        The workspace's member and exclude globs.
    relative:
        The candidate manifest's directory, relative to the workspace root.

    Returns
    -------
    bool
        Whether Cargo would treat the candidate as a member.
    """
    path = pathlib.PurePosixPath(relative)
    return _matches_any(path, info["members"]) and not _matches_any(
        path, info["exclude"]
    )


def _matches_any(path: pathlib.PurePosixPath, patterns: cabc.Iterable[str]) -> bool:
    """Return whether *path* matches any glob, skipping entries Cargo rejects.

    A malformed `members` entry (an empty string, for example) is not a member
    glob Cargo would honour. Ignoring it keeps the malformed entry from either
    raising or silently widening what the audit reads.

    Returns
    -------
    bool
        Whether Cargo's glob semantics match *path* against any *patterns*.
    """
    for pattern in patterns:
        try:
            # `full_match` anchors at the workspace root. `match` would also
            # accept a suffix, so `members = ["packages/*"]` could select
            # `extras/packages/demo` and an exclude could drop a crate it
            # never named.
            if path.full_match(pattern):
                return True
        except ValueError:
            continue
    return False


def _declared_packages(
    parsed: dict[str, object], inherited: dict[str, object]
) -> set[str]:
    """Return the published names a manifest declares or defines for its workspace.

    Returns
    -------
    set[str]
        Names used in its dependency tables and defined in its workspace table.
    """
    workspace = mapping((mapping(parsed.get("workspace")) or {}).get("dependencies"))
    defined = {
        published_name(key, value, {}) for key, value in (workspace or {}).items()
    }
    return defined | _used_names(parsed, inherited)


def _used_names(parsed: dict[str, object], inherited: dict[str, object]) -> set[str]:
    """Return the published names a manifest's dependency tables use."""
    return {
        published_name(key, value, inherited)
        for _, _, table in cargo_tables(parsed)
        for key, value in table.items()
    }


class ProblemQuery(typ.NamedTuple):
    """The relationship and declaration facts an ungoverned manifest is judged by."""

    members: cabc.Collection[str]
    governed: dict[str, object]
    unmonitored: cabc.Collection[str]
    documents: dict[pathlib.PurePosixPath, dict[str, object]]


class _LoadedManifest(typ.NamedTuple):
    """One nested manifest's relative path and decoded content or error."""

    path: pathlib.PurePosixPath
    document: dict[str, object]
    error: str | None


def ungoverned_problems(
    checkout: pathlib.Path,
    nested: list[pathlib.Path],
    query: ProblemQuery,
) -> list[str]:
    """Return the problems posed by nested manifests no declared surface governs.

    A manifest that cannot be read or decoded is a problem, since nothing can
    be said about what it declares. One that decodes is a problem only when it
    declares, or defines for
    its workspace, a package some recorded relationship names: otherwise no
    relationship could apply to it and its absence from the audit hides
    nothing. A manifest the repository has listed under
    `dependencies.unmonitored_manifests` is deliberately outside the audit and
    draws no problem. Workspace inheritance is resolved against every document
    the caller read, governed and ungoverned alike, because an inherited alias
    is defined by the workspace rather than by the manifest that uses it.

    Returns
    -------
    list[str]
        One sentence per manifest that matters.
    """
    loaded = [
        _LoadedManifest(
            pathlib.PurePosixPath(path.relative_to(checkout).as_posix()),
            *loose_manifest(path),
        )
        for path in nested
    ]
    # The governed surfaces' documents join the candidates': an inherited
    # alias is defined by a workspace that may itself be governed, and reading
    # only the ungoverned manifests would leave that alias unresolved and the
    # manifest unreported.
    documents = {
        **query.documents,
        **{item.path: item.document for item in loaded if item.error is None},
    }
    return [
        problem
        for item in sorted(loaded, key=lambda entry: entry.path)
        if (problem := _manifest_problem(item, documents, query)) is not None
    ]


def _manifest_problem(
    item: _LoadedManifest,
    documents: dict[pathlib.PurePosixPath, dict[str, object]],
    query: ProblemQuery,
) -> str | None:
    """Return why one nested manifest matters, or None when it does not."""
    if str(item.path) in set(query.unmonitored):
        return None
    outside = f"{item.path} is a Cargo manifest outside the governed Rust surfaces"
    if item.error is not None:
        # An unreadable manifest can always hide a relationship: nothing can be
        # said about what it declares. A deliberate
        # `dependencies.unmonitored_manifests` entry is the only exclusion, and
        # it returned above, so declared surfaces do not silence this.
        return f"{outside} and cannot be read: {item.error}"
    inherited = inherited_workspace(
        item.path, documents, query.governed, _named_workspace(item.document)
    )
    # An inherited alias whose workspace cannot be read resolves to no
    # published name, so the manifest may declare any relationship member under
    # it. Reporting the declarations alone would let that silence hide it.
    unresolved = sorted(_unresolved_inheritance(item.document, inherited))
    related = sorted(_declared_packages(item.document, inherited) & set(query.members))
    if not related and not unresolved:
        return None
    declares = f"declares {', '.join(related)}" if related else "declares none"
    inherits = (
        f", and inherits {', '.join(unresolved)} from a workspace that cannot be read"
        if unresolved
        else ""
    )
    return (
        f"{outside} and {declares}{inherits}; "
        "declare language.rust.surfaces in .concordat to read it"
    )


def _unresolved_inheritance(
    parsed: dict[str, object], inherited: dict[str, object]
) -> set[str]:
    """Return the inherited dependency keys whose definition is unavailable.

    A table entry written as `key.workspace = true` takes its published name
    and source from the workspace it belongs to. When that table could not be
    read, or does not define the key, the alias cannot be resolved to the name
    a relationship lists.

    Returns
    -------
    set[str]
        The dependency keys whose inherited definition is missing.
    """
    return {
        key
        for _, _, table in cargo_tables(parsed)
        for key, value in table.items()
        if (mapping(value) or {}).get("workspace") is True
        and inherited.get(key) is None
    }


def _named_workspace(document: dict[str, object]) -> str | None:
    """Return a manifest's `package.workspace` path, when it names one."""
    named = (mapping(document.get("package")) or {}).get("workspace")
    return named if isinstance(named, str) else None


def published_name(key: str, value: object, inherited: dict[str, object]) -> str:
    """Return the published package name behind a Cargo dependency key."""
    table = mapping(value)
    if table is not None and table.get("workspace") is True:
        table = mapping(inherited.get(key)) or table
    if table is not None and isinstance(table.get("package"), str):
        return str(table["package"])
    return key


_SKIPPED_DIRECTORIES = frozenset({
    "node_modules",
    "target",
    "venv",
    "build",
    "dist",
    "vendor",
})


def walk_files(
    checkout: pathlib.Path, problems: list[str], *, label: str | None = None
) -> list[pathlib.Path]:
    """Return every file below the root that the audit may enter, in path order.

    Hidden directories and vendored or generated trees are not projects and are
    not entered. A directory the walk cannot list is a problem fact, never a
    silently shorter list.

    Parameters
    ----------
    checkout:
        The repository root to walk.
    problems:
        The fact list; an unlistable directory appends one sentence.
    label:
        What the walk was looking for, named in the problem sentence. A caller
        that reads every file leaves it out.

    Returns
    -------
    list[pathlib.Path]
        The discovered files, sorted.
    """
    found: list[pathlib.Path] = []
    onerror = _unreadable_reporter(checkout, problems, label)
    for directory, subdirectories, files in os.walk(checkout, onerror=onerror):
        subdirectories[:] = _visible_directories(subdirectories)
        found.extend(pathlib.Path(directory) / name for name in files)
    return sorted(found)


def _unreadable_reporter(
    checkout: pathlib.Path, problems: list[str], label: str | None
) -> cabc.Callable[[OSError], None]:
    """Return a walk error callback that records each unlistable directory once."""

    def unreadable(error: OSError) -> None:
        """Record an unlistable directory as a problem once, and keep walking."""
        where = pathlib.Path(error.filename or ".").relative_to(checkout).as_posix()
        looking_for = f" for {label}" if label is not None else ""
        message = f"cannot scan {where}{looking_for}: {error.strerror}"
        if message not in problems:
            problems.append(message)

    return unreadable


def _visible_directories(directories: cabc.Iterable[str]) -> list[str]:
    """Return the directories a walk may enter."""
    return [
        entry
        for entry in directories
        if not entry.startswith(".") and entry not in _SKIPPED_DIRECTORIES
    ]


def nested_files(
    checkout: pathlib.Path, name: str, problems: list[str]
) -> list[pathlib.Path]:
    """Return every file called *name* below the root, at any depth.

    Hidden directories and vendored or generated trees are not projects and are
    not entered. A directory the walk cannot list is a problem fact, never a
    silently shorter list.

    Returns
    -------
    list[pathlib.Path]
        The nested files, in path order.
    """
    return [
        path
        for path in walk_files(checkout, problems, label=name)
        if path.name == name and path.parent != checkout
    ]
