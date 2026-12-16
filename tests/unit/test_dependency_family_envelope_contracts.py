"""Specify the envelope's exceptions, uv workspaces and ungoverned manifests.

These facts decide whether a declared relationship is protected through the
right lock and whether a deliberate exclusion is reviewable. The fixture and
small writers are shared with the main envelope tests.
"""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.dependency_family_envelope import (
    build_dependency_family_envelope,
)
from tests.unit.test_dependency_family_envelope import (
    _SURFACES,
    _by_package,
    _write,
)
from tests.unit.test_dependency_family_envelope import (
    layout as layout,
)

if typ.TYPE_CHECKING:
    from concordat.rules.dependency_family_facts import Declaration

if typ.TYPE_CHECKING:
    import pathlib


def test_an_exception_needs_a_rationale_and_a_review_trigger(
    layout: pathlib.Path,
) -> None:
    """A complete exception is carried; an incomplete one is a problem."""
    _write(
        layout,
        ".concordat",
        _SURFACES + "dependencies:\n  family_exceptions:\n"
        "    - relationship: pyo3-build-config-family\n"
        "      rationale: older generation\n"
        "      review_trigger: PyO3 0.30\n"
        "    - relationship: maturin-pyo3\n"
        "      rationale: no trigger\n",
    )

    envelope = build_dependency_family_envelope(layout)

    assert envelope["exceptions"] == [
        {
            "relationship": "pyo3-build-config-family",
            "rationale": "older generation",
            "review_trigger": "PyO3 0.30",
            "manifest": None,
            "owner": None,
        }
    ]
    assert len(envelope["problems"]) == 1


def test_the_estate_relationships_are_loaded(layout: pathlib.Path) -> None:
    """The versioned data ships with the canon and reaches the envelope."""
    envelope = build_dependency_family_envelope(layout)

    assert envelope["relationships_version"] == 2
    ids = {item["id"] for item in envelope["relationships"]}
    assert {
        "pyo3-build-config-family",
        "maturin-pyo3",
        "ortho-config-fluent-bundle",
        "pyo3-serde-bridge",
        "rustcrypto-digest-family",
    } <= ids


def test_a_build_system_requirement_is_a_declaration(
    tmp_path: pathlib.Path,
) -> None:
    """A build backend such as maturin is declared in `[build-system]`."""
    _write(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "demo"\nversion = "0.1.0"\n\n'
        '[build-system]\nrequires = ["maturin>=1.13,<2"]\n'
        'build-backend = "maturin"\n',
    )

    declared = _by_package(build_dependency_family_envelope(tmp_path))[
        "pyproject.toml", "maturin"
    ]

    assert declared["section"] == "build-system"
    assert declared["requirement_kind"] == "bounded"
    assert declared["upper_bounded"] is True


def test_two_requirements_for_one_cargo_package_resolve_independently(
    tmp_path: pathlib.Path,
) -> None:
    """A normal and a development declaration do not share one resolution."""
    _write(
        tmp_path,
        "Cargo.toml",
        '[package]\nname = "demo"\nversion = "0.1.0"\n\n'
        '[dependencies]\npyo3 = "0.28.3"\n\n'
        '[dev-dependencies]\npyo3 = "0.29.1"\n',
    )
    _write(
        tmp_path,
        "Cargo.lock",
        'version = 4\n\n[[package]]\nname = "demo"\nversion = "0.1.0"\n'
        'dependencies = ["pyo3 0.28.3", "pyo3 0.29.1"]\n\n'
        '[[package]]\nname = "pyo3"\nversion = "0.28.3"\n\n'
        '[[package]]\nname = "pyo3"\nversion = "0.29.1"\n',
    )

    declared = [
        item
        for item in build_dependency_family_envelope(tmp_path)["declarations"]
        if item["package"] == "pyo3"
    ]
    by_section = {item["section"]: item for item in declared}

    assert by_section["dependencies"]["resolved"]["package_id"] == "pyo3 0.28.3"
    assert by_section["dev-dependencies"]["resolved"]["package_id"] == ("pyo3 0.29.1")


