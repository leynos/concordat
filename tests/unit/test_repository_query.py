"""Tests for querying declarations, through injected gateways."""

from __future__ import annotations

import json
import typing as typ

import pytest

from concordat.errors import ConcordatError
from concordat.repository_gateway import GraphqlRepositoryGateway, RepositoryRecord
from concordat.repository_query import Query, query_repositories, render

if typ.TYPE_CHECKING:
    import collections.abc as cabc


def _record(
    name: str,
    text: str | None,
    *,
    archived: bool = False,
    unreadable: str | None = None,
) -> RepositoryRecord:
    """Build a repository record."""
    url = f"git@github.com:acme/{name}.git"
    return RepositoryRecord(name, url, archived, text, unreadable)


ENROLLED = "enrolled: true\n"
RECORDS = (
    _record("primary", f"{ENROLLED}language:\n  primary: rust\n"),
    _record("other", f"{ENROLLED}language:\n  primary: python\n  others: [rust]\n"),
    _record("undeclared", ENROLLED),
    _record("malformed", "enrolled: ["),
    _record("unreadable", None, unreadable="forbidden"),
    _record("archived", ENROLLED, archived=True),
    _record("disenrolled", "enrolled: false\nlanguage:\n  primary: rust\n"),
    _record("unmarked", None),
)


class _Gateway:
    """Serve fixed records."""

    def __init__(self, records: cabc.Sequence[RepositoryRecord] = RECORDS) -> None:
        """Hold the records to serve."""
        self.records = records

    def repositories(self, namespace: str) -> cabc.Sequence[RepositoryRecord]:
        """Return the fixed records."""
        assert namespace == "acme"
        return self.records


def _names(query: Query) -> tuple[list[str], list[str]]:
    """Return the matching names and the names with problems."""
    answer = query_repositories(["acme"], query, _Gateway())
    problems = [line.split(":")[0].removeprefix("acme/") for line in answer.problems]
    return render(answer, "name"), problems


@pytest.mark.parametrize(
    ("query", "matches", "problems"),
    [
        (
            Query(enrolled=True, languages=("rust",)),
            ["primary", "other"],
            ["undeclared", "malformed", "unreadable"],
        ),
        (
            Query(languages=("rust",)),
            ["primary", "other", "disenrolled"],
            ["undeclared", "malformed", "unreadable"],
        ),
        (
            Query(enrolled=True, languages=("go", "python")),
            ["other"],
            ["undeclared", "malformed", "unreadable"],
        ),
        (Query(undeclared=True), ["undeclared"], ["malformed", "unreadable"]),
        (
            Query(enrolled=True),
            ["primary", "other", "undeclared"],
            ["malformed", "unreadable"],
        ),
    ],
)
def test_query_filters_and_reports(
    query: Query, matches: list[str], problems: list[str]
) -> None:
    """Each filter selects from declarations and names what it cannot judge."""
    assert _names(query) == (matches, problems)


@pytest.mark.parametrize(
    "language",
    [
        "  rust:\n    surfaces:\n      - path: Cargo.toml\n",
        "  primary: rust\n  rust:\n    surfaces: []\n",
    ],
)
def test_query_reports_a_surface_conflict(language: str) -> None:
    """A declaration that contradicts itself is named, undeclared or not."""
    record = _record("torn", f"{ENROLLED}language:\n{language}")

    answer = query_repositories(["acme"], Query(undeclared=True), _Gateway([record]))

    assert [line.split(":")[0] for line in answer.problems] == ["acme/torn"]


def test_render_json_gives_the_declaration() -> None:
    """JSON carries the languages and the declared surfaces."""
    answer = query_repositories(["acme"], Query(languages=("python",)), _Gateway())

    (document,) = render(answer, "json")

    assert json.loads(document) == [
        {
            "name": "other",
            "url": "git@github.com:acme/other.git",
            "primary": "python",
            "others": ["rust"],
            "rust_surfaces": None,
        }
    ]


class _Response:
    """A canned HTTP response."""

    def __init__(self, body: object, status_code: int = 200) -> None:
        """Hold the body and status."""
        self.body = body
        self.status_code = status_code

    def json(self) -> object:
        """Return the body."""
        return self.body


def _page(
    nodes: list[object], *, cursor: str | None = None, errors: object = None
) -> _Response:
    """Build one page of the query's answer."""
    info = {"hasNextPage": cursor is not None, "endCursor": cursor}
    owner = {"repositories": {"pageInfo": info, "nodes": nodes}}
    body: dict[str, object] = {"data": {"repositoryOwner": owner}}
    if errors:
        body["errors"] = errors
    return _Response(body)


def _node(name: str, marker: object) -> dict[str, object]:
    """Build one repository node."""
    return {"name": name, "sshUrl": f"u/{name}", "isArchived": False, "marker": marker}


def _gateway(*responses: _Response) -> tuple[GraphqlRepositoryGateway, list[object]]:
    """Return a gateway that replays *responses*, and the requests it sent."""
    pending = list(responses)
    sent: list[object] = []

    def post(url: str, **kwargs: object) -> _Response:
        """Record the request and answer with the next response."""
        sent.append(kwargs["json"])
        return pending.pop(0)

    return GraphqlRepositoryGateway("t", post=post, sleep=lambda _: None), sent


def test_gateway_follows_pages_and_marks_unreadable_documents() -> None:
    """Pagination is the only reason for a second request."""
    error = {
        "message": "no access",
        "path": ["repositoryOwner", "repositories", "nodes", 1, "marker"],
    }
    gateway, sent = _gateway(
        _page(
            [_node("a", {"text": "x: 1", "isTruncated": False}), _node("b", None)],
            cursor="next",
            errors=[error],
        ),
        _Response({}, status_code=502),
        _page([_node("c", {}), _node("d", None)]),
    )

    records = gateway.repositories("acme")

    assert [(r.name, r.text, r.unreadable is not None) for r in records] == [
        ("a", "x: 1", False),
        ("b", None, True),
        ("c", None, True),
        ("d", None, False),
    ]
    assert len(sent) == 3


@pytest.mark.parametrize(
    "response",
    [
        _Response({"errors": [{"message": "rate limited"}]}),
        _Response({"data": {"repositoryOwner": None}}),
        _Response({}, status_code=401),
    ],
)
def test_gateway_fails_when_the_answer_is_incomplete(response: _Response) -> None:
    """A namespace that cannot be read in full is an error."""
    gateway, _ = _gateway(response)

    with pytest.raises(ConcordatError):
        gateway.repositories("acme")


def test_gateway_requires_a_token() -> None:
    """GraphQL does not answer anonymous requests."""
    with pytest.raises(ConcordatError):
        GraphqlRepositoryGateway(None)
