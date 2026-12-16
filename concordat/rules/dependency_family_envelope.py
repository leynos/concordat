"""Build the dependency-family facts for the `dependency-family-contracts` rule.

The facts are collected here, outside policy evaluation, so the Rego policy
reads a deterministic document: it opens no manifest, runs no repository code
and contacts no registry. The evidence falls into six groups.

- Declarations: every dependency edge in each governed Cargo manifest (found
  by the shared surface resolver, so nested workspaces and PyO3 crates are
  seen), in the member crates of each governed workspace root (read for these
  facts only, never judged as project roots) and in every `pyproject.toml`
  outside hidden and vendored trees, with the manifest path, section, target
  and feature context, the published package identity, the declared range and
  the exact locked identity.
- Dependabot coverage: per declaration, the covering entry, the group that
  takes the package first for each update class (document order is part of the
  configuration's meaning), ignore-rule protection and multi-ecosystem groups.
- Monitoring: whether the ecosystem a repository actually uses has a native
  Dependabot entry, and whether pip and uv entries overlap.
- Relationships: the versioned data in `platform-standards/canon/data`, and
  the relationships the repository has contracted to in `.concordat`.
- Bounds: documented compatibility bounds whose relaxation would be a
  compatibility change, and how the declaration now reads.
- Derived inputs: canonical versions or action pins and every script,
  workflow or action input that must still agree with them.

Anything the builder cannot establish stays a fact with its reason, so the
policy returns an indeterminate verdict instead of reading a missing manifest,
an unreadable lock or an unsupported layout as compliance. A checkout that
cannot be read at all raises an operational error.
"""

from __future__ import annotations

import pathlib
import re
import typing as typ

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .dependabot_envelope import build_dependabot_envelope
from .dependency_family_coverage import mapping, sequence
from .dependency_family_declarations import DeclarationScope, cargo_declarations
from .dependency_family_derived import (
    DerivedInput,
    ProtectedBound,
    derived_inputs,
    protected_bounds,
)
from .dependency_family_python import python_declarations
from .fs_probe import probe_file

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .dependabot_envelope import ConfigFile
    from .dependency_family_facts import Declaration, Monitoring

ENVELOPE_SCHEMA_VERSION: typ.Final = 2
ENVELOPE_KIND: typ.Final = "policy-input/dependency-family-contracts"
RULE_ID: typ.Final = "dependency-family-contracts"
DATA_FILENAME: typ.Final = "dependency-families.yaml"
REQUIRED_SCHEMA_VERSION: typ.Final = 2
ECOSYSTEMS: typ.Final = frozenset({"cargo", "pip", "uv"})
RELATIONSHIP_KINDS: typ.Final = frozenset({"family", "type-identity", "tuple"})

_EXCEPTION_FIELDS: typ.Final = ("relationship", "rationale", "review_trigger")
_SHA: typ.Final = re.compile(r"^[0-9a-f]{40}$")
_yaml = YAML(typ="safe")


class RepositoryFacts(typ.TypedDict):
    """The audited checkout's identity and the revision the facts describe."""

    path: str
    name: str | None
    revision: str | None
    ref: str | None
    revision_reason: str | None


class RelationshipException(typ.TypedDict):
    """One repository exception to a named relationship."""

    relationship: str
    rationale: str
    review_trigger: str
    manifest: str | None
    owner: str | None


class UnmonitoredManifest(typ.TypedDict):
    """A manifest the repository has deliberately placed outside the audit."""

    path: str
    rationale: str
    review_trigger: str