def test_a_package_in_a_production_group_is_production_in_every_lane(
    tmp_path: pathlib.Path,
) -> None:
    """Dependabot merges one package's requirements into one dependency.

    The merged dependency reads the groups of every requirement, so a package
    named in `dependencies` and in an extra is production in both. Classifying
    each row alone would let a development-only group appear to take the extra.
    """
    _write(
        tmp_path,
        ".github/dependabot.yml",
        "version: 2\nupdates:\n  - package-ecosystem: pip\n    directory: /\n"
        "    schedule:\n      interval: daily\n    groups:\n"
        "      dev:\n        patterns: ['*']\n        dependency-type: development\n"
        "      prod:\n        patterns: ['*']\n        dependency-type: production\n",
    )
    _write(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "demo"\nversion = "0.1.0"\n'
        'dependencies = ["maturin==1.13.3"]\n\n'
        '[project.optional-dependencies]\nci = ["maturin==1.13.3"]\n',
    )

    declared = {
        item["section"]: item
        for item in build_dependency_family_envelope(tmp_path)["declarations"]
        if item["package"] == "maturin"
    }

    assert set(declared) == {"dependencies", "optional-dependencies:ci"}
    for section, item in declared.items():
        assert item["coverage"]["group"] == "prod", section


def test_marker_specific_python_requirements_resolve_independently(
    tmp_path: pathlib.Path,
) -> None:
    """Two locked versions are selected by each requirement's own marker line."""
    _write(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "demo"\nversion = "0.1.0"\n'
        "dependencies = [\n"
        "  \"typing-extensions==4.12.0; python_version < '3.13'\",\n"
        "  \"typing-extensions==4.13.0; python_version >= '3.13'\",\n"
        "]\n",
    )
    _write(
        tmp_path,
        "uv.lock",
        'version = 1\n\n[[package]]\nname = "demo"\nversion = "0.1.0"\n'
        'source = { virtual = "." }\ndependencies = [\n'
        '  { name = "typing-extensions", version = "4.12.0" },\n'
        '  { name = "typing-extensions", version = "4.13.0" },\n'
        ']\n\n[[package]]\nname = "typing-extensions"\nversion = "4.12.0"\n\n'
        '[[package]]\nname = "typing-extensions"\nversion = "4.13.0"\n',
    )

    declared = [
        item
        for item in build_dependency_family_envelope(tmp_path)["declarations"]
        if item["package"] == "typing-extensions"
    ]
    by_marker = {item["markers"]: item for item in declared}

    assert by_marker["python_version < '3.13'"]["resolved"]["package_id"] == (
        "typing-extensions 4.12.0"
    )
    assert by_marker["python_version >= '3.13'"]["resolved"]["package_id"] == (
        "typing-extensions 4.13.0"
    )


def test_a_uv_workspace_member_uses_the_root_lock_and_owner_edges(
    tmp_path: pathlib.Path,
) -> None:
    """A member shares the workspace lock and is monitored through its root."""
    _write(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "workspace"\nversion = "0.1.0"\n\n'
        '[tool.uv.workspace]\nmembers = ["packages/*"]\n',
    )
    _write(
        tmp_path,
        "packages/member/pyproject.toml",
        '[project]\nname = "member"\nversion = "0.1.0"\n'
        'dependencies = ["typing-extensions>=4,<5"]\n',
    )
    _write(
        tmp_path,
        "uv.lock",
        'version = 1\n\n[[package]]\nname = "workspace"\nversion = "0.1.0"\n'
        'source = { virtual = "." }\ndependencies = []\n\n'
        '[[package]]\nname = "member"\nversion = "0.1.0"\n'
        'source = { editable = "packages/member" }\n'
        'dependencies = [{ name = "typing-extensions" }]\n\n'
        '[[package]]\nname = "typing-extensions"\nversion = "4.12.0"\n',
    )
    _write(
        tmp_path,
        ".github/dependabot.yml",
        "version: 2\nupdates:\n  - package-ecosystem: uv\n    directory: /\n"
        "    schedule:\n      interval: daily\n    groups:\n"
        "      minor-and-patch:\n        patterns: ['*']\n"
        "        update-types: [minor, patch]\n",
    )

    envelope = build_dependency_family_envelope(tmp_path)
    declared = _by_package(envelope)[
        "packages/member/pyproject.toml", "typing-extensions"
    ]

    assert declared["ecosystem"] == "uv"
    assert declared["resolved"]["lock"] == "uv.lock"
    assert declared["resolved"]["versions"] == ["4.12.0"]
    assert declared["resolved"]["member_edges"]["typing-extensions"] == [
        "typing-extensions 4.12.0"
    ]
    assert declared["coverage"]["entry"] is not None
    monitoring = {fact["manifest"]: fact for fact in envelope["monitoring"]}[
        "packages/member/pyproject.toml"
    ]
    assert monitoring["native"] == "uv"
    assert monitoring["covered"] == ["uv"]
    assert monitoring["duplicate"] is False


