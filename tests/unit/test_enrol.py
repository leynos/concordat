"""Unit tests for concordat enrolment helpers."""

from __future__ import annotations

import pathlib
import typing as typ
from contextlib import suppress

import pygit2
import pytest
from ruamel.yaml import YAML

from concordat.enrol import (
    COMMIT_MESSAGE,
    CONCORDAT_FILENAME,
    DISENROL_COMMIT_MESSAGE,
    ConcordatError,
    _platform_pr_result,
    _slug_with_owner_guard,
    disenrol_repositories,
    enrol_repositories,
)
from concordat.platform_standards import (
    PlatformStandardsConfig,
    PlatformStandardsResult,
)

if typ.TYPE_CHECKING:
    from tests.conftest import GitRepo
else:
    GitRepo = typ.Any  # pragma: no cover - runtime fallback for type hints


def _load_yaml(path: pathlib.Path) -> dict[str, object]:
    """Load the YAML document at ``path`` into a plain dict."""
    path = pathlib.Path(path)
    parser = YAML(typ="safe")
    parser.version = (1, 2)
    parser.default_flow_style = False
    with path.open("r", encoding="utf-8") as handle:
        data = parser.load(handle)
    return dict(data)


def _set_origin(remote_repo: pygit2.Repository, url: str) -> None:
    """Point the ``origin`` remote of ``remote_repo`` at ``url``, replacing any."""
    with suppress(KeyError):
        remote_repo.remotes.delete("origin")
    remote_repo.remotes.create("origin", url)


def _platform_config() -> PlatformStandardsConfig:
    """Return a platform-standards config for the example platform repository."""
    return PlatformStandardsConfig(
        repo_url="git@github.com:example/platform-standards.git",
    )


def test_slug_with_owner_guard_skips_check_without_owner() -> None:
    """Slug guard leaves slug untouched when owner enforcement disabled."""
    slug = _slug_with_owner_guard("alpha/example", None, "repo")

    assert slug == "alpha/example"


def test_slug_with_owner_guard_respects_owner() -> None:
    """Slug guard enforces owner comparisons case-insensitively."""
    slug = _slug_with_owner_guard("Alpha/example", "alpha", "repo")

    assert slug == "Alpha/example"


def test_slug_with_owner_guard_requires_slug_when_owner_set() -> None:
    """Owner checks require a resolvable slug."""
    with pytest.raises(ConcordatError):
        _slug_with_owner_guard(None, "alpha", "repo")


def test_slug_with_owner_guard_rejects_malformed_slug() -> None:
    """Owner enforcement rejects slugs lacking the owner/repo format."""
    with pytest.raises(ConcordatError) as caught:
        _slug_with_owner_guard("not-an-owner", "alpha", "repo")

    assert "Expected format" in str(caught.value)


def test_enrol_creates_document_and_commit(git_repo: GitRepo) -> None:
    """Create the enrolment file and record a commit."""
    outcomes = enrol_repositories([str(git_repo.path)])
    outcome = outcomes[0]

    assert outcome.created is True
    assert outcome.committed is True
    assert outcome.pushed is False

    document_path = git_repo.path / CONCORDAT_FILENAME
    assert document_path.exists()
    assert _load_yaml(document_path) == {"enrolled": True}

    commit = git_repo.repository[git_repo.repository.head.target]
    assert isinstance(commit, pygit2.Commit)
    assert commit.message == COMMIT_MESSAGE


def test_enrol_is_idempotent(git_repo: GitRepo) -> None:
    """Re-enrolling a repository performs no additional work."""
    first_outcome = enrol_repositories([str(git_repo.path)])[0]
    assert first_outcome.created is True

    original_head = git_repo.repository.head.target
    second_outcome = enrol_repositories([str(git_repo.path)])[0]

    assert second_outcome.created is False
    assert second_outcome.committed is False
    assert second_outcome.pushed is False
    assert git_repo.repository.head.target == original_head