class DependencyFamilyEnvelope(typ.TypedDict):
    """Store the evidence evaluated by the dependency-family rule.

    Attributes
    ----------
    schema_version:
        The envelope's schema version, which the policy checks.
    kind:
        The policy-input identifier, which the policy checks.
    repository:
        The audited checkout and the revision the facts describe.
    relationships_version:
        The `schema_version` of the relationship data read, or None.
    relationships:
        The estate's validated relationship data.
    family_contracts:
        The relationship identifiers the repository has contracted to.
    declarations:
        Every governed dependency edge, with its Dependabot coverage.
    monitoring:
        Whether each project's native ecosystem is monitored.
    config:
        The decoded Dependabot configuration, or None when there is none.
    exceptions:
        The repository's valid recorded exceptions.
    protected_bounds:
        Documented compatibility bounds and their current status.
    derived_inputs:
        Canonical values and the occurrences that must agree with them.
    unmonitored_manifests:
        Manifests deliberately outside the audit, with their review triggers.
    problems:
        Facts the builder could not establish, one sentence each.
    """

    schema_version: int
    kind: str
    repository: RepositoryFacts
    relationships_version: int | None
    relationships: list[dict[str, object]]
    family_contracts: list[str]
    declarations: list[Declaration]
    monitoring: list[Monitoring]
    config: ConfigFile | None
    exceptions: list[RelationshipException]
    protected_bounds: list[ProtectedBound]
    derived_inputs: list[DerivedInput]
    unmonitored_manifests: list[UnmonitoredManifest]
    problems: list[str]


def _relationships_path() -> pathlib.Path:
    """Return the relationship data file beside the canon rule packages."""
    # Imported here: `packages` registers this module's builder, so a module-level
    # import would be circular.
    from .packages import rule_package_dir

    return rule_package_dir(RULE_ID).parents[1] / "data" / DATA_FILENAME


def _text(value: object) -> str | None:
    """Return a non-blank scalar as text, or None."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def _strings(value: object) -> list[str]:
    """Return a list's non-blank string items, in order."""
    return [
        item.strip()
        for item in sequence(value) or []
        if isinstance(item, str) and item.strip()
    ]


def _relationship_document(
    path: pathlib.Path, problems: list[str]
) -> dict[str, object] | None:
    """Return the decoded relationship data, or None with the reason recorded."""
    try:
        document: object = _yaml.load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, YAMLError) as error:
        problems.append(f"cannot read the relationship data {path.name}: {error}")
        return None
    data = mapping(document)
    if data is None:
        problems.append(f"the relationship data {path.name} is not a mapping")
    return data


def _member(raw: object, problems: list[str], label: str) -> dict[str, str] | None:
    """Return one validated relationship member, or None with a problem."""
    table = mapping(raw)
    package = _text((table or {}).get("package"))
    ecosystem = _text((table or {}).get("ecosystem"))
    if package is None or ecosystem not in ECOSYSTEMS:
        problems.append(
            f"{label} needs a package and an ecosystem in "
            f"{', '.join(sorted(ECOSYSTEMS))}"
        )
        return None
    return {"package": package, "ecosystem": ecosystem}


def _identity_problem(identifier: str, kind: str, seen: set[str]) -> str | None:
    """Return why a relationship identity cannot be used, or None."""
    if identifier in seen:
        return f"the relationship data repeats the id {identifier}"
    if kind not in RELATIONSHIP_KINDS:
        return (
            f"relationship {identifier} has the unknown kind {kind!r}; "
            f"expected one of {', '.join(sorted(RELATIONSHIP_KINDS))}"
        )
    return None


def _descendants(
    table: dict[str, object], identifier: str, problems: list[str]
) -> list[dict[str, object]]:
    """Return the relationship's readable members."""
    return typ.cast(
        "list[dict[str, object]]",
        [
            member
            for entry in sequence(table.get("members")) or []
            if (member := _member(entry, problems, f"relationship {identifier}"))
            is not None
        ],
    )


def _identity(table: dict[str, object]) -> tuple[str, str] | None:
    """Return a relationship's id and kind, when both are text."""
    identifier = _text(table.get("id"))
    kind = _text(table.get("kind"))
    if identifier is None or kind is None:
        return None
    return identifier, kind


def _provenance(table: dict[str, object]) -> list[str]:
    """Return a relationship's provenance as one or more strings."""
    raw = table.get("provenance")
    return [str(raw)] if _text(raw) is not None else _strings(raw)


