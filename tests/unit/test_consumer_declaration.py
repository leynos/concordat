"""Audit consumer declarations through real checkouts and the real policy."""

from __future__ import annotations

import datetime as dt
import typing as typ

import pytest

from concordat.errors import OperationalRuleError
from concordat.rules import packages, runner
from concordat.rules.consumer_envelope import (
    ENVELOPE_KIND,
    build_consumer_envelope,
)
from concordat.rules.consumer_features import closure, feature_facts, feature_graph

if typ.TYPE_CHECKING:
    import pathlib

RULE_ID = "rust-consumer-compatibility"
TABLE = """
[package.metadata.df12.consumer]
canary = "consumer/canary.rs"
no-default-features = true
"""
TODAY = dt.date(2027, 1, 1)


def put(root: pathlib.Path, relative: str, text: str) -> None:
    """Write *text* to *relative* under *root*, creating directories."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def package(name: str, *, keys: str = 'rust-version = "1.90"', rest: str = "") -> str:
    """Return a package manifest."""
    return f'[package]\nname = "{name}"\nversion = "0.1.0"\n{keys}\n{rest}'


def library(root: pathlib.Path, manifest: str, directory: str = "") -> None:
    """Write one library crate."""
    put(root, f"{directory}Cargo.toml", manifest)
    put(root, f"{directory}src/lib.rs", "")


def messages(root: pathlib.Path) -> list[str]:
    """Return the messages of the real policy's findings."""
    result = runner.run_rule(RULE_ID, root)
    assert all(f.severity == "warning" for f in result.findings), "advisory only"
    return [f.message for f in result.findings]


def test_members_are_walked_and_inherit_from_the_workspace(
    tmp_path: pathlib.Path,
) -> None:
    """No `.concordat` entry is needed for a member to be judged."""
    put(
        tmp_path,
        "Cargo.toml",
        '[workspace]\nmembers = ["crates/*"]\n'
        '[workspace.package]\nrust-version = "1.90"\npublish = false\n',
    )
    inherited = "rust-version.workspace = true\npublish.workspace = true"
    library(tmp_path, package("one", keys=inherited), "crates/one/")

    crates = build_consumer_envelope(tmp_path, today=TODAY)["crates"]

    assert [(c["name"], c["publish"], c["rust_version"]) for c in crates] == [
        ("one", "never", "1.90")
    ]


def test_a_path_dependency_is_a_member(tmp_path: pathlib.Path) -> None:
    """Cargo enrols a crate a member depends on by path."""
    library(
        tmp_path,
        package("root", rest='[workspace]\n[dependencies]\ninner = { path = "in" }\n'),
    )
    library(tmp_path, package("inner"), "in/")

    crates = build_consumer_envelope(tmp_path, today=TODAY)["crates"]

    assert sorted(c["name"] for c in crates) == ["inner", "root"]


@pytest.mark.parametrize(
    ("features", "optional", "uncovered"),
    [
        ({"yaml": ["dep:serde"]}, ["serde"], ["yaml"]),
        ({"yaml": ["serde/derive"]}, ["serde"], ["serde", "yaml"]),
        ({"a": ["b"], "b": ["dep:serde"]}, ["serde"], ["a", "b"]),
        ({"default": ["b"], "b": ["dep:serde"]}, ["serde"], []),
        ({"weak": ["serde?/derive"], "s": ["dep:serde"]}, ["serde"], ["s"]),
        ({"plain": []}, ["serde"], ["serde"]),
    ],
)
def test_features_that_reach_an_optional_dependency_need_a_place(
    features: dict[str, list[str]], optional: list[str], uncovered: list[str]
) -> None:
    """The closure follows Cargo: `dep:`, `x/y`, implicit and weak features."""
    manifest: dict[str, object] = {
        "features": features,
        "dependencies": {name: {"optional": True} for name in optional},
    }

    assert feature_facts(manifest, {})["uncovered"] == uncovered


