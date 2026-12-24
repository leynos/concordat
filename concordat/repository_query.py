"""Answer `concordat ls` questions from the declarations in `.concordat`."""

from __future__ import annotations

import dataclasses
import json
import typing as typ
from itertools import starmap

from .languages import Manifest, ManifestError, parse_manifest, surface_conflict

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .repository_gateway import RepositoryGateway, RepositoryRecord

type OutputFormat = typ.Literal["url", "name", "json"]


@dataclasses.dataclass(frozen=True, slots=True)
class Query:
    """The filters of one listing."""

    enrolled: bool = False
    languages: tuple[str, ...] = ()
    undeclared: bool = False

    @property
    def enrolled_only(self) -> bool:
        """Whether only enrolled, unarchived repositories can match."""
        return self.enrolled or self.undeclared

    def excludes(self, manifest: Manifest) -> bool:
        """Return whether *manifest* is outside the enrolment filter."""
        return self.enrolled_only and not manifest.enrolled

    def matches(self, manifest: Manifest) -> bool:
        """Return whether *manifest* passes the language filters."""
        if self.undeclared:
            return manifest.primary is None
        if not self.languages:
            return True
        return any(name in manifest.languages for name in self.languages)


@dataclasses.dataclass(frozen=True, slots=True)
class Answer:
    """The matching repositories and whatever makes the answer doubtful."""

    matches: tuple[tuple[RepositoryRecord, Manifest], ...]
    problems: tuple[str, ...]


def _problem(manifest: Manifest, query: Query, *, archived: bool) -> str | None:
    """Return what is wrong with a readable declaration, if anything."""
    if conflict := surface_conflict(manifest):
        return conflict
    lacks_language = manifest.enrolled and not archived and manifest.primary is None
    if query.languages and lacks_language:
        return "enrolled, but declares no language.primary"
    return None


def _read_declaration(record: RepositoryRecord) -> tuple[Manifest | None, str | None]:
    """Return the repository's declaration, or why it has none to judge."""
    if record.unreadable:
        return None, f"cannot read: {record.unreadable}"
    if record.text is None:
        return Manifest(), None
    try:
        return parse_manifest(record.text), None
    except ManifestError as error:
        return None, f"malformed .concordat: {error}"


def _judge(
    record: RepositoryRecord, query: Query
) -> tuple[Manifest | None, str | None]:
    """Return the declaration if the repository matches, and any problem."""
    if query.enrolled_only and record.archived:
        return None, None
    manifest, failure = _read_declaration(record)
    if manifest is None:
        return None, failure
    if query.excludes(manifest):
        return None, None
    problem = _problem(manifest, query, archived=record.archived)
    return (manifest if query.matches(manifest) else None), problem


def query_repositories(
    namespaces: cabc.Sequence[str], query: Query, gateway: RepositoryGateway
) -> Answer:
    """Answer *query* for the repositories of *namespaces*.

    A document that is unreadable or malformed never drops out silently: it is
    reported as a problem, as is any reason the answer may be incomplete.

    Returns
    -------
    Answer
        The matches, in namespace then name order, and the problems.
    """
    matches: list[tuple[RepositoryRecord, Manifest]] = []
    problems: list[str] = []
    for namespace in namespaces:
        for record in gateway.repositories(namespace):
            manifest, problem = _judge(record, query)
            if problem:
                problems.append(f"{namespace}/{record.name}: {problem}")
            if manifest is not None:
                matches.append((record, manifest))
    return Answer(tuple(matches), tuple(problems))


def _entry(record: RepositoryRecord, manifest: Manifest) -> dict[str, object]:
    """Return the JSON object describing one repository."""
    surfaces = manifest.rust_surfaces
    return {
        "name": record.name,
        "url": record.ssh_url,
        "primary": manifest.primary,
        "others": list(manifest.others),
        "rust_surfaces": None
        if surfaces is None
        else [{"path": item.path, "role": item.role} for item in surfaces],
    }


def render(answer: Answer, output_format: OutputFormat) -> list[str]:
    """Return the lines that present *answer* in *output_format*.

    Returns
    -------
    list[str]
        One line per repository, or a single JSON document.
    """
    match output_format:
        case "json":
            return [json.dumps(list(starmap(_entry, answer.matches)), indent=2)]
        case "name":
            return [record.name for record, _ in answer.matches]
        case _:
            return [record.ssh_url for record, _ in answer.matches]
