"""Specify how a declaration is resolved to one exact locked package identity.

A type-identity relationship is a claim about resolved identities. The facts
must name the exact entry the lock records, repeat the owner's edges to the
other members, and refuse to pick one of several plausible entries.
"""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.dependency_family_resolution import (
    CargoScope,
    Lane,
    PythonScope,
    package_id,
    parse_cargo_version,
    resolve_cargo,
    resolve_python,
)

if typ.TYPE_CHECKING:
    from concordat.rules.dependency_family_resolution_facts import Resolution

_LOCK: typ.Final[dict[str, object]] = {
    "version": 4,
    "package": [
        {
            "name": "demo",
            "version": "0.1.0",
            "dependencies": [
                "pyo3 0.28.3",
                "pyo3-build-config 0.28.3",
                "serde-pyobject 0.9.0",
            ],
        },
        {"name": "pyo3", "version": "0.28.3"},
        {"name": "pyo3-build-config", "version": "0.28.3"},
        {"name": "serde-pyobject", "version": "0.8.0"},
        {"name": "serde-pyobject", "version": "0.9.0"},
    ],
}


def test_a_package_is_resolved_to_the_one_entry_its_requirement_admits() -> None:
    """Two locked serde-pyobject versions are narrowed by the declaration."""
    resolved = resolve_cargo(
        _LOCK,
        "Cargo.lock",
        {("serde-pyobject", None): "0.8.0"},
        CargoScope("demo", "0.1.0", {"pyo3", "serde-pyobject"}),
    )

    bridge = resolved["serde-pyobject", None]
    assert bridge["package_id"] == "serde-pyobject 0.8.0"
    assert bridge["reason"] is None
    # The owner links the 0.9.0 entry, so the declaration's direct identity is
    # not the one the rest of the workspace was built against. The owner also
    # depends on pyo3, but that is coexistence, not a link from this package.
    assert bridge["member_edges"]["serde-pyobject"] == ["serde-pyobject 0.9.0"]
    assert bridge["member_edges"]["pyo3"] == []


def test_an_ambiguous_package_is_not_silently_chosen() -> None:
    """Without an owning edge, two admitted entries make the identity unknown."""
    resolved = resolve_cargo(
        _LOCK,
        "Cargo.lock",
        {("serde-pyobject", None): "*"},
        CargoScope(None, None, {"serde-pyobject"}),
    )

    assert resolved["serde-pyobject", None]["package_id"] is None
    assert resolved["serde-pyobject", None]["reason"] == (
        "serde-pyobject has more than one locked version"
    )


def test_the_owner_edge_selects_between_identical_versions() -> None:
    """An owning edge distinguishes entries the version alone cannot."""
    lock: dict[str, object] = {
        "version": 4,
        "package": [
            {
                "name": "demo",
                "version": "0.1.0",
                "dependencies": [
                    "serde-pyobject 0.9.0 (registry+https://example.test/index)"
                ],
            },
            {
                "name": "serde-pyobject",
                "version": "0.9.0",
                "source": "registry+https://example.test/index",
            },
            {
                "name": "serde-pyobject",
                "version": "0.9.0",
                "source": "registry+https://other.test/index",
            },
        ],
    }

    resolved = resolve_cargo(
        lock,
        "Cargo.lock",
        {("serde-pyobject", None): "0.9.0"},
        CargoScope("demo", "0.1.0", {"serde-pyobject"}),
    )["serde-pyobject", None]

    assert resolved["reason"] is None
    assert resolved["package_id"] == (
        "serde-pyobject 0.9.0 (registry+https://example.test/index)"
    )


def test_a_package_absent_from_the_lock_says_so() -> None:
    """A missing entry is evidence, never an empty identity that might pass."""
    resolved = resolve_cargo(
        _LOCK,
        "Cargo.lock",
        {("sha2", None): "0.10.0"},
        CargoScope("demo", "0.1.0", {"sha2"}),
    )

    assert resolved["sha2", None]["versions"] == []
    assert resolved["sha2", None]["reason"] == "sha2 is not in the lock"