def test_a_uv_lock_beside_a_member_is_not_the_workspace_lock(
    tmp_path: pathlib.Path,
) -> None:
    """A stale member lock does not govern a member uv reads through its root."""
    _write(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "workspace"\nversion = "0.1.0"\n\n'
        '[tool.uv.workspace]\nmembers = ["packages/*"]\n',
    )
    _write(
        tmp_path,
        "packages/member/pyproject.toml",
        '[project]\nname = "member"\nversion = "0.1.0"\n'
        'dependencies = ["typing-extensions>=4,<5"]\n',
    )
    _write(
        tmp_path,
        "uv.lock",
        'version = 1\n\n[[package]]\nname = "workspace"\nversion = "0.1.0"\n'
        'source = { virtual = "." }\ndependencies = []\n\n'
        '[[package]]\nname = "member"\nversion = "0.1.0"\n'
        'source = { editable = "packages/member" }\n'
        'dependencies = [{ name = "typing-extensions" }]\n\n'
        '[[package]]\nname = "typing-extensions"\nversion = "4.12.0"\n',
    )
    _write(
        tmp_path,
        "packages/member/uv.lock",
        'version = 1\n\n[[package]]\nname = "typing-extensions"\nversion = "4.9.0"\n',
    )

    declared = _by_package(build_dependency_family_envelope(tmp_path))[
        "packages/member/pyproject.toml", "typing-extensions"
    ]

    assert declared["ecosystem"] == "uv"
    assert declared["resolved"]["lock"] == "uv.lock"
    assert declared["resolved"]["versions"] == ["4.12.0"]


def test_a_member_lock_beside_the_member_is_not_the_workspace_lock(
    tmp_path: pathlib.Path,
) -> None:
    """A stale lock in a member's directory does not govern the member."""
    _write(
        tmp_path,
        "Cargo.toml",
        '[workspace]\nmembers = ["native"]\n\n[workspace.dependencies]\n'
        'pyo3 = "0.28.3"\n',
    )
    _write(
        tmp_path,
        "native/Cargo.toml",
        '[package]\nname = "native"\nversion = "0.1.0"\n\n'
        "[dependencies]\npyo3 = { workspace = true }\n",
    )
    _write(
        tmp_path,
        "Cargo.lock",
        'version = 4\n\n[[package]]\nname = "native"\nversion = "0.1.0"\n'
        'dependencies = ["pyo3"]\n\n[[package]]\nname = "pyo3"\n'
        'version = "0.28.3"\n',
    )
    _write(
        tmp_path,
        "native/Cargo.lock",
        'version = 4\n\n[[package]]\nname = "pyo3"\nversion = "0.16.0"\n',
    )

    pyo3 = _by_package(build_dependency_family_envelope(tmp_path))[
        "native/Cargo.toml", "pyo3"
    ]

    assert pyo3["resolved"]["lock"] == "Cargo.lock"
    assert pyo3["resolved"]["versions"] == ["0.28.3"]
    assert pyo3["resolved"]["reason"] is None


