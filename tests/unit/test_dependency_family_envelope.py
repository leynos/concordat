"""Specify the dependency-family facts for the `dependency-family-contracts` rule.

The envelope builder reads manifests, locks, the Dependabot configuration and
the repository's recorded exceptions, so the policy reads facts alone. These
tests describe what the builder establishes and, as important, what it refuses
to read as a pass: a missing lock, an unparsable manifest and a Python project
outside the root each stay a fact with a reason.
"""

from __future__ import annotations

import os
import typing as typ

import pytest

from concordat.rules.dependency_family_envelope import (
    ENVELOPE_KIND,
    ENVELOPE_SCHEMA_VERSION,
    DependencyFamilyEnvelope,
    build_dependency_family_envelope,
)
from concordat.rules.dependency_family_versions import known_floor

if typ.TYPE_CHECKING:
    import pathlib

    from concordat.rules.dependency_family_facts import Declaration

_CONFIG = """\
version: 2
updates:
  - package-ecosystem: cargo
    directory: /rust
    schedule:
      interval: daily
    groups:
      pyo3:
        patterns: ['pyo3', 'pyo3-build-config']
      minor-and-patch:
        patterns: ['*']
        update-types: [minor, patch]
    ignore:
      - dependency-name: serde-pyobject
  - package-ecosystem: uv
    directory: /
    schedule:
      interval: daily
    groups:
      minor-and-patch:
        patterns: ['*']
        update-types: [minor, patch]
"""
_WORKSPACE = """\
[workspace]
members = ["native"]

[workspace.dependencies]
pyo3 = "0.28.3"
"""
_MEMBER = """\
[package]
name = "native"
version = "0.1.0"

[dependencies]
pyo3 = { workspace = true }
pyo3-serde = { package = "serde-pyobject", version = "0.8.0", optional = true }

[build-dependencies]
pyo3-build-config = "0.28.3"

[target.'cfg(unix)'.dev-dependencies]
rstest = "0.18"
"""
_LOCK = """\
version = 4

[[package]]
name = "pyo3"
version = "0.28.3"

[[package]]
name = "serde-pyobject"
version = "0.8.0"
"""
_PYPROJECT = """\
[project]
name = "demo"
version = "0.1.0"
dependencies = ["maturin[patchelf]==1.13.3", "Typing_Extensions>=4,<5"]

[dependency-groups]
dev = ["pytest>=8", "pylint~=4.0"]
"""
_CARGO_FAMILY = """\
[package]
name = "demo"
version = "0.1.0"

[dependencies]
pyo3 = "0.28.3"
pyo3-build-config = "0.28.3"
"""
_SURFACES = (
    "language:\n  rust:\n    surfaces:\n"
    "      - path: rust/Cargo.toml\n      - path: rust/native/Cargo.toml\n"
)


def _write(checkout: pathlib.Path, relative: str, text: str) -> None:
    """Write *text* at *relative* under *checkout*."""
    path = checkout / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def layout(tmp_path: pathlib.Path) -> pathlib.Path:
    """Provide a nested PyO3 workspace with a Python project and a lock."""
    _write(tmp_path, ".concordat", _SURFACES)
    _write(tmp_path, "rust/Cargo.toml", _WORKSPACE)
    _write(tmp_path, "rust/native/Cargo.toml", _MEMBER)
    _write(tmp_path, "rust/Cargo.lock", _LOCK)
    _write(tmp_path, "pyproject.toml", _PYPROJECT)
    _write(tmp_path, ".github/dependabot.yml", _CONFIG)
    return tmp_path


def _by_package(
    envelope: DependencyFamilyEnvelope,
) -> dict[tuple[str, str], Declaration]:
    """Index declarations by `(manifest, published package)`."""
    return {(d["manifest"], d["package"]): d for d in envelope["declarations"]}


def test_the_envelope_identifies_itself(layout: pathlib.Path) -> None:
    """The policy checks the kind and version so another package's facts fail."""
    envelope = build_dependency_family_envelope(layout)

    assert envelope["schema_version"] == ENVELOPE_SCHEMA_VERSION
    assert envelope["kind"] == ENVELOPE_KIND
    assert envelope["problems"] == []


def test_a_renamed_dependency_is_identified_by_its_published_name(
    layout: pathlib.Path,
) -> None:
    """Dependabot matches `serde-pyobject`, not the `pyo3-serde` alias."""
    declared = _by_package(build_dependency_family_envelope(layout))
    bridge = declared["rust/native/Cargo.toml", "serde-pyobject"]

    assert bridge["declared_name"] == "pyo3-serde"
    assert bridge["optional"] is True
    assert bridge["coverage"]["ignored"] is True