def test_a_virtual_workspace_links_members_through_the_resolved_entry() -> None:
    """The resolved entry's own edges, not a sibling edge, link two members."""
    lock: dict[str, object] = {
        "version": 4,
        "package": [
            {
                "name": "native",
                "version": "0.1.0",
                "dependencies": ["pyo3", "pyo3-build-config"],
            },
            {
                "name": "pyo3",
                "version": "0.28.3",
                "dependencies": ["pyo3-build-config 0.28.3"],
            },
            {"name": "pyo3-build-config", "version": "0.28.3"},
        ],
    }

    resolved = resolve_cargo(
        lock,
        "Cargo.lock",
        {("pyo3", None): "0.28.3", ("pyo3-build-config", None): "0.28.3"},
        CargoScope("native", "0.1.0", {"pyo3", "pyo3-build-config"}),
    )

    assert resolved["pyo3", None]["member_edges"]["pyo3-build-config"] == [
        "pyo3-build-config 0.28.3"
    ]
    # The owner depends on both, but that only shows coexistence: the
    # declaration of pyo3-build-config records no link to pyo3.
    assert resolved["pyo3-build-config", None]["member_edges"]["pyo3"] == []


def test_python_names_are_resolved_in_their_normalised_form() -> None:
    """The uv root's edge uses the PEP 503 spelling Dependabot matches."""
    document: dict[str, object] = {
        "version": 1,
        "package": [
            {
                "name": "demo",
                "version": "0.1.0",
                "source": {"virtual": "."},
                "dependencies": [{"name": "Typing_Extensions"}],
            },
            {"name": "typing-extensions", "version": "4.12.0"},
        ],
    }

    resolved = resolve_python(
        document,
        "uv.lock",
        {"typing-extensions": ">=4,<5"},
        PythonScope({"typing-extensions"}),
    )

    assert resolved["typing-extensions"]["package_id"] == "typing-extensions 4.12.0"
    assert resolved["typing-extensions"]["member_edges"]["typing-extensions"] == [
        "typing-extensions 4.12.0"
    ]


def test_an_identity_is_stable_and_names_its_source_when_it_has_one() -> None:
    """Two registries may serve one name and version; the identity keeps them apart."""
    assert package_id("pyo3", "0.28.3") == "pyo3 0.28.3"
    assert package_id("pyo3", "0.28.3", "registry+https://example") == (
        "pyo3 0.28.3 (registry+https://example)"
    )


def test_a_manifest_version_must_be_parseable_to_resolve_the_owner() -> None:
    """A workspace placeholder such as `version.workspace = true` is not usable."""
    assert parse_cargo_version("0.1.0") == "0.1.0"
    assert parse_cargo_version({"workspace": True}) is None


def test_a_stale_single_locked_version_is_not_resolved() -> None:
    """A lone lock entry the declaration excludes is a stale lock, not a match."""
    lock: dict[str, object] = {
        "version": 4,
        "package": [
            {"name": "demo", "version": "0.1.0", "dependencies": ["foo 1.0.0"]},
            {"name": "foo", "version": "1.0.0"},
        ],
    }

    resolved = resolve_cargo(
        lock,
        "Cargo.lock",
        {("foo", None): "2.0.0"},
        CargoScope("demo", "0.1.0", {"foo"}),
    )["foo", None]

    assert resolved["package_id"] is None
    assert resolved["reason"] == "foo 1.0.0 in the lock does not satisfy 2.0.0"


def test_a_uv_identity_and_edge_keep_the_entry_source() -> None:
    """Two URLs may serve one name and version; the owner's edge picks its own."""
    document: dict[str, object] = {
        "version": 1,
        "package": [
            {
                "name": "demo",
                "version": "0.1.0",
                "source": {"virtual": "."},
                "dependencies": [
                    {
                        "name": "foo",
                        "version": "1.0.0",
                        "source": {"registry": "https://example.test/simple"},
                    }
                ],
            },
            {
                "name": "foo",
                "version": "1.0.0",
                "source": {"registry": "https://example.test/simple"},
            },
            {
                "name": "foo",
                "version": "1.0.0",
                "source": {"registry": "https://other.test/simple"},
            },
        ],
    }

    resolved = resolve_python(
        document,
        "uv.lock",
        {"foo": "==1.0.0"},
        PythonScope({"foo"}),
    )["foo"]

    identity = "foo 1.0.0 (registry=https://example.test/simple)"
    assert resolved["reason"] is None
    assert resolved["package_id"] == identity
    assert resolved["member_edges"]["foo"] == [identity]


