"""Enrolment writes, proposes and amends the language declaration."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.enrol import enrol_repositories
from concordat.enrol_document import LanguageRequest
from concordat.errors import ConcordatError
from concordat.languages import parse_manifest

if typ.TYPE_CHECKING:
    from tests.conftest import GitRepo


def _track(git_repo: GitRepo, path: str, text: str = "") -> None:
    """Add a file to the repository index."""
    target = git_repo.path / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    index = git_repo.repository.index
    index.add(path)
    index.write()


def _document(git_repo: GitRepo) -> str:
    """Return the `.concordat` text."""
    return (git_repo.path / ".concordat").read_text(encoding="utf-8")


def _enrol(git_repo: GitRepo, request: LanguageRequest | None = None) -> str:
    """Enrol the repository and return the rendered outcome."""
    (outcome,) = enrol_repositories([str(git_repo.path)], languages=request)
    return outcome.render()


def test_new_enrolment_proposes_and_shows_languages(git_repo: GitRepo) -> None:
    """The committed proposal is the declaration, and it is reported."""
    _track(git_repo, "Cargo.toml")
    _track(git_repo, "src/lib.rs")

    rendered = _enrol(git_repo)

    assert parse_manifest(_document(git_repo)).languages == ("rust",)
    assert "proposed primary language rust" in rendered


def test_options_amend_an_enrolled_repository(git_repo: GitRepo) -> None:
    """Explicit options change the fields and keep everything else."""
    original = (
        "%YAML 1.2\n---\n# keep me\nenrolled: true\ncustom: 'quoted'\n"
        "language:\n  primary: python  # why\n  others:\n    - shell\n"
    )
    _track(git_repo, ".concordat", original)

    rendered = _enrol(git_repo, LanguageRequest("rust", ("shell", "python")))

    text = _document(git_repo)
    assert parse_manifest(text).languages == ("rust", "shell", "python")
    for kept in ("%YAML 1.2", "# keep me", "custom: 'quoted'", "# why"):
        assert kept in text
    assert rendered.endswith("committed")
    assert not git_repo.repository.status()


def test_amending_only_adds_lines(git_repo: GitRepo) -> None:
    """Indentation, long lines and the lack of a directive are all kept."""
    original = (
        "language:\n  rust:\n    surfaces:\n      - path: rust/Cargo.toml\n"
        "    build_defaults:\n      exceptions:\n        - clauses: [BD-002]\n"
        f"          adr: docs/{'long-' * 30}name.md\n"
        "          rationale: >-\n            first line\n            second line\n"
        "# about enrolment\nenrolled: true\n"
    )
    _track(git_repo, ".concordat", original)

    _enrol(git_repo, LanguageRequest("python", ("rust",)))

    added = "language:\n  primary: python\n  others:\n"
    text = _document(git_repo)
    assert text.startswith(added)
    kept = [line for line in text.splitlines() if "- rust" not in line]
    kept = [line for line in kept if line.strip() not in {"primary: python", "others:"}]
    assert kept == original.splitlines()


def test_enrolled_repository_without_options_is_unchanged(git_repo: GitRepo) -> None:
    """Re-running enrolment never guesses a language into an existing file."""
    _track(git_repo, "src/lib.rs")
    _track(git_repo, ".concordat", "enrolled: true\n")

    rendered = _enrol(git_repo)

    assert _document(git_repo) == "enrolled: true\n"
    assert rendered.endswith("already enrolled")


def test_proposal_agrees_with_declared_surfaces(git_repo: GitRepo) -> None:
    """An empty surface list keeps rust out of the proposal."""
    _track(git_repo, "src/lib.rs")
    _track(git_repo, "tool.py")
    _track(git_repo, ".concordat", "language:\n  rust:\n    surfaces: []\n")

    _enrol(git_repo)

    assert parse_manifest(_document(git_repo)).languages == ("python",)


@pytest.mark.parametrize(
    ("original", "request_"),
    [
        ("enrolled: true\n", LanguageRequest(others=("rust",))),
        (
            "enrolled: true\nlanguage:\n  rust:\n    surfaces: []\n",
            LanguageRequest("rust"),
        ),
    ],
)
def test_a_refused_request_writes_nothing(
    git_repo: GitRepo, original: str, request_: LanguageRequest
) -> None:
    """A missing primary or a surface conflict leaves the file alone."""
    _track(git_repo, ".concordat", original)

    with pytest.raises(ConcordatError):
        _enrol(git_repo, request_)

    assert _document(git_repo) == original