def test_a_workspace_inherited_requirement_is_resolved_from_the_root(
    layout: pathlib.Path,
) -> None:
    """`pyo3 = { workspace = true }` takes the root's requirement."""
    pyo3 = _by_package(build_dependency_family_envelope(layout))[
        "rust/native/Cargo.toml", "pyo3"
    ]

    assert pyo3["workspace_inherited"] is True
    assert pyo3["requirement"] == "0.28.3"
    resolved = pyo3["resolved"]
    assert resolved["versions"] == ["0.28.3"]
    assert resolved["lock"] == "rust/Cargo.lock"
    assert resolved["reason"] is None
    assert resolved["package_id"] == "pyo3 0.28.3"


def test_a_member_is_covered_through_its_workspace_root(layout: pathlib.Path) -> None:
    """The entry for `/rust` covers `rust/native`, and a narrow group takes both."""
    declared = _by_package(build_dependency_family_envelope(layout))

    for package in ("pyo3", "pyo3-build-config"):
        coverage = declared["rust/native/Cargo.toml", package]["coverage"]
        assert coverage["group"] == "pyo3"
        assert coverage["catch_all"] is False
        assert coverage["matching"] == ["pyo3", "minor-and-patch"]
        assert coverage["matching_narrow"] == ["pyo3"]


def test_build_and_target_tables_are_declarations_too(layout: pathlib.Path) -> None:
    """A build dependency and a target-specific dev dependency are not skipped."""
    declared = _by_package(build_dependency_family_envelope(layout))

    assert declared["rust/native/Cargo.toml", "pyo3-build-config"]["section"] == (
        "build-dependencies"
    )
    rstest = declared["rust/native/Cargo.toml", "rstest"]
    assert rstest["section"] == "dev-dependencies"
    assert rstest["target"] == "cfg(unix)"


@pytest.mark.parametrize(
    ("package", "kind", "bounded"),
    [
        ("maturin", "exact", False),
        ("typing-extensions", "bounded", True),
        ("pytest", "caret", False),
        ("pylint", "bounded", True),
    ],
)
def test_python_requirements_are_normalised_and_classified(
    layout: pathlib.Path, package: str, kind: str, *, bounded: bool
) -> None:
    """An exact pin is not an upper bound; `<` and `~=` are."""
    declared = _by_package(build_dependency_family_envelope(layout))[
        "pyproject.toml", package
    ]

    assert declared["requirement_kind"] == kind
    assert declared["upper_bounded"] is bounded
    assert declared["ecosystem"] == "pip"


def test_an_unreadable_uv_lock_is_not_reclassified_as_pip(
    tmp_path: pathlib.Path,
) -> None:
    """A lock that exists but cannot be read leaves the ecosystem unknown.

    Treating it as absent would call the project `pip` and resolve its
    requirements from nothing, hiding the unreadable lock behind a
    plausible-looking classification.
    """
    _write(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "demo"\nversion = "0.1.0"\n'
        'dependencies = ["maturin==1.13.3"]\n',
    )
    (tmp_path / "uv.lock").mkdir()

    envelope = build_dependency_family_envelope(tmp_path)
    declared = envelope["declarations"][0]

    assert declared["ecosystem"] == "uv"
    assert declared["resolved"]["package_id"] is None
    assert any("uv.lock" in problem for problem in envelope["problems"])


@pytest.mark.parametrize(
    ("requirement", "locked", "expected"),
    [
        (">=9.0.1", [], "9.0.1"),
        ("==9.0.1", [], "9.0.1"),
        ("~=9.0", [], "9.0"),
        ("^1.2.3", [], "1.2.3"),
        ("1.2.3", [], "1.2.3"),
        (">=1.0,<2.0", [], "1.0"),
        ("", ["9.0.1"], "9.0.1"),
        (">=9.0.1", ["9.2.0"], "9.2.0"),
        ("", ["9.2.0", "8.1.0"], "8.1.0"),
        ("<9.1", [], None),
        ("!=9.0.0", [], None),
        ("", ["9.0.1rc1"], None),
        ("", [], None),
        # A suffix puts a version below its release, so it is not a floor.
        (">=9.0.1rc1", [], None),
        (">=9.0.1.dev1", [], None),
        (">=9.0.1+local", [], None),
        (">=9.0.1,<10", [], "9.0.1"),
        ("==9.0.*", [], "9.0"),
        # PEP 508 allows the version clauses to be parenthesised.
        ("(>=9.0.1)", [], "9.0.1"),
        (" ( >=9.0.1, <10 ) ", [], "9.0.1"),
        # A pre-release lock entry below the floor keeps the lock unproven,
        # whatever final entries sit beside it.
        ("", ["9.0.1", "9.0.1rc1"], None),
        (">=9.0.1", ["9.0.1", "9.0.0rc1"], "9.0.1"),
    ],
)
def test_the_lowest_known_version_comes_from_a_floor_or_the_lock(
    requirement: str, locked: list[str], expected: str | None
) -> None:
    """A ceiling or an unreadable version never counts as a known floor."""
    assert known_floor(requirement, locked) == expected