def _header(
    raw: object, problems: list[str], seen: set[str]
) -> dict[str, object] | None:
    """Return a relationship's required fields, or record why they are unusable."""
    table = mapping(raw)
    if table is None or (found := _identity(table)) is None:
        problems.append("a relationship in the data file needs an id and a kind")
        return None
    identifier, kind = found
    owner = _text(table.get("owner"))
    provenance = _provenance(table)
    problem = _identity_problem(identifier, kind, seen)
    if problem is not None:
        problems.append(problem)
        return None
    members = _descendants(table, identifier, problems)
    if len(members) < 2:
        problems.append(f"relationship {identifier} needs at least two members")
        return None
    if owner is None or not provenance:
        problems.append(f"relationship {identifier} needs an owner and provenance")
        return None
    seen.add(identifier)
    return {
        "id": identifier,
        "kind": kind,
        "members": members,
        "owner": owner,
        "provenance": provenance,
    }


def _details(
    validated: dict[str, object], table: dict[str, object], problems: list[str]
) -> dict[str, object] | None:
    """Return the optional relationship fields, or None when one is unusable."""
    identifier = str(validated["id"])
    relation = _text(table.get("relation"))
    if relation is not None:
        validated["relation"] = relation
    boundary = mapping(table.get("boundary"))
    if boundary is not None:
        validated["boundary"] = {
            "exchanged": _strings(boundary.get("exchanged")),
            "providers": _strings(boundary.get("providers")),
        }
    migrations = _strings(table.get("migrations"))
    if migrations:
        validated["migrations"] = migrations
    fixed_from = mapping(table.get("fixed_from"))
    if fixed_from is None:
        return validated
    fixed_package = _text(fixed_from.get("package"))
    fixed_version = _text(fixed_from.get("version"))
    if fixed_package is None or fixed_version is None:
        problems.append(
            f"relationship {identifier} has a fixed_from without a package "
            "and a version"
        )
        return None
    validated["fixed_from"] = {
        "package": fixed_package,
        "version": fixed_version,
    }
    return validated


def _relationship(
    raw: object, problems: list[str], seen: set[str]
) -> dict[str, object] | None:
    """Return one validated relationship, or None with the reason recorded."""
    validated = _header(raw, problems, seen)
    if validated is None:
        return None
    return _details(validated, mapping(raw) or {}, problems)


def _load_relationships(
    problems: list[str],
) -> tuple[int | None, list[dict[str, object]]]:
    """Return the data file's schema version and validated relationships.

    A file that cannot be read, decodes to the wrong schema version, or holds a
    malformed relationship leaves a problem. Malformed entries are never
    silently filtered out, because that would turn a broken contract into a
    missing one and a missing one into a pass.

    Returns
    -------
    tuple[int | None, list[dict[str, object]]]
        The schema version and the relationship mappings.
    """
    path = _relationships_path()
    data = _relationship_document(path, problems)
    if data is None:
        return None, []
    listed = sequence(data.get("relationships"))
    version = data.get("schema_version")
    if listed is None or not isinstance(version, int):
        problems.append(f"the relationship data {path.name} has no versioned list")
        return None, []
    if version != REQUIRED_SCHEMA_VERSION:
        problems.append(
            f"the relationship data {path.name} has schema version {version}; "
            f"this build reads version {REQUIRED_SCHEMA_VERSION}"
        )
        return version, []
    seen: set[str] = set()
    return version, [
        relationship
        for entry in listed
        if (relationship := _relationship(entry, problems, seen)) is not None
    ]


def _exception_texts(
    table: dict[str, object], problems: list[str]
) -> tuple[str, str, str] | None:
    """Return an exception's three required texts, or report the gap."""
    texts = [table.get(name) for name in _EXCEPTION_FIELDS]
    if not all(isinstance(text, str) and text.strip() for text in texts):
        problems.append(
            "a dependencies.family_exceptions entry in .concordat needs a "
            "relationship, a rationale and a review_trigger"
        )
        return None
    relationship, rationale, review_trigger = (str(text).strip() for text in texts)
    return relationship, rationale, review_trigger


