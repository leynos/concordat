"""Properties of Dependabot group coverage over generated configurations.

The coverage fact answers one question: which group takes a package first, and
is it a catch-all. The answer depends on document order, on pattern and
exclusion forms, and on how an entry's directory glob reads. The oracle here
is written from those rules with string operations only, so it shares no code
with the builder's `fnmatch` and regular-expression handling.
"""

from __future__ import annotations

import operator
import pathlib
import tempfile
import typing as typ

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from concordat.rules.dependency_family_coverage import (
    CoverageContext,
    Target,
    coverage,
    declaration_type,
)
from concordat.rules.dependency_family_envelope import (
    build_dependency_family_envelope,
)
from concordat.rules.dependency_family_facts import monitoring_coverage

if typ.TYPE_CHECKING:
    from concordat.rules.dependabot_envelope import ConfigFile

_NAMES: typ.Final = ("pyo3", "pyo3-build-config", "serde", "serde-json", "rstest")
_PATTERNS: typ.Final = ("pyo3", "pyo3-*", "serde*", "*", "rstest", "zzz")

_package = st.sampled_from(_NAMES)
_pattern_lists = st.lists(st.sampled_from(_PATTERNS), min_size=1, max_size=3)
_group_specs = st.lists(
    st.tuples(_pattern_lists, st.lists(st.sampled_from(_PATTERNS), max_size=2)),
    min_size=1,
    max_size=4,
)


def _matches(pattern: str, name: str) -> bool:
    """Return whether *pattern* (exact, `*` or `prefix*`) names *name*."""
    if pattern == "*":
        return True
    if pattern.endswith("*"):
        return name.startswith(pattern[:-1])
    return name == pattern


def _config(
    groups: list[tuple[list[str], list[str]]],
    directory: str,
    ignore: list[str],
    *,
    ecosystem: str = "cargo",
) -> ConfigFile:
    """Return a decoded configuration whose one entry holds *groups* in order."""
    named = {
        f"g{index}": {"patterns": patterns, "exclude-patterns": excluded}
        for index, (patterns, excluded) in enumerate(groups)
    }
    entry = {
        "package-ecosystem": ecosystem,
        "directory": directory,
        "groups": named,
        "ignore": [{"dependency-name": name} for name in ignore],
    }
    return {
        "path": ".github/dependabot.yml",
        "parsed": {"version": 2, "updates": [entry]},
        "error": None,
        "group_order": [list(named)],
    }


def _group_takes(patterns: list[str], excluded: list[str], package: str) -> bool:
    """Return whether one group takes *package* and is not excluded from it."""
    if not any(_matches(pattern, package) for pattern in patterns):
        return False
    return not any(_matches(pattern, package) for pattern in excluded)


def _expected_groups(
    groups: list[tuple[list[str], list[str]]], package: str
) -> list[str]:
    """Return the groups that take *package*, in document order."""
    return [
        f"g{index}"
        for index, (patterns, excluded) in enumerate(groups)
        if _group_takes(patterns, excluded, package)
    ]


def _narrow_groups(
    groups: list[tuple[list[str], list[str]]], expected: list[str]
) -> list[str]:
    """Return the groups that are both matching and narrow."""
    return [
        f"g{index}"
        for index, (patterns, _) in enumerate(groups)
        if f"g{index}" in expected and "*" not in patterns
    ]


@given(groups=_group_specs, package=_package)
def test_the_first_group_in_document_order_takes_the_package(
    groups: list[tuple[list[str], list[str]]], package: str
) -> None:
    """The first matching, unexcluded group wins; `*` alone is the catch-all."""
    expected = _expected_groups(groups, package)
    # A group carrying `*` anywhere spans every package, so it is a catch-all
    # even when it also names the family.
    narrow = _narrow_groups(groups, expected)

    fact = coverage(
        CoverageContext(_config(groups, "/", [])), "cargo", ["/"], Target(package)
    )

    assert fact["matching"] == expected
    assert fact["matching_narrow"] == narrow
    assert fact["group"] == (expected[0] if expected else None)
    assert fact["catch_all"] is (bool(expected) and expected[0] not in narrow)


