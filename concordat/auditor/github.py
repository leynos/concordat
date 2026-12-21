"""Thin GitHub REST client tailored for Auditor needs."""

from __future__ import annotations

import base64
import typing as typ

import requests

from .models import (
    BranchProtection,
    CollaboratorPermission,
    LabelState,
    RepositorySnapshot,
    RequiredPullRequestReviews,
    RequiredStatusChecks,
    TeamPermission,
    WorkflowPermissions,
)

DEFAULT_API_URL = "https://api.github.com"

#: The statuses the compare endpoint reports; anything else is not an answer.
_COMPARE_STATUSES = frozenset({"ahead", "behind", "identical", "diverged"})


class GithubError(RuntimeError):
    """Raised when the GitHub API returns a non-successful response."""


class GithubNotFoundError(GithubError):
    """Raised when the GitHub API returns a 404 for an optional resource."""


class GithubForbiddenError(GithubError):
    """Raised when the token may not read a resource (401 or 403).

    A refusal is neither presence nor absence, so a check reading one reports
    an indeterminate result rather than a pass.
    """


class GithubRateLimitError(GithubForbiddenError):
    """Raised when GitHub refuses a request because the rate limit is spent.

    GitHub answers 429, or 403 with ``X-RateLimit-Remaining: 0``. It is a
    refusal like any other, but the remedy differs: authenticate, or wait.
    """


def _is_rate_limited(response: requests.Response) -> bool:
    """Return whether *response* is GitHub refusing a spent rate limit."""
    if response.status_code == 429:
        return True
    remaining = response.headers.get("X-RateLimit-Remaining")
    return response.status_code == 403 and remaining == "0"


def _response_error(response: requests.Response, request: str) -> GithubError | None:
    """Return the error a non-successful *response* stands for, or None.

    An absence, a spent rate limit and a refusal are told apart, because
    their callers react differently: an absence may be an answer, a spent
    limit wants a token or a wait, and a refusal wants permissions.

    Returns
    -------
    GithubError | None
        The error to raise for *request*, or None when the response succeeded.
    """
    status = response.status_code
    if status == 404:
        return GithubNotFoundError(f"{request} returned 404.")
    if _is_rate_limited(response):
        return GithubRateLimitError(
            f"{request} was refused: the GitHub API rate limit is spent"
        )
    if status in {401, 403}:
        return GithubForbiddenError(f"{request} was refused: {status}")
    if status >= 400:
        return GithubError(f"{request} failed: {status} {response.text[:400]}")
    return None