def test_an_extra_lane_edge_selects_the_extra_version() -> None:
    """A `test` extra's own lock edge selects its version, not a normal one."""
    document: dict[str, object] = {
        "version": 1,
        "package": [
            {
                "name": "demo",
                "version": "0.1.0",
                "source": {"virtual": "."},
                "dependencies": [{"name": "dep", "version": "1.4.0"}],
                "optional-dependencies": {
                    "test": [{"name": "dep", "version": "1.2.0"}],
                },
            },
            {"name": "dep", "version": "1.2.0"},
            {"name": "dep", "version": "1.4.0"},
        ],
    }

    resolved = resolve_python(
        document,
        "uv.lock",
        {"dep": ">=1,<2"},
        PythonScope({"dep"}, None, Lane("optional-dependencies", "test")),
    )["dep"]

    assert resolved["reason"] is None
    assert resolved["package_id"] == "dep 1.2.0"


def test_a_marker_specific_edge_selects_its_lane() -> None:
    """Two markers on one specifier keep their own lock edges."""
    document: dict[str, object] = {
        "version": 1,
        "package": [
            {
                "name": "demo",
                "version": "0.1.0",
                "source": {"virtual": "."},
                "dependencies": [
                    {
                        "name": "dep",
                        "version": "1.2.0",
                        "marker": "python_version < '3.13'",
                    },
                    {
                        "name": "dep",
                        "version": "1.4.0",
                        "marker": "python_version >= '3.13'",
                    },
                ],
            },
            {"name": "dep", "version": "1.2.0"},
            {"name": "dep", "version": "1.4.0"},
        ],
    }

    older = resolve_python(
        document,
        "uv.lock",
        {"dep": ">=1,<2"},
        PythonScope({"dep"}, None, Lane(marker="python_version < '3.13'")),
    )["dep"]
    newer = resolve_python(
        document,
        "uv.lock",
        {"dep": ">=1,<2"},
        PythonScope({"dep"}, None, Lane(marker="python_version >= '3.13'")),
    )["dep"]

    assert older["package_id"] == "dep 1.2.0"
    assert newer["package_id"] == "dep 1.4.0"


@pytest.mark.parametrize(
    "packages",
    [
        pytest.param(
            [
                {"name": "demo", "version": "0.1.0", "dependencies": ["bridge 1.0.0"]},
                {
                    "name": "bridge",
                    "version": "1.0.0",
                    "source": "registry+https://example.test/index",
                },
                {"name": "bridge", "version": "1.0.0"},
            ],
            id="edge-prefers-local",
        ),
        pytest.param(
            [
                {"name": "demo", "version": "0.1.0", "dependencies": ["bridge 1.0.0"]},
                {"name": "demo", "version": "0.1.0", "source": "registry+https://x"},
                {"name": "bridge", "version": "1.0.0"},
            ],
            id="owner-prefers-local",
        ),
    ],
)
def test_the_local_entry_is_preferred_over_a_registry_one(
    packages: list[dict[str, object]],
) -> None:
    """A local crate and a registry one can share a name and version.

    Cargo omits `source` for a local package, so a source-less entry is the
    local one whether it is the owner being read or the entry an edge names.
    Table order must not decide it.
    """
    resolved = resolve_cargo(
        {"version": 4, "package": packages},
        "Cargo.lock",
        {("bridge", None): "1.0.0"},
        CargoScope("demo", "0.1.0", {"bridge", "demo"}),
    )["bridge", None]

    assert resolved["reason"] is None
    assert resolved["package_id"] == "bridge 1.0.0"
    assert resolved["member_edges"]["bridge"] == ["bridge 1.0.0"]


_GIT_BRIDGE: typ.Final = "git+https://example.test/bridge?rev=abc"
_REGISTRY_ENTRY: typ.Final[dict[str, object]] = {
    "name": "bridge",
    "version": "1.0.0",
    "source": "registry+https://example.test/index",
}