def _exception_from(
    item: object, relationships: cabc.Collection[str], problems: list[str]
) -> RelationshipException | None:
    """Return one recorded exception, or None with the reason recorded.

    Returns
    -------
    RelationshipException | None
        The exception with its relationship, rationale and review trigger.
    """
    table = mapping(item) or {}
    texts = _exception_texts(table, problems)
    if texts is None:
        return None
    relationship, rationale, review_trigger = texts
    if relationship not in relationships:
        problems.append(
            f"a dependencies.family_exceptions entry names the unknown "
            f"relationship {relationship}"
        )
        return None
    manifest = table.get("manifest")
    if "manifest" in table and _text(manifest) is None:
        # A present but unusable manifest is not the same as an omitted one:
        # treating it as unscoped would widen the exception to every manifest
        # in the relationship, which the repository did not record. An explicit
        # `manifest: null` is present, and is rejected for the same reason.
        problems.append(
            "a dependencies.family_exceptions entry has a manifest that is not text"
        )
        return None
    return {
        "relationship": relationship,
        "rationale": rationale,
        "review_trigger": review_trigger,
        "manifest": _text(manifest),
        "owner": _text(table.get("owner")),
    }


def _read_concordat(path: pathlib.Path, problems: list[str]) -> object:
    """Return the decoded `.concordat` document, or None with the reason recorded."""
    probe = probe_file(path)
    if probe.read_error is not None:
        problems.append(f"cannot read .concordat: {probe.read_error}")
        return None
    if not probe.present:
        return None
    try:
        return _yaml.load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, YAMLError) as error:
        problems.append(f"cannot parse .concordat: {error}")
        return None


def _dependencies_section(document: object, problems: list[str]) -> dict[str, object]:
    """Return the `.concordat` `dependencies` mapping, or an empty one.

    A `dependencies` key of another shape leaves every entry it would carry
    unreadable, so it is a problem fact rather than an empty section: treating
    it as absent would silently drop the repository's contracts, exceptions
    and bounds.

    Returns
    -------
    dict[str, object]
        The mapping under `dependencies`, or an empty mapping when absent or
        unusable.
    """
    section = (mapping(document) or {}).get("dependencies")
    if section is None:
        return {}
    table = mapping(section)
    if table is None:
        problems.append("dependencies in .concordat is not a mapping")
        return {}
    return table


def _family_exceptions(section: dict[str, object], problems: list[str]) -> list[object]:
    """Return the raw `dependencies.family_exceptions` list of `.concordat`."""
    raw = section.get("family_exceptions")
    listed = sequence(raw)
    if raw is not None and listed is None:
        problems.append("dependencies.family_exceptions in .concordat is not a list")
    return listed or []


def _list_section(
    section: dict[str, object], key: str, problems: list[str]
) -> list[object] | None:
    """Return one `.concordat` list, or report a container of another shape."""
    raw = section.get(key)
    listed = sequence(raw)
    if raw is not None and listed is None:
        problems.append(f"dependencies.{key} in .concordat is not a list")
        return None
    return listed or []


def _contract_identifier(
    item: object,
    relationships: cabc.Collection[str],
    problems: list[str],
) -> str | None:
    """Return one contracted relationship id, or report why it is unusable."""
    identifier = _text(item)
    if identifier is None or identifier not in relationships:
        problems.append(
            "dependencies.family_contracts in .concordat names the unknown "
            f"relationship {item!r}"
        )
        return None
    return identifier


def _family_contracts(
    section: dict[str, object],
    relationships: cabc.Collection[str],
    problems: list[str],
) -> list[str]:
    """Return the relationship identifiers `.concordat` contracts the repository to.

    A contract makes a relationship applicable even when discovery finds only
    some members, so a nested or renamed declaration cannot make a family
    silently inapplicable.

    Returns
    -------
    list[str]
        The known relationship identifiers, in declaration order.
    """
    listed = _list_section(section, "family_contracts", problems)
    found: list[str] = []
    for item in listed or []:
        identifier = _contract_identifier(item, relationships, problems)
        if identifier is not None and identifier not in found:
            found.append(identifier)
    return found


def _unsafe_path(path: str | None) -> bool:
    """Return whether an unmonitored path is missing or leaves the checkout."""
    if path is None or path.startswith("/"):
        return True
    return ".." in pathlib.PurePosixPath(path).parts


def _unmonitored_problem(problems: list[str]) -> None:
    """Report one unusable unmonitored-manifest entry."""
    problems.append(
        "a dependencies.unmonitored_manifests entry in .concordat needs a "
        "repository-relative path, a rationale and a review_trigger"
    )