def test_a_uv_lock_makes_the_python_ecosystem_uv(layout: pathlib.Path) -> None:
    """The ecosystem Dependabot sees follows the lock the project uses."""
    _write(
        layout,
        "uv.lock",
        'version = 1\n[[package]]\nname = "pytest"\nversion = "8.4.0"\n',
    )

    declared = _by_package(build_dependency_family_envelope(layout))[
        "pyproject.toml", "pytest"
    ]

    assert declared["ecosystem"] == "uv"
    assert declared["coverage"]["group"] == "minor-and-patch"
    assert declared["resolved"]["versions"] == ["8.4.0"]


def test_an_absent_lock_is_a_reason_not_a_pass(layout: pathlib.Path) -> None:
    """Without a lock the resolved identity is unknown, with the reason."""
    resolved = _by_package(build_dependency_family_envelope(layout))[
        "pyproject.toml", "maturin"
    ]["resolved"]

    assert resolved["versions"] == []
    assert resolved["reason"] == "no supported lock"


def test_without_a_configuration_every_declaration_says_why(
    tmp_path: pathlib.Path,
) -> None:
    """No Dependabot configuration leaves coverage unknown, never compliant."""
    _write(
        tmp_path,
        "Cargo.toml",
        '[package]\nname = "a"\nversion = "0.1.0"\n[dependencies]\npyo3 = "0.28"\n',
    )

    pyo3 = build_dependency_family_envelope(tmp_path)["declarations"][0]

    assert pyo3["coverage"]["reason"] == "no decodable Dependabot configuration"
    assert pyo3["coverage"]["group"] is None


def test_an_unparsable_manifest_is_a_problem(tmp_path: pathlib.Path) -> None:
    """The envelope reports it rather than reading no dependencies as clean."""
    _write(tmp_path, "Cargo.toml", "[package\n")

    envelope = build_dependency_family_envelope(tmp_path)

    assert envelope["declarations"] == []
    assert len(envelope["problems"]) == 1
    assert envelope["problems"][0].startswith("the Rust surfaces could not be resolved")
    assert str(tmp_path) not in envelope["problems"][0]


@pytest.mark.parametrize("crate", ["rust", "rust_extension", "tei-py"])
def test_each_nested_crate_layout_is_named(tmp_path: pathlib.Path, crate: str) -> None:
    """The layouts the pilots use (a `rust/`, `rust_extension/` or named crate)."""
    _write(tmp_path, f"{crate}/Cargo.toml", _MEMBER)

    problems = build_dependency_family_envelope(tmp_path)["problems"]

    assert [p for p in problems if p.startswith(f"{crate}/Cargo.toml is a Cargo")], (
        f"expected a problem naming {crate}/Cargo.toml as an ungoverned manifest; "
        f"got {problems}"
    )


def test_an_undeclared_nested_cargo_manifest_is_a_problem(
    tmp_path: pathlib.Path,
) -> None:
    """Without declared surfaces only the root is read; others are named."""
    _write(tmp_path, "rust/Cargo.toml", _MEMBER)
    _write(tmp_path, "target/debug/Cargo.toml", _MEMBER)
    _write(tmp_path, ".cargo/Cargo.toml", _MEMBER)
    _write(tmp_path, "vendor/serde/Cargo.toml", _MEMBER)

    envelope = build_dependency_family_envelope(tmp_path)

    assert envelope["declarations"] == []
    # `_MEMBER` also inherits `pyo3` from a workspace that is not in the
    # checkout, so its published name cannot be established; both facts are
    # reported rather than the declaration alone.
    assert envelope["problems"] == [
        (
            "rust/Cargo.toml is a Cargo manifest outside the governed Rust "
            "surfaces and declares pyo3, pyo3-build-config, serde-pyobject, and "
            "inherits pyo3 from a workspace that cannot be read; declare "
            "language.rust.surfaces in .concordat to read it"
        )
    ]


