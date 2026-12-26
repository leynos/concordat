"""Specify how Cargo's feature lanes and workspace inheritance are read.

A Cargo edge is activated by more than the table it sits in: `[features]`
decides which optional dependencies a build includes, and an inherited
`default-features = false` against a workspace that enables defaults is
rejected or ignored by edition, which this audit does not read. These facts
decide whether a relationship's members are actually built together.
"""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.dependency_family_envelope import (
    build_dependency_family_envelope,
)
from tests.unit.test_dependency_family_envelope import _by_package, _write

if typ.TYPE_CHECKING:
    import pathlib

    from concordat.rules.dependency_family_facts import Declaration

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


def test_a_direct_dependency_keeps_its_own_default_features(
    tmp_path: pathlib.Path,
) -> None:
    """A direct dependency is not inherited just because the table knows it.

    `inherited` holds every workspace dependency when the manifest inherits
    any of them, so keying inheritance off that table would let the workspace's
    `default-features = false` override a member's direct declaration. Cargo
    uses the member's own value. `serde` is the inherited dependency, so the
    table does contain `pyo3`, which the member declares directly.
    """
    _write(
        tmp_path,
        "Cargo.toml",
        '[workspace]\nmembers = ["native"]\n\n[workspace.dependencies]\n'
        'pyo3 = { version = "0.28.3", default-features = false }\nserde = "1"\n',
    )
    _write(
        tmp_path,
        "native/Cargo.toml",
        '[package]\nname = "native"\nversion = "0.1.0"\n\n'
        '[dependencies]\npyo3 = "0.28.3"\nserde = { workspace = true }\n',
    )
    _write(
        tmp_path,
        "Cargo.lock",
        'version = 4\n\n[[package]]\nname = "native"\nversion = "0.1.0"\n'
        'dependencies = ["pyo3", "serde"]\n\n'
        '[[package]]\nname = "pyo3"\nversion = "0.28.3"\n\n'
        '[[package]]\nname = "serde"\nversion = "1.0.0"\n',
    )
    _write(tmp_path, ".github/dependabot.yml", _CATCH_ALL_CONFIG)

    declared = _by_package(build_dependency_family_envelope(tmp_path))

    assert declared["native/Cargo.toml", "pyo3"]["default_features"] is True
    assert declared["native/Cargo.toml", "serde"]["default_features"] is True


@pytest.mark.parametrize(
    ("member", "workspace", "expected"),
    [
        # `expected` is a value under test, not a mode flag, so the boolean
        # parameter is compared rather than used to branch.
        pytest.param({}, {}, True, id="neither-mentions-it"),
        pytest.param(
            {}, {"default-features": False}, False, id="workspace-disables-it"
        ),
        pytest.param(
            {"default-features": False},
            {"default-features": False},
            False,
            id="both-disable-it",
        ),
        pytest.param(
            {"default-features": True},
            {"default-features": False},
            True,
            id="member-enables-what-workspace-disables",
        ),
        pytest.param(
            {"default-features": False}, {}, None, id="override-cargo-may-ignore"
        ),
        pytest.param(
            {"default-features": False},
            {"default-features": True},
            None,
            id="override-beside-an-explicit-default",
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
    """Cargo's merge turns defaults on for a member `true`, and is edition-bound.

    A member's `default-features = true` enables defaults a workspace table
    disables. The reverse override is rejected in edition 2024 and ignored with
    a warning before it, and the audit reads neither the member's edition nor
    the resolving toolchain, so reporting either answer would be a guess.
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