def _glob_covers(glob: str, directory: str) -> bool:
    """Return whether *glob* covers *directory*, as Dependabot reads it."""
    wanted = [part for part in directory.split("/") if part]
    shape = [part for part in glob.split("/") if part]
    if shape == ["**"]:
        return True
    if shape == ["*"]:
        # As Ruby's File.fnmatch reads it, `*` may match nothing, so `/*`
        # reaches the root as well as every one-segment directory.
        return len(wanted) <= 1
    if shape == ["rust", "*"]:
        return len(wanted) == 2 and wanted[0] == "rust"
    return wanted == shape


@given(
    glob=st.sampled_from(["/", "/rust", "/rust/", "rust", "/*", "/**", "/rust/*"]),
    directory=st.sampled_from(["/", "/rust", "/rust/native", "/other"]),
)
def test_a_directory_glob_covers_what_dependabot_reads_it_to_cover(
    glob: str, directory: str
) -> None:
    """`*` stays in one segment, `**` spans segments and slashes are optional."""
    expected = _glob_covers(glob, directory)
    config = _config([(["*"], [])], glob, [])

    covered = (
        coverage(CoverageContext(config), "cargo", [directory], Target("serde"))[
            "entry"
        ]
        is not None
    )

    assert covered is expected


@given(ignored=st.lists(st.sampled_from(_PATTERNS), max_size=3), package=_package)
def test_an_ignore_rule_names_a_package_by_pattern(
    ignored: list[str], package: str
) -> None:
    """A wildcard `dependency-name` ignores every package it spans."""
    fact = coverage(
        CoverageContext(_config([], "/", ignored)), "cargo", ["/"], Target(package)
    )
    naming = [name for name in ignored if _matches(name, package)]

    assert fact["ignored"] is bool(naming)
    assert fact["held_back_by_update_type"] == dict.fromkeys(
        ("major", "minor", "patch"), bool(naming)
    )


@given(
    spelling=st.sampled_from([
        "Typing_Extensions",
        "typing.extensions",
        "typing-extensions",
    ])
)
def test_python_ignore_names_are_compared_normalised(spelling: str) -> None:
    """PEP 503 spellings of one package are one package to a Python ignore."""
    python = coverage(
        CoverageContext(_config([], "/", [spelling], ecosystem="pip")),
        "pip",
        ["/"],
        Target("typing-extensions"),
    )
    cargo = coverage(
        CoverageContext(_config([], "/", [spelling])),
        "cargo",
        ["/"],
        Target("typing-extensions"),
    )

    assert python["ignored"] is True
    assert cargo["ignored"] is (spelling == "typing-extensions")


_COMPONENTS: typ.Final = ("a", "b", "rust", "target", ".hidden", "vendor", "venv")
_SKIPPED: typ.Final = frozenset({"target", "vendor", "venv"})
_RELATED: typ.Final = (
    '[package]\nname = "x"\nversion = "0.1.0"\n[dependencies]\npyo3 = "0.28"\n'
)
_UNRELATED: typ.Final = (
    '[package]\nname = "x"\nversion = "0.1.0"\n[dependencies]\nserde = "1"\n'
)
_layouts = st.lists(
    st.tuples(
        st.lists(st.sampled_from(_COMPONENTS), max_size=3).map(tuple), st.booleans()
    ),
    max_size=6,
    unique_by=operator.itemgetter(0),
)


def _write_layout(
    checkout: pathlib.Path,
    layout: list[tuple[tuple[str, ...], bool]],
    *,
    declared: bool,
) -> None:
    """Write a Cargo manifest in each directory, and the declaration if asked."""
    for parts, related in layout:
        manifest = checkout.joinpath(*parts, "Cargo.toml")
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(_RELATED if related else _UNRELATED, encoding="utf-8")
    if declared:
        (checkout / ".concordat").write_text(
            "language:\n  rust:\n    surfaces: []\n", encoding="utf-8"
        )


def _is_eligible(parts: tuple[str, ...]) -> bool:
    """Return whether a manifest in *parts* is nested and outside skipped trees."""
    hidden = any(part.startswith(".") or part in _SKIPPED for part in parts)
    return bool(parts) and not hidden


def _is_named(parts: tuple[str, ...], *, related: bool, declared: bool) -> bool:
    """Return whether the audit must name a manifest at this layout position."""
    if not related:
        return False
    return _is_eligible(parts) or (declared and not parts)