_UNRELATED: typ.Final = (
    '[package]\nname = "x"\nversion = "0.1.0"\n[dependencies]\nserde = "1"\n'
)


def test_an_unrelated_nested_cargo_manifest_is_not_a_problem(
    tmp_path: pathlib.Path,
) -> None:
    """No recorded relationship names its packages, so reading it cannot matter."""
    _write(tmp_path, "tools/Cargo.toml", _UNRELATED)

    assert build_dependency_family_envelope(tmp_path)["problems"] == []


def test_a_renamed_related_dependency_in_a_nested_manifest_is_a_problem(
    tmp_path: pathlib.Path,
) -> None:
    """The published name behind a `package =` rename is what relationships name."""
    _write(
        tmp_path,
        "tei-py/Cargo.toml",
        '[package]\nname = "x"\nversion = "0.1.0"\n[dependencies]\n'
        'pyo3-serde = { package = "serde-pyobject", version = "0.8.0" }\n',
    )

    (problem,) = build_dependency_family_envelope(tmp_path)["problems"]

    assert "declares serde-pyobject" in problem


def test_a_member_inheriting_a_renamed_dependency_from_a_nested_workspace(
    tmp_path: pathlib.Path,
) -> None:
    """The nested workspace's own table says which package the member means."""
    _write(
        tmp_path,
        "tei/Cargo.toml",
        '[workspace]\nmembers = ["py"]\n[workspace.dependencies]\n'
        'pyo3-serde = { package = "serde-pyobject", version = "0.8.0" }\n',
    )
    _write(
        tmp_path,
        "tei/py/Cargo.toml",
        '[package]\nname = "x"\nversion = "0.1.0"\n[dependencies]\n'
        "pyo3-serde = { workspace = true }\n",
    )

    problems = build_dependency_family_envelope(tmp_path)["problems"]

    assert [p for p in problems if p.startswith("tei/py/Cargo.toml")]
    assert all("declares serde-pyobject" in p for p in problems)


def test_a_nested_cargo_symlink_is_refused_not_followed(
    tmp_path: pathlib.Path,
) -> None:
    """A link could lead outside the checkout, so it is named and never read."""
    outside = tmp_path / "outside"
    _write(outside, "Cargo.toml", _MEMBER)
    checkout = tmp_path / "checkout"
    (checkout / "tools").mkdir(parents=True)
    (checkout / "tools" / "Cargo.toml").symlink_to(outside / "Cargo.toml")

    (problem,) = build_dependency_family_envelope(checkout)["problems"]

    assert problem == (
        "tools/Cargo.toml is a Cargo manifest outside the governed Rust surfaces "
        "and cannot be read: is a symbolic link"
    )


def test_an_unparsable_nested_cargo_manifest_fails_closed(
    tmp_path: pathlib.Path,
) -> None:
    """A manifest that cannot be decoded may hide a relationship, so it is named."""
    _write(tmp_path, "tools/Cargo.toml", "[package\n")

    (problem,) = build_dependency_family_envelope(tmp_path)["problems"]

    assert problem.startswith("tools/Cargo.toml is a Cargo manifest outside")
    assert "cannot be read" in problem


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any file")
def test_an_unreadable_nested_cargo_manifest_fails_closed(
    tmp_path: pathlib.Path,
) -> None:
    """A manifest the process may not open is named, not skipped."""
    _write(tmp_path, "tools/Cargo.toml", _UNRELATED)
    manifest = tmp_path / "tools" / "Cargo.toml"
    manifest.chmod(0)
    try:
        problems = build_dependency_family_envelope(tmp_path)["problems"]
    finally:
        manifest.chmod(0o644)

    assert [p for p in problems if "cannot be read" in p]


@pytest.mark.skipif(os.geteuid() == 0, reason="root can list any directory")
def test_a_directory_the_scan_cannot_list_is_a_problem(
    tmp_path: pathlib.Path,
) -> None:
    """A shorter result is never silent: the unreadable directory is named."""
    _write(tmp_path, "rust/locked/Cargo.toml", _MEMBER)
    locked = tmp_path / "rust" / "locked"
    locked.chmod(0)
    try:
        problems = build_dependency_family_envelope(tmp_path)["problems"]
    finally:
        locked.chmod(0o755)

    assert any(
        problem.startswith("cannot scan rust/locked for Cargo.toml")
        for problem in problems
    )


def test_a_declared_surface_list_does_not_hide_a_related_manifest(
    layout: pathlib.Path,
) -> None:
    """Declared surfaces add facts; they cannot make a related manifest invisible."""
    _write(layout, "other/Cargo.toml", _MEMBER)

    problems = build_dependency_family_envelope(layout)["problems"]

    assert [p for p in problems if p.startswith("other/Cargo.toml")]


