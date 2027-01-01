"""GitHub API client construction and repository provisioning.

This module owns the calls concordat makes against the GitHub API when an
estate repository must be created, and the translation of github3's
authentication failures into the estate error taxonomy. It knows nothing
about git, the estate-init decision flow, or :mod:`concordat.estate`.
"""

from __future__ import annotations

import types
import typing as typ

import github3

# Imported explicitly so the `github3.orgs.Organization` hints below resolve.
import github3.orgs
from github3 import exceptions as github3_exceptions

from .estate_errors import (
    GitHubAuthenticationError,
    GitHubClientInitializationError,
    GitHubOrganizationAuthenticationError,
    GitHubRepositoryAuthenticationError,
    GitHubRepositoryCreationAuthenticationError,
    MissingGitHubTokenError,
    RepositoryCreationPermissionError,
    RepositoryUnreachableError,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc

# Both creation paths must offer the same repository, so the options they share
# are declared once here and unpacked at each call site, leaving only the name
# path-specific. The proxy keeps the shared mapping immutable.
_REPOSITORY_OPTIONS: cabc.Mapping[str, object] = types.MappingProxyType({
    "private": True,
    "auto_init": False,
    "description": "Platform standards repository managed by concordat",
})

# github3 raises a 401 as `AuthenticationFailed` and a 403 as `ForbiddenError`;
# they are siblings rather than one deriving from the other, so both must be
# named to translate a rejected call into the estate taxonomy.
_REJECTED = (
    github3_exceptions.AuthenticationFailed,
    github3_exceptions.ForbiddenError,
)


def _build_client(
    token: str | None,
    client_factory: typ.Callable[[str | None], github3.GitHub] | None = None,
) -> github3.GitHub:
    """Return an authenticated GitHub client from *client_factory* or *token*."""
    if client_factory:
        client = client_factory(token)
        if client is None:
            raise GitHubClientInitializationError
        return client

    if not token:
        raise MissingGitHubTokenError

    return github3.GitHub(token=token)


def _create_repository(
    client: github3.GitHub,
    owner: str,
    name: str,
) -> None:
    """Create a repository in an organization or for the authenticated user."""
    org = _find_organization(client, owner)
    if org:
        _create_organization_repository(org, owner, name)
        return
    _create_personal_repository(client, owner, name)


def _find_organization(
    client: github3.GitHub,
    owner: str,
) -> github3.orgs.Organization | None:
    """Return the named organization or None; translate auth failures to errors."""
    try:
        return client.organization(owner)
    except github3_exceptions.NotFoundError:
        return None
    except _REJECTED as error:
        raise GitHubOrganizationAuthenticationError(owner) from error


def _create_organization_repository(
    org: github3.orgs.Organization,
    owner: str,
    name: str,
) -> None:
    """Create *name* inside the *owner* organization."""
    try:
        org.create_repository(name, **_REPOSITORY_OPTIONS)
    except _REJECTED as error:
        raise GitHubRepositoryCreationAuthenticationError(owner, name) from error


def _create_personal_repository(
    client: github3.GitHub,
    owner: str,
    name: str,
) -> None:
    """Create *name* for the authenticated user, who must be *owner*."""
    try:
        user = client.me()
    except _REJECTED as error:
        # Identifying the authenticated user is as much a credentialed call as
        # creating the repository, so a 401 or 403 here must not escape raw.
        raise GitHubAuthenticationError from error
    if not user or user.login != owner:
        raise RepositoryCreationPermissionError(owner)
    try:
        client.create_repository(name, **_REPOSITORY_OPTIONS)
    except _REJECTED as error:
        raise GitHubRepositoryAuthenticationError from error


type ClientFactory = typ.Callable[[str | None], github3.GitHub]


class RepositoryGateway:
    """Reuse a lazy GitHub connection within one provisioning request."""

    def __init__(self, token: str | None, factory: ClientFactory | None = None) -> None:
        """Defer authentication until the remote actually needs GitHub."""
        self._token = token
        self._factory = factory
        self._client: github3.GitHub | None = None

    def _connection(self) -> github3.GitHub:
        """Return the authenticated connection, creating it on first use."""
        self.authenticate()
        if self._client is None:
            raise GitHubClientInitializationError
        return self._client

    def authenticate(self) -> None:
        """Validate credentials before asking the operator to confirm."""
        if self._client is None:
            self._client = _build_client(self._token, self._factory)
            self._token = None
            self._factory = None

    def exists(self, repo_url: str, owner: str, name: str) -> bool:
        """Translate a missing repository and distinguish rejected calls."""
        client = self._connection()
        try:
            return bool(client.repository(owner, name))
        except github3_exceptions.NotFoundError:
            return False
        except _REJECTED as error:
            raise GitHubAuthenticationError from error
        except github3_exceptions.GitHubException as error:
            raise RepositoryUnreachableError(repo_url) from error

    def create(self, owner: str, name: str) -> None:
        """Provision the approved private repository."""
        _create_repository(self._connection(), owner, name)