@pytest.mark.parametrize("tree", ["vendor", "third_party", "patches"])
def test_a_vendored_copy_is_not_judged(tmp_path: pathlib.Path, tree: str) -> None:
    """A third-party copy reached by a path dependency is not the estate's."""
    dependency = f'\n[dependencies]\nother = {{ path = "{tree}/other" }}\n[workspace]\n'
    library(tmp_path, package("one", keys="publish = false", rest=dependency))
    library(tmp_path / tree / "other", package("other"))

    assert messages(tmp_path) == []


def test_the_package_resolves_to_its_own_envelope() -> None:
    """The manifest's declared input and the registration agree."""
    declared = packages._declared_input_kind(packages.rule_package_dir(RULE_ID))

    assert declared == ENVELOPE_KIND
    assert RULE_ID in packages.PACKAGE_ENVELOPE_BUILDERS


@pytest.mark.parametrize("pointer", ["", 'workspace = "../.."\n'])
def test_a_member_governed_alone_inherits_from_its_workspace(
    tmp_path: pathlib.Path, pointer: str
) -> None:
    """The workspace that owns a member need not be a governed surface."""
    put(
        tmp_path,
        "Cargo.toml",
        '[workspace]\nmembers = ["crates/one"]\n[workspace.package]\npublish = false\n',
    )
    keys = f"publish.workspace = true\n{pointer}"
    library(tmp_path, package("one", keys=keys), "crates/one/")
    put(
        tmp_path,
        ".concordat",
        "language:\n  rust:\n    surfaces:\n"
        "      - path: crates/one/Cargo.toml\n        role: crate\n",
    )

    assert messages(tmp_path) == []


@pytest.mark.parametrize("tree", ["vendor", "examples"])
def test_an_unreadable_manifest_in_a_pruned_tree_is_not_reported(
    tmp_path: pathlib.Path, tree: str
) -> None:
    """What the audit does not judge cannot make it indeterminate."""
    put(tmp_path, "Cargo.toml", f'[workspace]\nmembers = ["{tree}/broken"]\n')
    put(tmp_path, f"{tree}/broken/Cargo.toml", "not toml [")

    assert messages(tmp_path) == []


def test_a_required_dependency_reference_enables_no_local_feature() -> None:
    """`serde/derive` leaves the feature `serde` alone when `serde` is required."""
    manifest: dict[str, object] = {
        "features": {"default": ["serde/derive"], "serde": ["dep:log"]},
        "dependencies": {"serde": {}, "log": {"optional": True}},
    }

    assert feature_facts(manifest, {})["uncovered"] == ["serde"]


def test_a_binary_that_turns_library_discovery_off_is_not_judged(
    tmp_path: pathlib.Path,
) -> None:
    """With `autolib = false`, a stray `src/lib.rs` is not a library."""
    library(tmp_path, package("one", keys="autolib = false"))

    assert messages(tmp_path) == []


@pytest.mark.parametrize("broken", ["a dangling library source", "a missing member"])
def test_what_cannot_be_inspected_is_not_passed_over(
    tmp_path: pathlib.Path, broken: str
) -> None:
    """Neither case is the same as having nothing to judge."""
    if broken == "a missing member":
        put(tmp_path, "Cargo.toml", '[workspace]\nmembers = ["gone"]\n')
    else:
        put(tmp_path, "Cargo.toml", package("one"))
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "lib.rs").symlink_to("absent.rs")

    envelope = build_consumer_envelope(tmp_path, today=dt.date(2026, 1, 1))

    assert len(envelope["unreadable"]) == 1, envelope["unreadable"]