@settings(deadline=None)
@given(layout=_layouts, declared=st.booleans())
def test_every_ungoverned_related_cargo_manifest_is_named_exactly_once(
    layout: list[tuple[tuple[str, ...], bool]], *, declared: bool
) -> None:
    """An empty declared surface list cannot hide a related manifest.

    Without a declaration the checkout root is the governed surface, so only a
    nested manifest can be outside it. Once the repository declares its
    surfaces, a root manifest no declaration governs is outside them like any
    other, and a relationship it consumes must be named.
    """
    expected = sorted(
        "/".join((*parts, "Cargo.toml"))
        for parts, related in layout
        if _is_named(parts, related=related, declared=declared)
    )
    with tempfile.TemporaryDirectory() as raw:
        checkout = pathlib.Path(raw)
        _write_layout(checkout, layout, declared=declared)
        problems = build_dependency_family_envelope(checkout)["problems"]

    marker = " is a Cargo manifest outside"
    named = sorted(p.split(marker, 1)[0] for p in problems if marker in p)
    assert named == expected


def test_a_patch_only_ignore_does_not_protect_the_breaking_class() -> None:
    """`ignored` is true, but only a breaking-class rule protects a tuple."""
    config = _config([], "/", [], ecosystem="pip")
    parsed = typ.cast("dict[str, object]", config["parsed"])
    updates = typ.cast("list[dict[str, object]]", parsed["updates"])
    updates[0]["ignore"] = [
        {
            "dependency-name": "maturin",
            "update-types": ["version-update:semver-patch"],
        }
    ]

    fact = coverage(
        CoverageContext(config),
        "pip",
        ["/"],
        Target("maturin", "1.13.3"),
    )

    assert fact["ignored"] is True
    assert fact["held_back_by_update_type"] == {
        "major": False,
        "minor": False,
        "patch": True,
    }
    assert fact["held_back_by_breaking"] is False


def _entries_config(*entries: dict[str, object]) -> ConfigFile:
    """Return a decoded configuration with *entries* in document order."""
    return {
        "path": ".github/dependabot.yml",
        "parsed": {"version": 2, "updates": list(entries)},
        "error": None,
        "group_order": [
            list(typ.cast("dict[str, object]", entry.get("groups") or {}))
            for entry in entries
        ],
    }


def _ignoring_entry(update_types: list[str] | None) -> dict[str, object]:
    """Return a cargo entry ignoring `pyo3` for *update_types*.

    A None *update_types* omits the key, so the rule covers every class.

    Returns
    -------
    dict[str, object]
        The Dependabot entry mapping.
    """
    rule: dict[str, object] = {"dependency-name": "pyo3"}
    if update_types is not None:
        rule["update-types"] = [
            f"version-update:semver-{update_type}" for update_type in update_types
        ]
    return {
        "package-ecosystem": "cargo",
        "directory": "/",
        "groups": {
            "minor-and-patch": {
                "patterns": ["*"],
                "update-types": ["minor", "patch"],
            }
        },
        "ignore": [rule],
    }


def test_a_class_is_held_back_only_when_every_job_ignores_it() -> None:
    """One job ignoring major and another patch leaves both classes free."""
    config = _entries_config(
        _ignoring_entry(["major"]),
        _ignoring_entry(["patch"]),
    )

    fact = coverage(CoverageContext(config), "cargo", ["/"], Target("pyo3", "0.28.3"))

    assert fact["held_back_by_update_type"] == {
        "major": False,
        "minor": False,
        "patch": False,
    }
    assert fact["held_back_by_breaking"] is False


def test_a_class_every_job_ignores_is_held_back() -> None:
    """An all-class rule beside a major rule holds only major back."""
    config = _entries_config(
        _ignoring_entry(["major"]),
        _ignoring_entry(None),
    )

    fact = coverage(CoverageContext(config), "cargo", ["/"], Target("pyo3", "0.28.3"))

    assert fact["held_back_by_update_type"] == {
        "major": True,
        "minor": False,
        "patch": False,
    }
    assert fact["held_back_by_breaking"] is True