def test_a_nested_python_project_is_read_against_its_own_directory(
    tmp_path: pathlib.Path,
) -> None:
    """A nested project is read with the lock beside it and its own entry."""
    _write(tmp_path, "sub/pyproject.toml", _PYPROJECT)
    _write(tmp_path, "sub/uv.lock", "version = 1\n")
    _write(
        tmp_path,
        ".github/dependabot.yml",
        'version: 2\nupdates:\n  - package-ecosystem: "uv"\n'
        '    directory: "/sub"\n    schedule:\n      interval: "daily"\n',
    )

    envelope = build_dependency_family_envelope(tmp_path)
    declared = _by_package(envelope)["sub/pyproject.toml", "maturin"]

    assert envelope["problems"] == []
    assert declared["ecosystem"] == "uv"
    assert declared["coverage"]["entry"] is not None


def test_a_nested_python_project_without_an_entry_for_its_directory_is_uncovered(
    tmp_path: pathlib.Path,
) -> None:
    """An entry for the root does not cover a nested project's directory."""
    _write(tmp_path, "packages/a/pyproject.toml", _PYPROJECT)
    _write(tmp_path, ".github/dependabot.yml", _CONFIG)

    declared = _by_package(build_dependency_family_envelope(tmp_path))[
        "packages/a/pyproject.toml", "maturin"
    ]

    assert declared["coverage"]["entry"] is None


def test_hidden_and_vendored_python_projects_are_not_read(
    tmp_path: pathlib.Path,
) -> None:
    """Hidden and vendored trees are not projects."""
    _write(tmp_path, ".venv/lib/pyproject.toml", _PYPROJECT)
    _write(tmp_path, "node_modules/x/pyproject.toml", _PYPROJECT)

    envelope = build_dependency_family_envelope(tmp_path)

    assert envelope["declarations"] == []
    assert envelope["problems"] == []


def test_optional_dependencies_are_optional_declarations(
    tmp_path: pathlib.Path,
) -> None:
    """An extra's requirement is recorded with its extra and as optional."""
    _write(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "demo"\nversion = "0.1.0"\n'
        '[project.optional-dependencies]\nfast = ["Typing_Extensions>=4,<5"]\n',
    )
    _write(tmp_path, "uv.lock", "version = 1\n")
    _write(tmp_path, ".github/dependabot.yml", _CONFIG)

    declared = _by_package(build_dependency_family_envelope(tmp_path))[
        "pyproject.toml", "typing-extensions"
    ]

    assert declared["section"] == "optional-dependencies:fast"
    assert declared["optional"] is True
    assert declared["requirement_kind"] == "bounded"
    assert declared["upper_bounded"] is True
    assert declared["coverage"]["entry"] is not None


def test_an_ignore_wildcard_and_python_spelling_protect_a_package(
    tmp_path: pathlib.Path,
) -> None:
    """`serde-*` ignores serde-pyobject; `Typing_Extensions` ignores its package."""
    _write(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "demo"\nversion = "0.1.0"\n'
        'dependencies = ["typing.extensions>=4,<5"]\n',
    )
    _write(
        tmp_path,
        ".github/dependabot.yml",
        "version: 2\nupdates:\n  - package-ecosystem: pip\n    directory: /\n"
        "    schedule:\n      interval: daily\n    ignore:\n"
        "      - dependency-name: Typing_Extensions\n",
    )

    declared = _by_package(build_dependency_family_envelope(tmp_path))[
        "pyproject.toml", "typing-extensions"
    ]

    assert declared["coverage"]["ignored"] is True


def test_a_missing_cargo_lock_is_a_problem_fact(tmp_path: pathlib.Path) -> None:
    """A grouped family without its lock is indeterminate, never a clean pass."""
    _write(tmp_path, "Cargo.toml", _CARGO_FAMILY)
    _write(
        tmp_path,
        ".github/dependabot.yml",
        "version: 2\nupdates:\n  - package-ecosystem: cargo\n    directory: /\n"
        "    schedule:\n      interval: daily\n    groups:\n"
        "      pyo3:\n        patterns: ['pyo3', 'pyo3-build-config']\n"
        "      minor-and-patch:\n        patterns: ['*']\n"
        "        update-types: [minor, patch]\n",
    )

    problems = build_dependency_family_envelope(tmp_path)["problems"]

    assert any("cannot be judged" in problem for problem in problems), problems