def test_an_ungoverned_root_cargo_manifest_is_a_problem(
    tmp_path: pathlib.Path,
) -> None:
    """Declaring only a nested surface must not hide a related root manifest."""
    _write(
        tmp_path,
        ".concordat",
        "language:\n  rust:\n    surfaces:\n      - path: rust/Cargo.toml\n",
    )
    _write(
        tmp_path,
        "rust/Cargo.toml",
        '[package]\nname = "nested"\nversion = "0.1.0"\n[dependencies]\nserde = "1"\n',
    )
    _write(
        tmp_path,
        "Cargo.toml",
        '[package]\nname = "root"\nversion = "0.1.0"\n[dependencies]\npyo3 = "0.28"\n',
    )

    problems = build_dependency_family_envelope(tmp_path)["problems"]

    assert [p for p in problems if p.startswith("Cargo.toml is a Cargo manifest")]


def test_a_malformed_dependencies_section_is_a_problem(
    tmp_path: pathlib.Path,
) -> None:
    """`dependencies: 42` cannot silently drop every declaration it would hold."""
    _write(tmp_path, ".concordat", "dependencies: 42\n")

    problems = build_dependency_family_envelope(tmp_path)["problems"]

    assert "dependencies in .concordat is not a mapping" in problems


@pytest.mark.parametrize("manifest", ["42", "null"])
def test_an_exception_with_an_unusable_manifest_is_dropped(
    layout: pathlib.Path, manifest: str
) -> None:
    """A non-text or explicit-null manifest must not widen the exception."""
    _write(
        layout,
        ".concordat",
        _SURFACES + "dependencies:\n  family_exceptions:\n"
        "    - relationship: pyo3-build-config-family\n"
        f"      manifest: {manifest}\n"
        "      rationale: older generation\n"
        "      review_trigger: PyO3 0.30\n",
    )

    envelope = build_dependency_family_envelope(layout)

    assert envelope["exceptions"] == []
    assert "manifest that is not text" in " ".join(envelope["problems"])


_CATCH_ALL_CONFIG = (
    "version: 2\nupdates:\n  - package-ecosystem: cargo\n    directory: /\n"
    "    schedule:\n      interval: daily\n    groups:\n"
    "      minor-and-patch:\n        patterns: ['*']\n"
    "        update-types: [minor, patch]\n"
)


def _feature_manifest(dependency: str, features: str) -> str:
    """Return a manifest declaring one optional *dependency* and *features*."""
    return (
        '[package]\nname = "demo"\nversion = "0.1.0"\n\n'
        f"[dependencies]\n{dependency}\n\n"
        f"[features]\n{features}\n"
    )


def _feature_facts(
    tmp_path: pathlib.Path, manifest: str, package: str, version: str
) -> Declaration:
    """Write a one-dependency checkout and return its declaration facts."""
    _write(tmp_path, "Cargo.toml", manifest)
    _write(
        tmp_path,
        "Cargo.lock",
        f'version = 4\n\n[[package]]\nname = "{package}"\nversion = "{version}"\n',
    )
    _write(tmp_path, ".github/dependabot.yml", _CATCH_ALL_CONFIG)
    return _by_package(build_dependency_family_envelope(tmp_path))[
        "Cargo.toml", package
    ]


def test_an_optional_dependency_records_its_feature_lanes(
    tmp_path: pathlib.Path,
) -> None:
    """Record which feature lanes activate an optional dependency.

    `[features] default` turns one on for a default build; a lane no default
    lists leaves it out.
    """
    _write(
        tmp_path,
        "Cargo.toml",
        '[package]\nname = "demo"\nversion = "0.1.0"\n\n'
        '[dependencies]\npyo3 = { version = "0.28.3", optional = true }\n'
        'sha2 = { version = "0.11.0", optional = true }\n\n'
        '[features]\ndefault = ["pyo3"]\nlegacy = ["dep:sha2"]\n',
    )
    _write(
        tmp_path,
        "Cargo.lock",
        'version = 4\n\n[[package]]\nname = "pyo3"\nversion = "0.28.3"\n\n'
        '[[package]]\nname = "sha2"\nversion = "0.11.0"\n',
    )
    _write(
        tmp_path,
        ".github/dependabot.yml",
        "version: 2\nupdates:\n  - package-ecosystem: cargo\n    directory: /\n"
        "    schedule:\n      interval: daily\n    groups:\n"
        "      minor-and-patch:\n        patterns: ['*']\n"
        "        update-types: [minor, patch]\n",
    )

    declared = _by_package(build_dependency_family_envelope(tmp_path))

    pyo3 = declared["Cargo.toml", "pyo3"]
    # No `dep:pyo3` appears anywhere, so Cargo also creates the implicit
    # `pyo3` feature; `default` is the lane that puts it in a default build.
    assert pyo3["activating_features"] == ["default", "pyo3"]
    assert pyo3["in_default_feature"] is True
    assert pyo3["in_default"] is True
    sha2 = declared["Cargo.toml", "sha2"]
    assert sha2["activating_features"] == ["legacy"]
    assert sha2["in_default_feature"] is False
    assert sha2["in_default"] is False