def test_a_version_limited_rule_never_holds_a_class_back() -> None:
    """A `versions` list ignores only those versions, not the whole class."""
    entry = _ignoring_entry(["major"])
    rule = typ.cast("list[dict[str, object]]", entry["ignore"])[0]
    rule["versions"] = ["0.28.3"]

    fact = coverage(
        CoverageContext(_entries_config(entry)),
        "cargo",
        ["/"],
        Target("pyo3", "0.28.3"),
    )

    assert fact["held_back_by_update_type"] == {
        "major": False,
        "minor": False,
        "patch": False,
    }


def test_every_covering_job_records_its_own_group_selection() -> None:
    """A workspace member sees both its own job and the workspace-root job."""
    config = _entries_config(
        {
            "package-ecosystem": "cargo",
            "directory": "/native",
            "groups": {"pyo3": {"patterns": ["pyo3", "pyo3-build-config"]}},
        },
        {
            "package-ecosystem": "cargo",
            "directory": "/",
            "groups": {
                "minor-and-patch": {
                    "patterns": ["*"],
                    "update-types": ["minor", "patch"],
                }
            },
            "ignore": [{"dependency-name": "pyo3"}],
        },
    )

    fact = coverage(
        CoverageContext(config),
        "cargo",
        ["/native", "/"],
        Target("pyo3", "0.28.3"),
    )

    jobs = fact["jobs"]
    assert [job["entry"] for job in jobs] == [0, 1]
    member_major = jobs[0]["by_update_type"]["major"]
    assert member_major is not None
    assert member_major["group"] == "pyo3"
    assert jobs[1]["by_update_type"]["major"] is None
    root_minor = jobs[1]["by_update_type"]["minor"]
    assert root_minor is not None
    assert root_minor["catch_all"] is True
    assert jobs[1]["ignored_by_update_type"] == {
        "major": True,
        "minor": True,
        "patch": True,
    }
    assert jobs[0]["ignored_by_update_type"] == {
        "major": False,
        "minor": False,
        "patch": False,
    }


def test_a_member_job_does_not_hide_an_unignored_workspace_root_job() -> None:
    """A workspace member's coverage includes jobs for both applicable roots."""
    member = _ignoring_entry(None)
    member["directory"] = "/native"
    root = _ignoring_entry(None)
    root.pop("ignore")
    config = _entries_config(member, root)

    fact = coverage(
        CoverageContext(config),
        "cargo",
        ["/native", "/"],
        Target("pyo3", "0.28.3"),
    )

    assert fact["held_back_by_update_type"] == {
        "major": False,
        "minor": False,
        "patch": False,
    }
    assert fact["held_back_by_breaking"] is False
    assert fact["entry"] == 1


def test_a_multi_directory_entry_is_counted_once_for_holdback() -> None:
    """One job matching both member and root directories still holds back."""
    entry = _ignoring_entry(None)
    entry.pop("directory")
    entry["directories"] = ["/native", "/"]
    config = _entries_config(entry)

    fact = coverage(
        CoverageContext(config),
        "cargo",
        ["/native", "/"],
        Target("pyo3", "0.28.3"),
    )

    assert fact["held_back_by_update_type"] == {
        "major": True,
        "minor": True,
        "patch": True,
    }
    assert fact["held_back_by_breaking"] is True


def _branch_config(target_branch: str | None, ecosystem: str = "cargo") -> ConfigFile:
    """Return a one-entry configuration targeting *target_branch* when given."""
    entry: dict[str, object] = {
        "package-ecosystem": ecosystem,
        "directory": "/",
        "groups": {"family": {"patterns": ["*"]}},
    }
    if target_branch is not None:
        entry["target-branch"] = target_branch
    return {
        "path": ".github/dependabot.yml",
        "parsed": {"version": 2, "updates": [entry]},
        "error": None,
        "group_order": [["family"]],
    }


def test_a_target_branch_entry_naming_the_audited_branch_covers() -> None:
    """An entry explicitly targeting the audited branch still updates it."""
    fact = coverage(
        CoverageContext(_branch_config("main"), "main"),
        "cargo",
        ["/"],
        Target("serde"),
    )

    assert fact["entry"] == 0
    assert fact["reason"] is None