def _unmonitored_entry(item: object, problems: list[str]) -> UnmonitoredManifest | None:
    """Return one unmonitored manifest, or report why it is unusable."""
    table = mapping(item) or {}
    path = _text(table.get("path"))
    rationale = _text(table.get("rationale"))
    review_trigger = _text(table.get("review_trigger"))
    if path is None or rationale is None:
        _unmonitored_problem(problems)
        return None
    if review_trigger is None:
        _unmonitored_problem(problems)
        return None
    if _unsafe_path(path):
        _unmonitored_problem(problems)
        return None
    return {
        "path": path,
        "rationale": rationale,
        "review_trigger": review_trigger,
    }


def _unmonitored(
    section: dict[str, object], problems: list[str]
) -> list[UnmonitoredManifest]:
    """Return manifests the repository has placed outside the audit."""
    listed = _list_section(section, "unmonitored_manifests", problems)
    return [
        fact
        for item in listed or []
        if (fact := _unmonitored_entry(item, problems)) is not None
    ]


def _git_directory(checkout: pathlib.Path) -> tuple[pathlib.Path | None, str | None]:
    """Return the checkout's Git directory, following a worktree pointer."""
    git = checkout / ".git"
    if git.is_dir():
        return git, None
    if git.is_file():
        try:
            line = git.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as error:
            return None, f"cannot read .git: {error}"
        if not line.startswith("gitdir:"):
            return None, ".git names no gitdir"
        return checkout / line.split(":", 1)[1].strip(), None
    return None, "no .git directory or worktree pointer"


def _common_git_directory(gitdir: pathlib.Path) -> pathlib.Path:
    """Return the Git directory that holds refs for a linked worktree."""
    try:
        pointer = (gitdir / "commondir").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return gitdir
    return (gitdir / pointer).resolve()


def _packed_sha(line: str, ref: str) -> str | None:
    """Return the SHA a `packed-refs` line records for *ref*, if it matches."""
    if line.startswith(("#", "^")):
        return None
    parts = line.split()
    if len(parts) != 2 or parts[1] != ref:
        return None
    return parts[0] if _SHA.match(parts[0]) else None


def _packed_ref(common: pathlib.Path, ref: str) -> str | None:
    """Return a ref's SHA from `packed-refs`, when it is recorded there."""
    try:
        lines = (common / "packed-refs").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        sha = _packed_sha(line, ref)
        if sha is not None:
            return sha
    return None


def _head(gitdir: pathlib.Path) -> tuple[str | None, str | None]:
    """Return the checkout's HEAD content, or the reason it cannot be read."""
    try:
        return (gitdir / "HEAD").read_text(encoding="utf-8").strip(), None
    except (OSError, UnicodeDecodeError) as error:
        return None, f"cannot read HEAD: {error}"


def _ref_sha(common: pathlib.Path, ref: str) -> tuple[str, str | None]:
    """Return a ref's SHA and, when it is unknown, why.

    A packed ref is consulted only when no loose ref file exists. A loose ref
    that exists but cannot be read must not fall back to an older packed
    value, which would record a different revision as the audited one.

    Returns
    -------
    tuple[str, str | None]
        The SHA and None, or the empty string and the reason it is unknown.
    """
    loose = common / ref
    if not loose.exists():
        return _packed_ref(common, ref) or "", None
    try:
        return loose.read_text(encoding="utf-8").strip(), None
    except (OSError, UnicodeDecodeError) as error:
        return "", f"cannot read {ref}: {error}"


def _revision(
    checkout: pathlib.Path,
) -> tuple[str | None, str | None, str | None]:
    """Return the checkout's HEAD revision without running repository code.

    Returns
    -------
    tuple[str | None, str | None, str | None]
        The full SHA, the symbolic ref it came from, and the reason when the
        revision is unknown. A checkout without Git metadata (a source tarball)
        is described by that reason and never guessed at.
    """
    gitdir, reason = _git_directory(checkout)
    if gitdir is None:
        return None, None, reason
    head, error = _head(gitdir)
    if head is None:
        return None, None, error
    if _SHA.match(head):
        return head, None, None
    if not head.startswith("ref:"):
        return None, None, f"HEAD is neither a SHA nor a ref: {head!r}"
    ref = head.split(":", 1)[1].strip()
    sha, reason = _ref_sha(_common_git_directory(gitdir), ref)
    if _SHA.match(sha):
        return sha, ref, None
    return None, ref, reason or f"{ref} does not name a revision"