def test_a_default_lane_reaches_through_a_local_feature(tmp_path: pathlib.Path) -> None:
    """`default = ["legacy"]` with `legacy = ["dep:sha2"]` enables `sha2`."""
    manifest = _feature_manifest(
        'sha2 = { version = "0.11.0", optional = true }',
        'default = ["legacy"]\nlegacy = ["dep:sha2"]',
    )

    sha2 = _feature_facts(tmp_path, manifest, "sha2", "0.11.0")

    assert sha2["activating_features"] == ["default", "legacy"]
    assert sha2["in_default_feature"] is True


def test_a_weak_dependency_feature_does_not_enable_it(
    tmp_path: pathlib.Path,
) -> None:
    """`serde?/derive` only reaches into an already-enabled `serde`."""
    manifest = _feature_manifest(
        'serde = { version = "1.0.0", optional = true }',
        'derive-all = ["serde?/derive"]',
    )

    serde = _feature_facts(tmp_path, manifest, "serde", "1.0.0")

    # Cargo's implicit feature named after the dependency still enables it,
    # even though the weak item alone does not.
    assert serde["activating_features"] == ["serde"]
    assert serde["in_default_feature"] is False


def test_a_dep_item_suppresses_the_implicit_feature(tmp_path: pathlib.Path) -> None:
    """`dep:<key>` anywhere in `[features]` removes Cargo's implicit lane."""
    manifest = _feature_manifest(
        'sha2 = { version = "0.11.0", optional = true }',
        'legacy = ["dep:sha2"]',
    )

    sha2 = _feature_facts(tmp_path, manifest, "sha2", "0.11.0")

    assert sha2["activating_features"] == ["legacy"]


def test_an_action_pin_beside_a_floating_reference_is_ambiguous(
    tmp_path: pathlib.Path,
) -> None:
    """One SHA and one `v4` reference is not one copied identity."""
    _write(
        tmp_path,
        ".concordat",
        "dependencies:\n  derived_inputs:\n    - id: checkout-pin\n"
        "      comparator: equal\n      canonical:\n        action:\n"
        "          uses: actions/checkout\n"
        "          path: .github/workflows/ci.yml\n      reviewed:\n"
        f"        - sha: {'b' * 40}\n"
        "          provenance: reviewed in the pinning change\n"
        "      rationale: the checkout action is pinned to one reviewed commit\n"
        "      review_trigger: review when the action is upgraded\n",
    )
    _write(
        tmp_path,
        ".github/workflows/ci.yml",
        "name: ci\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n"
        f"    steps:\n      - uses: actions/checkout@{'a' * 40}\n"
        "      - uses: actions/checkout@v4\n",
    )
    _write(
        tmp_path,
        ".github/dependabot.yml",
        "version: 2\nupdates:\n  - package-ecosystem: github-actions\n"
        "    directory: /\n    schedule:\n      interval: daily\n",
    )

    derived = build_dependency_family_envelope(tmp_path)["derived_inputs"][0]

    assert derived["canonical"]["status"] == "ambiguous"
    assert "disagree" in (derived["canonical"]["reason"] or "")