def _bridge_lock(*entries: dict[str, object]) -> dict[str, object]:
    """Return a lock whose owner depends on one bridge entry."""
    return {
        "version": 4,
        "package": [
            {"name": "demo", "version": "0.1.0", "dependencies": ["bridge 1.0.0"]},
            *entries,
        ],
    }


def _resolve_bridge(lock: dict[str, object], source: str | None) -> Resolution:
    """Return the resolution of the bridge package from *source*."""
    return resolve_cargo(
        lock,
        "Cargo.lock",
        {("bridge", source): "1.0.0"},
        CargoScope("demo", "0.1.0", {"bridge"}),
    )["bridge", source]


_GIT_BASE: typ.Final = "https://example.test/bridge"


def _git_entry(source: str) -> dict[str, object]:
    """Return a bridge lock entry recorded from *source*."""
    return {"name": "bridge", "version": "1.0.0", "source": source}


@pytest.mark.parametrize(
    ("declared", "locked", "resolved"),
    [
        pytest.param(
            f"git+{_GIT_BASE}/?rev=abc",
            _GIT_BRIDGE,
            f"bridge 1.0.0 ({_GIT_BRIDGE})",
            id="declared-rev-selects-its-source",
        ),
        pytest.param(
            f"git+{_GIT_BASE}?branch=main",
            f"git+{_GIT_BASE}.git?branch=main#abc123",
            f"bridge 1.0.0 (git+{_GIT_BASE}.git?branch=main#abc123)",
            id="reference-query-and-commit-fragment",
        ),
        pytest.param(
            f"git+{_GIT_BASE}?branch=next",
            f"git+{_GIT_BASE}?branch=main#abc123",
            None,
            id="another-branch-is-another-source",
        ),
        pytest.param(
            f"git+{_GIT_BASE}",
            f"git+{_GIT_BASE}?branch=next#abc123",
            None,
            id="default-branch-does-not-adopt-next",
        ),
        pytest.param(
            f"git+{_GIT_BASE}",
            f"git+{_GIT_BASE}#abc123",
            f"bridge 1.0.0 (git+{_GIT_BASE}#abc123)",
            id="default-branch-records-only-the-commit",
        ),
    ],
)
def test_a_git_source_matches_the_entry_cargo_records_for_it(
    declared: str, locked: str, resolved: str | None
) -> None:
    """Cargo's git source is the canonical URL, the reference and the commit.

    A declaration names a URL and optionally a `branch`, `tag` or `rev`; the
    lock records the canonical URL, the reference it resolved as a query and
    the exact commit as a fragment. A query-less declaration tracks the
    default branch, whose locked source carries no query at all, so a locked
    `?branch=next` is a different source even when nothing else matches.
    """
    outcome = _resolve_bridge(_bridge_lock(_git_entry(locked)), declared)

    assert outcome["package_id"] == resolved
    if resolved is None:
        assert "not in the lock" in (outcome["reason"] or "")


def test_a_git_source_selects_between_two_locked_sources() -> None:
    """A declaration's own source wins over another entry of the same name."""
    resolved = _resolve_bridge(
        _bridge_lock(_git_entry(_GIT_BRIDGE), _REGISTRY_ENTRY), _GIT_BRIDGE
    )

    assert resolved["reason"] is None
    assert resolved["package_id"] == f"bridge 1.0.0 ({_GIT_BRIDGE})"


def test_a_git_source_that_the_lock_does_not_record_is_unresolved() -> None:
    """A declared source with no matching entry never falls back to a registry."""
    resolved = _resolve_bridge(_bridge_lock(_REGISTRY_ENTRY), _GIT_BRIDGE)

    assert resolved["package_id"] is None
    assert resolved["reason"] == f"bridge is not in the lock from {_GIT_BRIDGE}"


def test_a_named_registry_stays_indeterminate_rather_than_narrowing() -> None:
    """A registry name is not a lock URL, so it never rejects a lone entry."""
    resolved = _resolve_bridge(_bridge_lock(_REGISTRY_ENTRY), "registry:internal")

    assert resolved["reason"] is None
    assert resolved["package_id"] == (
        "bridge 1.0.0 (registry+https://example.test/index)"
    )