def test_a_pruned_dependency_is_not_read_at_all(tmp_path: pathlib.Path) -> None:
    """A vendored manifest that links outside the checkout cannot stop the audit."""
    checkout = tmp_path / "checkout"
    dependency = '\n[dependencies]\nbad = { path = "vendor/bad" }\n[workspace]\n'
    library(checkout, package("one", keys="publish = false", rest=dependency))
    put(tmp_path, "outside.toml", package("bad"))
    (checkout / "vendor" / "bad").mkdir(parents=True)
    (checkout / "vendor" / "bad" / "Cargo.toml").symlink_to(tmp_path / "outside.toml")

    assert messages(checkout) == []


def test_a_recursive_member_glob_reads_nothing_pruned(tmp_path: pathlib.Path) -> None:
    """`**` lists a vendored link out of the checkout, and nothing follows it."""
    checkout = tmp_path / "checkout"
    put(checkout, "Cargo.toml", '[workspace]\nmembers = ["**"]\n')
    put(tmp_path, "outside/Cargo.toml", package("bad"))
    (checkout / "vendor").mkdir()
    (checkout / "vendor" / "bad").symlink_to(tmp_path / "outside")

    assert messages(checkout) == []


def test_a_member_path_that_climbs_out_of_vendor_is_still_judged(
    tmp_path: pathlib.Path,
) -> None:
    """`vendor/../crates/one` names a crate the repository owns."""
    put(tmp_path, "Cargo.toml", '[workspace]\nmembers = ["vendor/../crates/one"]\n')
    (tmp_path / "vendor").mkdir()
    library(tmp_path, package("one"), "crates/one/")

    assert any("leaves publish unset" in found for found in messages(tmp_path))


def test_a_member_excluded_by_a_glob_is_not_missing(tmp_path: pathlib.Path) -> None:
    """`exclude` takes globs, so a directory it matches needs no manifest."""
    workspace = '[workspace]\nmembers = ["crates/skip"]\nexclude = ["crates/*"]\n'
    put(tmp_path, "Cargo.toml", workspace)
    (tmp_path / "crates" / "skip").mkdir(parents=True)

    assert messages(tmp_path) == []


def test_a_listed_feature_covers_what_it_enables() -> None:
    """Building `full` builds `yaml` too."""
    manifest: dict[str, object] = {
        "features": {"full": ["yaml"], "yaml": ["dep:serde"]},
        "dependencies": {"serde": {"optional": True}},
    }
    consumer: dict[str, object] = {
        "feature-sets": [{"name": "all", "features": ["full"]}]
    }

    assert feature_facts(manifest, consumer)["uncovered"] == []
    assert closure(["full"], feature_graph(manifest), {"serde"}) == {"full", "yaml"}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ('internal-features = [{ name = "x", reason = "" }]', "without a reason"),
        ('internal-features = [{ name = "no", reason = "r" }]', "does not have"),
        (
            (
                'internal-features = [{ name = "x", reason = "r" }]\n'
                '[[package.metadata.df12.consumer.feature-sets]]\nname = "s"\n'
                'features = ["x"]'
            ),
            "both as internal and in a feature set",
        ),
        ("sibling = []", "unknown consumer table key"),
    ],
)
def test_a_table_that_would_narrow_the_check_is_reported(
    tmp_path: pathlib.Path, body: str, expected: str
) -> None:
    """Each way the table can be wrong is one advisory finding."""
    library(tmp_path, package("one", rest=f"{TABLE}{body}\n[features]\nx = []\n"))

    found = messages(tmp_path)

    assert len(found) == 1, found
    assert expected in found[0], found


@pytest.mark.parametrize("block", ["consumer: []", "consumer: {exceptions: {}}"])
def test_a_malformed_declaration_is_an_operational_error(
    tmp_path: pathlib.Path, block: str
) -> None:
    """A block of the wrong shape is refused, not read as no exception."""
    library(tmp_path, package("one", keys="publish = false"))
    put(tmp_path, ".concordat", f"language:\n  rust:\n    {block}\n")

    with pytest.raises(OperationalRuleError):
        build_consumer_envelope(tmp_path, today=TODAY)
