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
            if query.enrolled_only and record.archived:
                continue
            label = f"{namespace}/{record.name}"
            if record.unreadable:
                problems.append(f"{label}: cannot read: {record.unreadable}")
                continue
            try:
                manifest = (
                    Manifest() if record.text is None else parse_manifest(record.text)
                )
            except ManifestError as error:
                problems.append(f"{label}: malformed .concordat: {error}")
                continue
            if query.enrolled_only and not manifest.enrolled:
                continue
            if problem := _problem(manifest, query, archived=record.archived):
                problems.append(f"{label}: {problem}")
            if query.matches(manifest):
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