def test_enrol_force_still_opens_platform_pr(
    git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Already-enrolled repos can still be added to the estate inventory via PR."""
    enrol_repositories([str(git_repo.path)])
    _set_origin(git_repo.repository, "git@github.com:test-owner/test-repo.git")

    config = _platform_config()
    expected = PlatformStandardsResult(
        created=True,
        branch="concordat/enrol/test-owner-test-repo",
        pr_url="https://example.com/pr/1",
        message="opened platform-standards PR",
    )

    called: list[tuple[str, PlatformStandardsConfig]] = []

    def fake_ensure(
        repo_slug: str,
        *,
        config: PlatformStandardsConfig,
    ) -> PlatformStandardsResult:
        """Record the call and return the expected platform PR result."""
        called.append((repo_slug, config))
        return expected

    monkeypatch.setattr("concordat.enrol.ensure_repository_pr", fake_ensure)

    outcome = enrol_repositories(
        [str(git_repo.path)],
        platform_standards=config,
        github_owner="test-owner",
        force=True,
    )[0]

    assert outcome.created is False
    assert outcome.committed is False
    assert outcome.pushed is False
    assert outcome.platform_pr == expected
    assert called == [("test-owner/test-repo", config)]
    assert "merge" in outcome.render()


def test_enrol_requires_repository() -> None:
    """The command requires at least one repository."""
    with pytest.raises(ConcordatError):
        enrol_repositories([])


def test_enrol_remote_repository_pushes(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Remote repositories trigger a push after enrolment."""
    pushed: list[bool] = []

    def fake_clone(*args: object, **kwargs: object) -> object:
        """Return the local test repository in place of a network clone."""
        return git_repo.repository

    def fake_push(repository: object, callbacks: object) -> None:
        """Record that the document push was attempted."""
        pushed.append(True)

    monkeypatch.setattr("concordat.enrol.pygit2.clone_repository", fake_clone)
    monkeypatch.setattr("concordat.enrol._push_document", fake_push)

    outcomes = enrol_repositories(["git@github.com:example/repo.git"])

    assert outcomes[0].created is True
    assert outcomes[0].pushed is True
    assert pushed == [True]


def test_enrol_repositories_enforces_github_owner(git_repo: GitRepo) -> None:
    """Repositories outside the estate owner are rejected."""
    _set_origin(git_repo.repository, "git@github.com:alpha/example.git")

    with pytest.raises(ConcordatError) as caught:
        enrol_repositories([str(git_repo.path)], github_owner="bravo")

    assert "github_owner" in str(caught.value)


def test_enrol_repositories_require_slug_for_owner_guard(git_repo: GitRepo) -> None:
    """Owner enforcement requires a resolvable GitHub slug."""
    with suppress(KeyError):
        git_repo.repository.remotes.delete("origin")

    with pytest.raises(ConcordatError) as caught:
        enrol_repositories([str(git_repo.path)], github_owner="alpha")

    assert "GitHub slug" in str(caught.value)


def test_enrol_repositories_accept_matching_owner(git_repo: GitRepo) -> None:
    """Case-insensitive owner matches succeed."""
    _set_origin(git_repo.repository, "git@github.com:Example/demo.git")

    outcome = enrol_repositories([str(git_repo.path)], github_owner="example")[0]

    assert outcome.created is True


def test_platform_pr_result_skips_without_config() -> None:
    """Platform PR helper skips work when no config provided."""
    result = _platform_pr_result("example/repo", None)

    assert result is None


def test_platform_pr_result_requires_slug() -> None:
    """Platform PR helper fails fast when slug missing."""
    config = _platform_config()

    result = _platform_pr_result(None, config)

    assert result == PlatformStandardsResult(
        created=False,
        branch=None,
        pr_url=None,
        message="unable to determine GitHub slug",
    )


def test_platform_pr_result_returns_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """Successful ensure_repository_pr result is surfaced."""
    config = _platform_config()
    expected = PlatformStandardsResult(
        created=True,
        branch="feature/concordat",
        pr_url="https://github.com/example/platform/pull/1",
        message="opened",
    )

    def fake_ensure(
        repo_slug: str,
        *,
        config: PlatformStandardsConfig,
    ) -> PlatformStandardsResult:
        """Check the slug and config are passed through, then return the result."""
        assert repo_slug == "example/repo"
        assert config is config_obj
        return expected

    config_obj = config
    monkeypatch.setattr("concordat.enrol.ensure_repository_pr", fake_ensure)

    result = _platform_pr_result("example/repo", config_obj)

    assert result is expected


def test_platform_pr_result_coerces_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Errors from ensure_repository_pr are converted to results."""
    config = _platform_config()

    def fake_ensure(*args: object, **kwargs: object) -> PlatformStandardsResult:
        """Raise a ConcordatError so the helper must convert it to a result."""
        raise ConcordatError("boom")

    monkeypatch.setattr("concordat.enrol.ensure_repository_pr", fake_ensure)

    result = _platform_pr_result("example/repo", config)

    assert result == PlatformStandardsResult(
        created=False,
        branch=None,
        pr_url=None,
        message="boom",
    )


def test_disenrol_updates_document_and_commit(git_repo: GitRepo) -> None:
    """Disenrolment flips the flag and records a commit."""
    enrol_repositories([str(git_repo.path)])

    outcomes = disenrol_repositories([str(git_repo.path)])
    outcome = outcomes[0]

    assert outcome.updated is True
    assert outcome.missing_document is False
    assert outcome.committed is True
    assert outcome.pushed is False
    assert outcome.platform_pr is None

    document_path = git_repo.path / CONCORDAT_FILENAME
    data = _load_yaml(document_path)
    assert data["enrolled"] is False

    commit = git_repo.repository[git_repo.repository.head.target]
    assert isinstance(commit, pygit2.Commit)
    assert commit.message == DISENROL_COMMIT_MESSAGE


def test_disenrol_is_idempotent(git_repo: GitRepo) -> None:
    """Repeated disenrolment performs no additional work."""
    enrol_repositories([str(git_repo.path)])

    first_outcome = disenrol_repositories([str(git_repo.path)])[0]
    assert first_outcome.updated is True
    assert first_outcome.missing_document is False

    original_head = git_repo.repository.head.target
    second_outcome = disenrol_repositories([str(git_repo.path)])[0]

    assert second_outcome.updated is False
    assert second_outcome.missing_document is False
    assert second_outcome.committed is False
    assert second_outcome.pushed is False
    assert git_repo.repository.head.target == original_head


def test_disenrol_requires_existing_document(git_repo: GitRepo) -> None:
    """A repository must be enrolled before it can be disenrolled."""
    with pytest.raises(ConcordatError):
        disenrol_repositories([str(git_repo.path)])


def test_disenrol_remote_repository_pushes(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Remote repositories trigger a push after disenrolment."""
    enrol_repositories([str(git_repo.path)])

    pushed: list[bool] = []

    def fake_clone(*args: object, **kwargs: object) -> object:
        """Return the local test repository in place of a network clone."""
        return git_repo.repository

    def fake_push(repository: object, callbacks: object) -> None:
        """Record that the document push was attempted."""
        pushed.append(True)

    monkeypatch.setattr("concordat.enrol.pygit2.clone_repository", fake_clone)
    monkeypatch.setattr("concordat.enrol._push_document", fake_push)

    outcomes = disenrol_repositories(["git@github.com:example/repo.git"])

    assert outcomes[0].updated is True
    assert outcomes[0].missing_document is False
    assert outcomes[0].pushed is True
    assert pushed == [True]


def test_disenrol_can_open_platform_removal_pr(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disenrolment can remove a repo from the platform inventory via PR."""
    enrol_repositories([str(git_repo.path)])
    _set_origin(git_repo.repository, "git@github.com:test-owner/sample.git")

    expected = PlatformStandardsResult(
        created=True,
        branch="concordat/disenrol/test-owner-sample",
        pr_url="https://example.com/pr/1",
        message="opened platform-standards PR",
    )

    def fake_remove_pr(*args: object, **kwargs: object) -> PlatformStandardsResult:
        """Return the expected removal PR result without contacting GitHub."""
        return expected

    monkeypatch.setattr(
        "concordat.enrol.ensure_repository_removal_pr",
        fake_remove_pr,
    )

    outcomes = disenrol_repositories(
        [str(git_repo.path)],
        platform_standards=_platform_config(),
        github_owner="test-owner",
    )

    assert outcomes[0].platform_pr == expected


def test_disenrollment_outcome_render_missing_document_without_platform_pr() -> None:
    """Render output for missing-document disenrolment without platform PR."""
    from concordat.enrol import DisenrollmentOutcome

    outcome = DisenrollmentOutcome(
        repository="git@github.com:test-owner/sample.git",
        location=pathlib.Path("/tmp/sample"),  # ruff: ignore[hardcoded-temp-file]
        updated=False,
        missing_document=True,
        committed=False,
        pushed=False,
        platform_pr=None,
    )

    rendered = outcome.render()
    assert isinstance(rendered, str)
    assert "missing .concordat" in rendered


def test_disenrollment_outcome_render_missing_document_with_platform_pr() -> None:
    """Render output for missing-document disenrolment with platform PR."""
    from concordat.enrol import DisenrollmentOutcome

    expected_pr = PlatformStandardsResult(
        created=True,
        branch="concordat/disenrol/test-owner-sample",
        pr_url="https://github.example.com/pr/1",
        message="opened platform-standards PR",
    )

    outcome = DisenrollmentOutcome(
        repository="git@github.com:test-owner/sample.git",
        location=pathlib.Path("/tmp/sample"),  # ruff: ignore[hardcoded-temp-file]
        updated=False,
        missing_document=True,
        committed=False,
        pushed=False,
        platform_pr=expected_pr,
    )

    rendered = outcome.render()
    assert isinstance(rendered, str)
    assert "missing .concordat" in rendered
    assert expected_pr.pr_url is not None
    assert expected_pr.pr_url in rendered


def test_disenrollment_outcome_render_already_disenrolled_with_platform_pr() -> None:
    """Render output for an already-disenrolled repo that still has a platform PR."""
    from concordat.enrol import DisenrollmentOutcome

    expected_pr = PlatformStandardsResult(
        created=True,
        branch="concordat/disenrol/test-owner-sample",
        pr_url="https://github.example.com/pr/1",
        message="opened platform-standards PR",
    )

    outcome = DisenrollmentOutcome(
        repository="git@github.com:test-owner/sample.git",
        location=pathlib.Path("/tmp/sample"),  # ruff: ignore[hardcoded-temp-file]
        updated=False,
        missing_document=False,
        committed=False,
        pushed=False,
        platform_pr=expected_pr,
    )

    rendered = outcome.render()
    assert isinstance(rendered, str)
    assert "already disenrolled" in rendered
    assert expected_pr.pr_url is not None
    assert expected_pr.pr_url in rendered


def test_disenrollment_outcome_render_normal_disenrolment_with_platform_pr() -> None:
    """Render output for a normal disenrolment that also opens a platform PR."""
    from concordat.enrol import DisenrollmentOutcome

    expected_pr = PlatformStandardsResult(
        created=True,
        branch="concordat/disenrol/test-owner-sample",
        pr_url="https://github.example.com/pr/1",
        message="opened platform-standards PR",
    )

    outcome = DisenrollmentOutcome(
        repository="git@github.com:test-owner/sample.git",
        location=pathlib.Path("/tmp/sample"),  # ruff: ignore[hardcoded-temp-file]
        updated=True,
        missing_document=False,
        committed=True,
        pushed=True,
        platform_pr=expected_pr,
    )

    rendered = outcome.render()
    assert isinstance(rendered, str)
    assert "updated .concordat" in rendered
    assert expected_pr.pr_url is not None
    assert expected_pr.pr_url in rendered
    assert "committed" in rendered
    assert "pushed" in rendered


@pytest.mark.parametrize("flag", ["", "enrolled: false\n", 'enrolled: "true"\n'])
def test_enrol_preserves_settings(git_repo: GitRepo, flag: str) -> None:
    """Retain repository policy and comments when setting the boolean flag."""
    path = git_repo.path / CONCORDAT_FILENAME
    path.write_text(
        f"{flag}# Only govern the shim\n"
        "language:\n  rust:\n    surfaces: [shim/Cargo.toml]\n",
        encoding="utf-8",
    )

    outcome = enrol_repositories([str(git_repo.path)])[0]

    assert outcome.committed
    assert _load_yaml(path) == {
        "language": {"rust": {"surfaces": ["shim/Cargo.toml"]}},
        "enrolled": True,
    }
    assert "# Only govern the shim" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("source", ["[]", "false", "0", "invalid", "null"])
def test_enrol_rejects_non_mapping(git_repo: GitRepo, source: str) -> None:
    """Avoid replacing an invalid document with an enrolment flag."""
    path = git_repo.path / CONCORDAT_FILENAME
    path.write_text(source, encoding="utf-8")
    original_head = git_repo.repository.head.target

    with pytest.raises(ConcordatError, match="invalid concordat document"):
        enrol_repositories([str(git_repo.path)])

    assert path.read_text(encoding="utf-8") == source
    assert git_repo.repository.head.target == original_head


def test_anchored_flag_is_boolean(git_repo: GitRepo) -> None:
    """An anchored opt-in is idempotent and can be cleared independently."""
    path = git_repo.path / CONCORDAT_FILENAME
    source = "enrolled: &opt_in true\nother: *opt_in\n"
    path.write_text(source, encoding="utf-8")

    assert not enrol_repositories([str(git_repo.path)])[0].committed
    assert path.read_text(encoding="utf-8") == source
    assert disenrol_repositories([str(git_repo.path)])[0].updated
    contents = _load_yaml(path)
    assert contents["enrolled"] is False
    assert contents["other"] is True


def test_disenrol_rejects_integer_flag(git_repo: GitRepo) -> None:
    """The numeric value one is distinct from a YAML boolean."""
    path = git_repo.path / CONCORDAT_FILENAME
    path.write_text("enrolled: 1\n", encoding="utf-8")

    with pytest.raises(ConcordatError, match="invalid concordat document"):
        disenrol_repositories([str(git_repo.path)])