class GithubClient:
    """Minimal GitHub client using the REST API."""

    def __init__(
        self,
        *,
        token: str | None,
        api_url: str = DEFAULT_API_URL,
        timeout: int = 30,
    ) -> None:
        """Configure a GitHub session scoped to the provided token.

        Without a token the session is unauthenticated, which public
        repositories answer at GitHub's lower anonymous rate limit.
        """
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/vnd.github+json",
            "User-Agent": "concordat-auditor",
        })
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"

    def repository(self, owner: str, name: str) -> RepositorySnapshot:
        """Return repository metadata used by the repository checks."""
        data = self._get_json("GET", f"/repos/{owner}/{name}")
        return RepositorySnapshot(
            owner=data["owner"]["login"],
            name=data["name"],
            default_branch=data["default_branch"],
            allow_squash_merge=bool(data.get("allow_squash_merge", False)),
            allow_merge_commit=bool(data.get("allow_merge_commit", False)),
            allow_rebase_merge=bool(data.get("allow_rebase_merge", False)),
            allow_auto_merge=bool(data.get("allow_auto_merge", False)),
            delete_branch_on_merge=bool(data.get("delete_branch_on_merge", False)),
            # An absent field is reported as drift, not assumed compliant.
            squash_merge_commit_title=str(data.get("squash_merge_commit_title") or ""),
            squash_merge_commit_message=str(
                data.get("squash_merge_commit_message") or ""
            ),
            allow_update_branch=bool(data.get("allow_update_branch", False)),
        )

    def workflow_permissions(self, owner: str, name: str) -> WorkflowPermissions:
        """Return the repository's Actions workflow permissions (RS-004).

        Reading them needs repository administration scope. A refusal or an
        absent answer is recorded, not raised, so one unreadable repository
        does not abort the audit.

        Returns
        -------
        WorkflowPermissions
            The two settings, or a record marked ``refused`` when the token may
            not read them or the repository answers 404.
        """
        try:
            data = self._get_json(
                "GET", f"/repos/{owner}/{name}/actions/permissions/workflow"
            )
        except GithubRateLimitError:
            return WorkflowPermissions(None, None, refused=True, rate_limited=True)
        except (GithubForbiddenError, GithubNotFoundError):
            return WorkflowPermissions(None, None, refused=True)
        approve = data.get("can_approve_pull_request_reviews")
        return WorkflowPermissions(
            default_workflow_permissions=data.get("default_workflow_permissions"),
            can_approve_pull_request_reviews=(
                approve if isinstance(approve, bool) else None
            ),
        )

    def branch_protection(
        self, owner: str, name: str, branch: str
    ) -> BranchProtection | None:
        """Fetch branch protection settings for the default branch."""
        try:
            data = self._get_json(
                "GET", f"/repos/{owner}/{name}/branches/{branch}/protection"
            )
        except GithubNotFoundError:
            return None
        status_checks = data.get("required_status_checks")
        reviews = data.get("required_pull_request_reviews")
        return BranchProtection(
            enforce_admins=bool(data.get("enforce_admins", {}).get("enabled", False)),
            require_signed_commits=data.get("required_signatures", {}).get(
                "enabled", None
            ),
            required_linear_history=bool(
                data.get("required_linear_history", {}).get("enabled", False)
            ),
            require_conversation_resolution=bool(
                data.get("required_conversation_resolution", {}).get("enabled", False)
            ),
            allows_deletions=bool(
                data.get("allow_deletions", {}).get("enabled", False)
            ),
            allows_force_pushes=bool(
                data.get("allow_force_pushes", {}).get("enabled", False)
            ),
            status_checks=self._parse_status_checks(status_checks),
            pull_request_reviews=self._parse_pull_request_reviews(reviews),
        )

    def teams(self, owner: str, name: str) -> tuple[TeamPermission, ...]:
        """List team permission assignments for the repository."""
        path = f"/repos/{owner}/{name}/teams"
        entries = self._paginate(path, params={"per_page": 100})
        return tuple(
            TeamPermission(slug=entry["slug"], permission=entry["permission"])
            for entry in entries
        )

    def outside_collaborators(
        self, owner: str, name: str
    ) -> tuple[CollaboratorPermission, ...]:
        """Return outside collaborators with their effective permissions."""
        path = f"/repos/{owner}/{name}/collaborators"
        entries = self._paginate(
            path, params={"per_page": 100, "affiliation": "outside"}
        )
        return tuple(
            CollaboratorPermission(
                login=entry["login"],
                permission=str(entry.get("permission", "")),
                permissions={
                    key: bool(value)
                    for key, value in entry.get("permissions", {}).items()
                    if isinstance(value, bool)
                },
            )
            for entry in entries
        )

    def labels(self, owner: str, name: str) -> tuple[LabelState, ...]:
        """Return all labels defined in the repository."""
        path = f"/repos/{owner}/{name}/labels"
        entries = self._paginate(path, params={"per_page": 100})
        return tuple(
            LabelState(
                name=entry["name"],
                color=str(entry.get("color", "")).lower(),
                description=str(entry.get("description", "")).strip(),
            )
            for entry in entries
        )

    def environment(
        self, owner: str, name: str, environment: str
    ) -> dict[str, typ.Any] | None:
        """Return one deployment environment, or None when it does not exist."""
        try:
            return self._get_json(
                "GET", f"/repos/{owner}/{name}/environments/{environment}"
            )
        except GithubNotFoundError:
            return None

    def git_commit(self, owner: str, name: str, sha: str) -> dict[str, typ.Any] | None:
        """Return the Git commit object *sha* names, or None when it names none."""
        try:
            return self._get_json("GET", f"/repos/{owner}/{name}/git/commits/{sha}")
        except GithubNotFoundError:
            return None

    def git_tag(self, owner: str, name: str, sha: str) -> dict[str, typ.Any] | None:
        """Return the annotated tag object *sha* names, or None when it names none."""
        try:
            return self._get_json("GET", f"/repos/{owner}/{name}/git/tags/{sha}")
        except GithubNotFoundError:
            return None

    def matching_refs(
        self, owner: str, name: str, namespace: str
    ) -> list[dict[str, typ.Any]]:
        """Return every ref whose name starts with *namespace* (e.g. ``tags/x/``).

        A bare-list listing, read across every page so a long namespace is not
        cut short. A namespace that matches nothing is an empty list, not an
        absence.

        Returns
        -------
        list[dict[str, typing.Any]]
            The ref objects, each with its `ref` name and target `object`.
        """
        refs: list[dict[str, typ.Any]] = []
        next_path: str | None = (
            f"/repos/{owner}/{name}/git/matching-refs/{namespace}?per_page=100"
        )
        while next_path:
            response = self._request("GET", next_path)
            refs.extend(response.json())
            next_url = response.links.get("next", {}).get("url")
            next_path = next_url.removeprefix(self.api_url) if next_url else None
        return refs

    def compare_status(self, owner: str, name: str, base: str, head: str) -> str | None:
        """Return how *head* stands to *base*, or None when either is unknown.

        GitHub reports `ahead`, `behind`, `identical` or `diverged`, from the
        head's side: `ahead` means *head* descends from *base*. A SHA that
        names no commit (404, or 422 for an unresolvable one) is None.

        Returns
        -------
        str | None
            The comparison status, or None when a revision does not exist.

        Raises
        ------
        GithubError
            When the reply carries no recognized status: that is an unusable
            answer, not an absence.
        """
        try:
            body = self._get_json(
                "GET", f"/repos/{owner}/{name}/compare/{base}...{head}?per_page=1"
            )
        except GithubNotFoundError:
            return None
        status = body.get("status")
        if not isinstance(status, str) or status not in _COMPARE_STATUSES:
            message = f"compare/{base}...{head} reported an unknown status {status!r}"
            raise GithubError(message)
        return typ.cast("str", status)

    def git_tree(
        self, owner: str, name: str, treeish: str, *, recursive: bool = False
    ) -> dict[str, typ.Any] | None:
        """Return a tree, or None when *treeish* names none.

        *treeish* may be `<commit sha>:<path>`, which names the subtree at that
        path of the commit.

        Returns
        -------
        dict[str, typing.Any] | None
            The tree object (`tree`, `truncated`), or None when it is absent.
        """
        suffix = "?recursive=1" if recursive else ""
        try:
            return self._get_json(
                "GET", f"/repos/{owner}/{name}/git/trees/{treeish}{suffix}"
            )
        except GithubNotFoundError:
            return None

    def environment_branch_policies(
        self, owner: str, name: str, environment: str
    ) -> tuple[tuple[str, str], ...]:
        """Return an environment's custom deployment branch policies.

        Returns
        -------
        tuple[tuple[str, str], ...]
            Each policy's name pattern and type (`branch` or `tag`).
        """
        path = (
            f"/repos/{owner}/{name}/environments/{environment}"
            "/deployment-branch-policies"
        )
        return tuple(
            (str(entry.get("name", "")), str(entry.get("type", "branch")))
            for entry in self._paginate_key(path, "branch_policies")
        )

    def environment_secret_names(
        self, owner: str, name: str, environment: str
    ) -> tuple[str, ...]:
        """Return the names, never the values, of an environment's secrets."""
        path = f"/repos/{owner}/{name}/environments/{environment}/secrets"
        return tuple(
            str(entry["name"]) for entry in self._paginate_key(path, "secrets")
        )

    def repository_secret_names(self, owner: str, name: str) -> tuple[str, ...]:
        """Return the names, never the values, of the repository's Actions secrets."""
        path = f"/repos/{owner}/{name}/actions/secrets"
        return tuple(
            str(entry["name"]) for entry in self._paginate_key(path, "secrets")
        )

    def workflow_texts(self, owner: str, name: str) -> tuple[str, ...]:
        """Return the text of every root workflow file on the default branch."""
        try:
            listing = self._request(
                "GET", f"/repos/{owner}/{name}/contents/.github/workflows"
            ).json()
        except GithubNotFoundError:
            return ()
        texts = []
        for entry in listing:
            if entry.get("type") != "file" or not str(entry.get("name", "")).endswith((
                ".yml",
                ".yaml",
            )):
                continue
            body = self._get_json(
                "GET", f"/repos/{owner}/{name}/contents/{entry['path']}"
            )
            texts.append(
                base64.b64decode(body.get("content", "")).decode("utf-8", "replace")
            )
        return tuple(texts)

    # Internal helpers -------------------------------------------------

    def _get_json(self, method: str, path: str) -> dict[str, typ.Any]:
        """Send one request and return its decoded JSON body."""
        response = self._request(method, path)
        return response.json()

    def _request(self, method: str, path: str) -> requests.Response:
        """Send one request, raising on a refusal, an absence or a failure."""
        url = f"{self.api_url}{path}"
        response = self.session.request(method, url, timeout=self.timeout)
        error = _response_error(response, f"{method} {path}")
        if error is not None:
            raise error
        return response

    def _paginate(
        self, path: str, *, params: dict[str, typ.Any] | None = None
    ) -> typ.Iterable[dict[str, typ.Any]]:
        """Yield every entry of a bare-list listing across its pages."""
        url = f"{self.api_url}{path}"
        next_url: str | None = url
        next_params = params
        while next_url:
            response = self.session.get(
                next_url, params=next_params, timeout=self.timeout
            )
            if response.status_code >= 400:
                detail = response.text[:400]
                message = f"GET {next_url} failed: {response.status_code} {detail}"
                raise GithubError(message)
            yield from response.json()
            next_url = response.links.get("next", {}).get("url")
            next_params = None

    def _paginate_key(self, path: str, key: str) -> list[dict[str, typ.Any]]:
        """Collect a list the API wraps in an object, across every page.

        The secret and branch-policy listings return `{"total_count": n,
        key: [...]}` rather than a bare list, so `_paginate` cannot serve
        them; a first page alone would miss an entry on page two.

        Returns
        -------
        list[dict[str, typing.Any]]
            Every entry under *key*, in page order.
        """
        items: list[dict[str, typ.Any]] = []
        next_path: str | None = f"{path}?per_page=100"
        while next_path:
            response = self._request("GET", next_path)
            items.extend(response.json().get(key, []))
            next_url = response.links.get("next", {}).get("url")
            next_path = next_url.removeprefix(self.api_url) if next_url else None
        return items

    @staticmethod
    def _parse_status_checks(
        payload: dict[str, typ.Any] | None,
    ) -> RequiredStatusChecks | None:
        """Read the required status checks, or None when unset."""
        if not payload:
            return None
        contexts = payload.get("contexts") or []
        return RequiredStatusChecks(
            strict=bool(payload.get("strict", False)),
            contexts=tuple(str(ctx) for ctx in contexts),
        )

    @staticmethod
    def _parse_pull_request_reviews(
        payload: dict[str, typ.Any] | None,
    ) -> RequiredPullRequestReviews | None:
        """Read the review requirements, or None when unset."""
        if not payload:
            return None
        return RequiredPullRequestReviews(
            required_approvals=int(payload.get("required_approving_review_count", 0)),
            dismiss_stale_reviews=bool(payload.get("dismiss_stale_reviews", False)),
            require_code_owner_reviews=bool(
                payload.get("require_code_owner_reviews", False)
            ),
        )
