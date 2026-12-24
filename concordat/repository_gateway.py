"""Read every repository of a namespace, with its `.concordat`, over GraphQL.

One query, paginated, returns the whole namespace; nothing is cloned and no
request is made per repository.
"""

from __future__ import annotations

import dataclasses
import time
import typing as typ

import requests

from .errors import ConcordatError
from .listing import connection_error

if typ.TYPE_CHECKING:
    import collections.abc as cabc

GRAPHQL_URL: typ.Final = "https://api.github.com/graphql"
# GitHub answers a large page with a transient 502 now and then.
_ATTEMPTS: typ.Final = 3
_TIMEOUT_SECONDS: typ.Final = 60
ERROR_NO_CREDENTIAL: typ.Final = (
    "A GitHub token is required to read .concordat documents; pass --token or "
    "export GITHUB_TOKEN."
)

QUERY: typ.Final = """
query($owner: String!, $cursor: String) {
  repositoryOwner(login: $owner) {
    repositories(first: 50, after: $cursor, ownerAffiliations: OWNER,
                 orderBy: {field: NAME, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        sshUrl
        isArchived
        marker: object(expression: "HEAD:.concordat") {
          ... on Blob { text isTruncated }
        }
      }
    }
  }
}
"""


@dataclasses.dataclass(frozen=True, slots=True)
class RepositoryRecord:
    """One repository and the text of its `.concordat`.

    ``text`` is ``None`` when the default branch has no document.
    ``unreadable`` says why a document that may exist could not be read.
    """

    name: str
    ssh_url: str
    archived: bool
    text: str | None = None
    unreadable: str | None = None


class RepositoryGateway(typ.Protocol):
    """Source of the repositories in a namespace."""

    def repositories(self, namespace: str) -> cabc.Sequence[RepositoryRecord]:
        """Return every repository owned by *namespace*."""


class Response(typ.Protocol):
    """The parts of an HTTP response the gateway reads."""

    status_code: int

    def json(self) -> object:
        """Return the decoded body."""


class Post(typ.Protocol):
    """An HTTP POST, as :meth:`requests.Session.post` provides it."""

    def __call__(
        self,
        url: str,
        *,
        json: object,
        headers: cabc.Mapping[str, str],
        timeout: int,
    ) -> Response:
        """Send *json* to *url*."""


def _marker(node: cabc.Mapping[str, typ.Any]) -> tuple[str | None, str | None]:
    """Return the document text of *node*, or why it cannot be read."""
    marker = node.get("marker")
    if marker is None:
        return None, None
    text = marker.get("text")
    if text is None or marker.get("isTruncated"):
        return None, ".concordat is not a readable text file"
    return text, None


def _record(node: cabc.Mapping[str, typ.Any], failure: str | None) -> RepositoryRecord:
    """Build the record for *node*, whose read failed with *failure* if given."""
    text, unreadable = (None, failure) if failure else _marker(node)
    return RepositoryRecord(
        name=node["name"],
        ssh_url=node["sshUrl"],
        archived=node["isArchived"],
        text=text,
        unreadable=unreadable,
    )


def _node_failures(errors: cabc.Sequence[cabc.Mapping[str, typ.Any]]) -> dict[int, str]:
    """Map each failed node index to its message.

    Returns
    -------
    dict[int, str]
        The messages, keyed by position in the page.

    Raises
    ------
    ConcordatError
        If an error does not belong to one repository, such as a spent rate
        limit, because the page is then incomplete.
    """
    failures: dict[int, str] = {}
    for error in errors:
        match error.get("path"):
            case ["repositoryOwner", "repositories", "nodes", int() as index, _, *_]:
                failures[index] = str(error.get("message"))
            case _:
                message = f"GitHub API error: {error.get('message')}"
                raise ConcordatError(message)
    return failures


def _owner_page(body: cabc.Mapping[str, typ.Any], namespace: str) -> dict[str, typ.Any]:
    """Return the page of repositories in *body*."""
    owner = (body.get("data") or {}).get("repositoryOwner")
    if owner is None:
        message = f"Namespace {namespace!r} was not found on GitHub."
        raise ConcordatError(message)
    return owner["repositories"]


def _page_records(
    body: cabc.Mapping[str, typ.Any], namespace: str
) -> cabc.Iterator[RepositoryRecord]:
    """Yield a record for every node of the page in *body*."""
    failures = _node_failures(body.get("errors") or ())
    for index, node in enumerate(_owner_page(body, namespace)["nodes"]):
        if node is None:
            message = f"GitHub withheld a repository of {namespace!r}."
            raise ConcordatError(message)
        yield _record(node, failures.get(index))


class GraphqlRepositoryGateway:
    """Read repositories through the GitHub GraphQL API."""

    def __init__(
        self,
        token: str | None,
        *,
        post: Post | None = None,
        sleep: cabc.Callable[[float], None] = time.sleep,
    ) -> None:
        """Prepare a gateway authenticated with *token*."""
        if not token:
            raise ConcordatError(ERROR_NO_CREDENTIAL)
        self._headers = {
            "Authorization": f"Bearer {token}",
            "User-Agent": "concordat",
        }
        self._post: Post = post or typ.cast("Post", requests.post)
        self._sleep = sleep

    def repositories(self, namespace: str) -> list[RepositoryRecord]:
        """Return every repository owned by *namespace*.

        A namespace that does not exist, or that GitHub cannot answer for in
        full, raises `ConcordatError` from the page helpers.

        Returns
        -------
        list[RepositoryRecord]
            The repositories in name order.
        """
        records: list[RepositoryRecord] = []
        cursor: str | None = None
        while True:
            body = self._send({"owner": namespace, "cursor": cursor})
            records.extend(_page_records(body, namespace))
            info = _owner_page(body, namespace)["pageInfo"]
            if not info["hasNextPage"]:
                return records
            cursor = info["endCursor"]

    def _send(self, variables: cabc.Mapping[str, object]) -> dict[str, typ.Any]:
        """Send the query, retrying a server error, and return the body."""
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                response = self._post(
                    GRAPHQL_URL,
                    json={"query": QUERY, "variables": variables},
                    headers=self._headers,
                    timeout=_TIMEOUT_SECONDS,
                )
            except requests.RequestException as error:
                raise connection_error(error) from error
            if response.status_code < 500 or attempt == _ATTEMPTS:
                break
            self._sleep(5 * attempt)
        if response.status_code != 200:
            message = f"GitHub API error: HTTP {response.status_code}"
            raise ConcordatError(message)
        return typ.cast("dict[str, typ.Any]", response.json())
