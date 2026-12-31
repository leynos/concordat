"""Tests for reading and proposing language declarations."""

from __future__ import annotations

import pytest

from concordat.language_proposal import propose_languages
from concordat.languages import ManifestError, parse_manifest, surface_conflict

SURFACES = "  rust:\n    surfaces:\n      - path: rust/Cargo.toml\n"


def test_parse_manifest_reads_primary_and_others() -> None:
    """Both language fields are read, the primary one first."""
    manifest = parse_manifest(
        "enrolled: true\nlanguage:\n  primary: python\n  others: [rust]\n"
    )

    assert manifest.enrolled
    assert manifest.languages == ("python", "rust")
    assert manifest.rust_surfaces is None


@pytest.mark.parametrize(
    "text",
    [
        "enrolled: [",
        "- enrolled\n",
        "enrolled: yes please\n",
        "enrolled: 1\n",
        "language: rust\n",
        "language:\n  primary: Rust\n",
        "language:\n  others: rust\n",
        "language:\n  rust:\n    surfaces: none\n",
    ],
)
def test_parse_manifest_rejects_a_malformed_document(text: str) -> None:
    """A document that breaks the schema is an error, not an empty answer."""
    with pytest.raises(ManifestError):
        parse_manifest(text)


@pytest.mark.parametrize(
    ("text", "conflicts"),
    [
        (f"language:\n  primary: rust\n{SURFACES}", False),
        (f"language:\n  primary: python\n  others: [rust]\n{SURFACES}", False),
        (f"language:\n  primary: python\n{SURFACES}", True),
        (f"language:\n{SURFACES}", True),
        ("language:\n  primary: rust\n  rust:\n    surfaces: []\n", True),
        ("language:\n  primary: python\n  rust:\n    surfaces: []\n", False),
    ],
)
def test_surface_conflict(text: str, *, conflicts: bool) -> None:
    """Surfaces with entries require rust; an empty list forbids it."""
    assert (surface_conflict(parse_manifest(text)) is not None) is conflicts


def test_propose_languages_ignores_fixtures_and_template_payloads() -> None:
    """A template's payload does not make its repository a Rust project."""
    paths = [
        "pyproject.toml",
        "tests/test_template.py",
        "tests/fixtures/crate/Cargo.toml",
        "tests/fixtures/crate/src/lib.rs",
        "template/Cargo.toml",
        "template/{% if use_rust %}ext{% endif %}/src/lib.rs",
    ]

    assert propose_languages(paths) == ("python",)


@pytest.mark.parametrize("path", ["{{crate_name}}.rs", "src/{% if x %}a{% endif %}.py"])
def test_propose_languages_ignores_a_templated_filename(path: str) -> None:
    """Template syntax in the file name marks a payload too."""
    assert propose_languages([path]) == ()


def test_parse_manifest_reports_a_deeply_nested_document() -> None:
    """Nesting past the recursion limit is malformed, not a crash."""
    with pytest.raises(ManifestError):
        parse_manifest("a: " + "[" * 100_000)


def test_propose_languages_ranks_manifested_languages_first() -> None:
    """A nested manifest counts, and a stray script is not significant."""
    paths = [f"scripts/{index}.sh" for index in range(3)]
    paths += [f"pkg/{index}.py" for index in range(30)]
    paths += ["rust/Cargo.toml", "rust/src/lib.rs", "pyproject.toml", "a.js"]

    assert propose_languages(paths) == ("python", "rust")


def test_propose_languages_ignores_the_rank_of_a_test_harness_manifest() -> None:
    """A Go test harness does not make an infrastructure repository Go."""
    paths = [f"infra/{index}.tf" for index in range(9)]
    paths += ["infra/tests/go.mod", "infra/tests/a_test.go", "infra/tests/b_test.go"]

    assert propose_languages(paths) == ("hcl", "go")


@pytest.mark.parametrize(
    ("path", "language"),
    [
        ("policy/deny.rego", "rego"),
        ("src/Main.res", "rescript"),
        ("modules/main.tofu", "hcl"),
        ("Proofs/Basic.lean", "lean"),
    ],
)
def test_propose_languages_knows_the_suffix(path: str, language: str) -> None:
    """Languages without a package manifest are still recognised."""
    assert propose_languages([path]) == (language,)


def test_propose_languages_ranks_rescript_above_its_output_and_tooling() -> None:
    """Compiled modules and the package manifest do not make it JavaScript."""
    paths = ["rescript.json", "package.json", "src/A.res", "src/A.res.mjs"]
    paths += ["tests/a.test.mjs", "tests/b.test.mjs"]

    assert propose_languages(paths) == ("rescript", "javascript")


def test_propose_languages_without_sources_is_empty() -> None:
    """A documentation repository gets no proposal."""
    assert propose_languages(["README.md", "docs/guide.md"]) == ()