def _relationship_packages(relationship: dict[str, object]) -> set[str]:
    """Return one relationship's member package names."""
    return {
        package
        for member in sequence(relationship.get("members")) or []
        if isinstance(package := (mapping(member) or {}).get("package"), str)
    }


def _member_package_index(
    relationships: cabc.Sequence[dict[str, object]],
) -> dict[str, set[str]]:
    """Return each relationship's member package names."""
    return {
        str(identifier): _relationship_packages(relationship)
        for relationship in relationships
        if isinstance(identifier := relationship.get("id"), str)
    }


def _member_names(
    relationships: cabc.Sequence[dict[str, object]],
    ecosystems: cabc.Collection[str],
) -> set[str]:
    """Return the member package names in *ecosystems*."""
    return {
        str(member["package"])
        for relationship in relationships
        for member in typ.cast("list[dict[str, str]]", relationship["members"])
        if member["ecosystem"] in ecosystems
    }


class EnvelopeContext(typ.NamedTuple):
    """The checkout, Dependabot configuration and problem list in force."""

    checkout: pathlib.Path
    config: ConfigFile | None
    problems: list[str]


def _collected_facts(
    context: EnvelopeContext,
    section: dict[str, object],
    relationships: cabc.Sequence[dict[str, object]],
) -> tuple[list[Declaration], list[Monitoring]]:
    """Return every Cargo and Python declaration and monitoring fact."""
    unmonitored = _unmonitored(section, context.problems)
    scope = DeclarationScope(
        _member_names(relationships, {"cargo"}),
        [fact["path"] for fact in unmonitored],
    )
    declarations, monitoring = cargo_declarations(
        context.checkout, context.config, context.problems, scope
    )
    python_edges, python_monitoring = python_declarations(
        context.checkout,
        context.config,
        context.problems,
        _member_names(relationships, {"pip", "uv"}),
    )
    return declarations + python_edges, monitoring + python_monitoring


def _exceptions(
    section: dict[str, object],
    identifiers: cabc.Collection[str],
    problems: list[str],
) -> list[RelationshipException]:
    """Return the valid recorded exceptions."""
    return [
        exception
        for item in _family_exceptions(section, problems)
        if (exception := _exception_from(item, identifiers, problems)) is not None
    ]


def _repository(checkout: pathlib.Path) -> RepositoryFacts:
    """Return the audited checkout's identity facts."""
    revision, ref, revision_reason = _revision(checkout)
    return {
        "path": ".",
        "name": None,
        "revision": revision,
        "ref": ref,
        "revision_reason": revision_reason,
    }


def build_dependency_family_envelope(
    checkout: pathlib.Path,
) -> DependencyFamilyEnvelope:
    """Build the `policy-input/dependency-family-contracts` document.

    Parameters
    ----------
    checkout:
        The repository checkout to describe.

    Returns
    -------
    DependencyFamilyEnvelope
        The declarations with their Dependabot coverage, monitoring, the
        relationship data, the repository's contracts and exceptions, its
        documented bounds and derived inputs, and every fact that could not
        be established.

    """
    problems: list[str] = []
    config = build_dependabot_envelope(checkout)["config"]
    version, relationships = _load_relationships(problems)
    identifiers = [str(relationship["id"]) for relationship in relationships]
    concordat = _read_concordat(checkout / ".concordat", problems)
    section = _dependencies_section(concordat, problems)
    context = EnvelopeContext(checkout, config, problems)
    declarations, monitoring = _collected_facts(context, section, relationships)
    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "kind": ENVELOPE_KIND,
        "repository": _repository(checkout),
        "relationships_version": version,
        "relationships": relationships,
        "family_contracts": _family_contracts(section, identifiers, problems),
        "declarations": declarations,
        "monitoring": monitoring,
        "config": config,
        "exceptions": _exceptions(section, identifiers, problems),
        "protected_bounds": protected_bounds(
            section,
            declarations,
            _member_package_index(relationships),
            problems,
        ),
        "derived_inputs": derived_inputs(checkout, section, declarations, problems),
        "unmonitored_manifests": _unmonitored(section, problems),
        "problems": problems,
    }