def test_a_target_branch_entry_for_another_branch_contributes_nothing() -> None:
    """A release-branch job says nothing about the audited branch's manifests."""
    covered, reason = monitoring_coverage(
        CoverageContext(_branch_config("release"), "main"),
        ["/"],
        native="cargo",
    )
    fact = coverage(
        CoverageContext(_branch_config("release"), "main"),
        "cargo",
        ["/"],
        Target("serde"),
    )

    assert fact["entry"] is None
    assert fact["reason"] == "no cargo entry covers /"
    assert covered == []
    assert reason is None


def test_an_unknown_audited_branch_keeps_target_branch_coverage_uncertain() -> None:
    """An unreadable branch leaves the entry unconfirmed, not missing coverage."""
    covered, reason = monitoring_coverage(
        CoverageContext(_branch_config("main", ecosystem="pip")),
        ["/"],
        native="uv",
    )
    fact = coverage(
        CoverageContext(_branch_config("main", ecosystem="pip")),
        "pip",
        ["/"],
        Target("maturin"),
    )

    assert "audited branch is unknown" in (fact["reason"] or "")
    assert "audited branch is unknown" in (reason or "")
    assert covered == []


def _typed_config() -> ConfigFile:
    """Return a pip configuration whose development group precedes production."""
    groups = {
        "dev": {"patterns": ["*"], "dependency-type": "development"},
        "prod": {"patterns": ["*"], "dependency-type": "production"},
        "any": {"patterns": ["*"]},
    }
    entry = {
        "package-ecosystem": "pip",
        "directory": "/",
        "groups": groups,
    }
    return {
        "path": ".github/dependabot.yml",
        "parsed": {"version": 2, "updates": [entry]},
        "error": None,
        "group_order": [list(groups)],
    }


def test_a_production_declaration_skips_a_development_only_group() -> None:
    """A pip production dependency is not taken by a development group."""
    fact = coverage(
        CoverageContext(_typed_config()),
        "pip",
        ["/"],
        Target("pytest", kind="production"),
    )

    assert fact["group"] == "prod"
    assert fact["matching"] == ["prod", "any"]


def test_a_development_declaration_skips_a_production_only_group() -> None:
    """A pip dependency group member is taken by the development group."""
    groups = {
        "prod": {"patterns": ["*"], "dependency-type": "production"},
        "dev": {"patterns": ["*"], "dependency-type": "development"},
    }
    config: ConfigFile = {
        "path": ".github/dependabot.yml",
        "parsed": {
            "version": 2,
            "updates": [
                {
                    "package-ecosystem": "pip",
                    "directory": "/",
                    "groups": groups,
                }
            ],
        },
        "error": None,
        "group_order": [list(groups)],
    }

    fact = coverage(
        CoverageContext(config), "pip", ["/"], Target("pytest", kind="development")
    )

    assert fact["group"] == "dev"
    assert fact["matching"] == ["dev"]


def test_a_group_without_dependency_type_takes_either_kind() -> None:
    """A group naming no type stays eligible, as Dependabot reads it."""
    for kind in ("production", "development"):
        fact = coverage(
            CoverageContext(_typed_config()), "pip", ["/"], Target("pytest", kind=kind)
        )
        assert "any" in fact["matching"]


def test_a_declaration_of_unknown_type_keeps_every_group_eligible() -> None:
    """An unestablished type must not exclude a group that names one."""
    fact = coverage(CoverageContext(_typed_config()), "pip", ["/"], Target("pytest"))

    assert fact["matching"] == ["dev", "prod", "any"]


@pytest.mark.parametrize(
    ("section", "kind"),
    [
        ("dependencies", "production"),
        ("dependency-groups:dev", "development"),
        ("build-system", "development"),
        ("optional-dependencies:lint", "development"),
        ("optional-dependencies:test", "development"),
        ("optional-dependencies:default", "production"),
        ("optional-dependencies:install_requires", "production"),
        ("optional-dependencies:dependencies", "production"),
    ],
)
def test_a_pip_declaration_is_classified_as_dependabot_reads_it(
    section: str, kind: str
) -> None:
    """The pip production check names three groups, and an extra can be one."""
    assert declaration_type("pip", section) == kind


def test_a_non_pip_declaration_has_no_group_type() -> None:
    """Cargo and uv groups do not support `dependency-type` grouping."""
    assert declaration_type("cargo", "dependencies") is None
    assert declaration_type("uv", "dependencies") is None