def test_a_same_name_feature_replaces_the_implicit_lane(
    tmp_path: pathlib.Path,
) -> None:
    """Record a same-name feature as replacing Cargo's implicit lane.

    An explicit `serde = []` takes that name, so enabling it does not enable
    the optional dependency; a strong `serde/derive` lane still does.
    """
    manifest = _feature_manifest(
        'serde = { version = "1.0.0", optional = true }',
        'serde = []\nderive-all = ["serde/derive"]',
    )

    serde = _feature_facts(tmp_path, manifest, "serde", "1.0.0")

    # `derive-all` is a strong `serde/derive` lane and still enables it, while
    # the same-name `serde = []` feature does not.
    assert serde["activating_features"] == ["derive-all"]
    assert serde["in_default_feature"] is False


def test_a_symlinked_pyproject_is_not_read(tmp_path: pathlib.Path) -> None:
    """A link could point outside the checkout, so it is not evidence."""
    outside = tmp_path.parent / "outside.toml"
    outside.write_text(
        '[project]\nname = "demo"\nversion = "0.1.0"\n'
        'dependencies = ["typing-extensions>=4,<5"]\n',
        encoding="utf-8",
    )
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "pyproject.toml").symlink_to(outside)
    _write(tmp_path, ".github/dependabot.yml", _CATCH_ALL_CONFIG)

    envelope = build_dependency_family_envelope(tmp_path)

    assert any("symbolic link" in problem for problem in envelope["problems"]), (
        envelope["problems"]
    )
    assert "nested/pyproject.toml" not in {
        d["manifest"] for d in envelope["declarations"]
    }


@pytest.mark.parametrize(
    ("member", "workspace", "expected"),
    [
        # `expected` is a value under test, not a mode flag, so the boolean
        # parameter is compared rather than used to branch.
        pytest.param({}, {}, True, id="neither-mentions-it"),
        pytest.param({"default-features": False}, {}, False, id="both-disable-it"),
        pytest.param(
            {"default-features": False},
            {"default-features": False},
            False,
            id="workspace-disables-it",
        ),
        pytest.param(
            {"default-features": False},
            {"default-features": True},
            None,
            id="member-override-cargo-may-ignore",
        ),
    ],
)
def test_an_inherited_default_features_override_that_cargo_may_ignore_is_unknown(
    tmp_path: pathlib.Path,
    member: dict[str, object],
    workspace: dict[str, object],
    *,
    expected: bool | None,
) -> None:
    """Cargo honours a member's override only from edition 2024 with Rust 1.99.

    Before that it is ignored or rejected unless the workspace table also
    disables defaults, and the audit does not read the member's edition or the
    resolving toolchain. Reporting either answer would be a guess.
    """

    def table(fields: dict[str, object]) -> str:
        """Render one dependency table's extra keys as TOML."""
        return "".join(
            f", {key} = {str(value).lower()}" for key, value in fields.items()
        )

    _write(
        tmp_path,
        "Cargo.toml",
        '[workspace]\nmembers = ["native"]\n\n[workspace.dependencies]\n'
        f'pyo3 = {{ version = "0.28.3"{table(workspace)} }}\n',
    )
    _write(
        tmp_path,
        "native/Cargo.toml",
        '[package]\nname = "native"\nversion = "0.1.0"\n\n'
        f"[dependencies]\npyo3 = {{ workspace = true{table(member)} }}\n",
    )
    _write(
        tmp_path,
        "Cargo.lock",
        'version = 4\n\n[[package]]\nname = "native"\nversion = "0.1.0"\n'
        'dependencies = ["pyo3"]\n\n[[package]]\nname = "pyo3"\nversion = "0.28.3"\n',
    )
    _write(
        tmp_path,
        ".github/dependabot.yml",
        "version: 2\nupdates:\n  - package-ecosystem: cargo\n    directory: /\n"
        "    schedule:\n      interval: daily\n    groups:\n"
        "      minor-and-patch:\n        patterns: ['*']\n"
        "        update-types: [minor, patch]\n",
    )

    declared = _by_package(build_dependency_family_envelope(tmp_path))
    pyo3 = declared["native/Cargo.toml", "pyo3"]

    assert pyo3["default_features"] is expected
