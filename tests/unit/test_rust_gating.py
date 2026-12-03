"""A repository with no governed Cargo surface is not a Rust repository.

Python projects carry `.rs` fixtures and sample manifests. Only a root manifest,
a declared surface or a manifest that a Make or CI gate builds puts a repository
in scope of the Rust build rules; everything else reads as not applicable.
"""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules import packages
from concordat.rules.rust_gating import has_gated_cargo_manifest

if typ.TYPE_CHECKING:
    import pathlib

MANIFEST = '[package]\nname = "x"\nversion = "0.1.0"\n'
PYTHON_MAKEFILE = "test:\n\tpytest\n\nlint:\n\truff check .\n"


@pytest.fixture(name="rust_sources_are_assumed", autouse=True)
def fixture_rust_sources_are_assumed() -> None:
    """Use the real source check here, not the suite-wide assumption."""


def _write(root: pathlib.Path, relative: str, text: str = "") -> None:
    """Write *text* to *relative* below *root*, creating its directories."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _python_repo(root: pathlib.Path) -> None:
    """Lay out a Python project with a Makefile, a Rust fixture and a sample crate."""
    _write(root, "Makefile", PYTHON_MAKEFILE)
    _write(root, "tests/fixtures/crate/src/lib.rs")
    _write(root, "tests/fixtures/crate/Cargo.toml", MANIFEST)
    _write(root, "templates/demo/samples/Cargo.toml", MANIFEST)


def _is_applicable(root: pathlib.Path) -> tuple[bool, bool]:
    """Return the `rust_sources` flag read through each affected envelope."""
    defaults = packages._build_defaults_envelope(root)
    makefile = packages._makefile_envelope(root)
    return (
        defaults["applicability"].get("rust_sources", True),
        makefile["applicability"].get("rust_sources", True),
    )


def test_python_with_rust_fixtures_is_not_applicable(tmp_path: pathlib.Path) -> None:
    """Stray `.rs` files and sample manifests do not make a repository Rust."""
    _python_repo(tmp_path)

    assert not has_gated_cargo_manifest(tmp_path), "fixture manifests are not gated"
    assert _is_applicable(tmp_path) == (False, False), "AP-001 must not be raised"


def test_a_gated_rust_extension_stays_in_scope(tmp_path: pathlib.Path) -> None:
    """A `rust_extension/Cargo.toml` that the Makefile builds is a governed build."""
    _python_repo(tmp_path)
    _write(tmp_path, "rust_extension/Cargo.toml", MANIFEST)
    _write(tmp_path, "rust_extension/src/lib.rs")
    _write(
        tmp_path,
        "Makefile",
        PYTHON_MAKEFILE
        + "build:\n\tcargo build --manifest-path rust_extension/Cargo.toml\n",
    )

    assert has_gated_cargo_manifest(tmp_path), "the Makefile builds the extension"
    assert _is_applicable(tmp_path) == (True, True), "stays in scope"


def test_a_workflow_that_builds_a_directory_gates_it(tmp_path: pathlib.Path) -> None:
    """A CI step with `working-directory` and `cargo` gates the manifest there."""
    _python_repo(tmp_path)
    _write(tmp_path, "native/Cargo.toml", MANIFEST)
    _write(
        tmp_path,
        ".github/workflows/ci.yml",
        "jobs:\n  b:\n    steps:\n      - run: cargo test\n"
        "        working-directory: native\n",
    )

    assert has_gated_cargo_manifest(tmp_path), "the workflow builds native/"


def test_a_dot_relative_working_directory_gates_the_manifest(
    tmp_path: pathlib.Path,
) -> None:
    """`working-directory: ./native` names the same directory as `native`."""
    _python_repo(tmp_path)
    _write(tmp_path, "native/Cargo.toml", MANIFEST)
    _write(
        tmp_path,
        ".github/workflows/ci.yml",
        "jobs:\n  b:\n    steps:\n      - run: cargo test\n"
        "        working-directory: ./native\n",
    )

    assert has_gated_cargo_manifest(tmp_path), "./native is native"


def test_an_included_make_fragment_gates_the_manifest(tmp_path: pathlib.Path) -> None:
    """A `make/rust.mk` that `cd`s into the crate gates it, whatever the root says."""
    _python_repo(tmp_path)
    _write(tmp_path, "native/Cargo.toml", MANIFEST)
    _write(tmp_path, "Makefile", "include make/rust.mk\n" + PYTHON_MAKEFILE)
    _write(tmp_path, "make/rust.mk", "rust:\n\tcd native && cargo test\n")

    assert has_gated_cargo_manifest(tmp_path), "the fragment builds native/"


def test_an_ungated_manifest_below_the_root_is_not_governed(
    tmp_path: pathlib.Path,
) -> None:
    """A manifest nothing builds, or a path that merely shares a prefix, is ignored."""
    _python_repo(tmp_path)
    _write(tmp_path, "native/Cargo.toml", MANIFEST)
    _write(tmp_path, "native/src/lib.rs")
    _write(
        tmp_path,
        "Makefile",
        PYTHON_MAKEFILE
        + "build:\n\tcargo build --manifest-path native-other/Cargo.toml\n",
    )

    assert not has_gated_cargo_manifest(tmp_path), "native-other is another path"


def test_a_root_manifest_keeps_the_repository_in_scope(tmp_path: pathlib.Path) -> None:
    """A root `Cargo.toml` is always governed, gated or not."""
    _python_repo(tmp_path)
    _write(tmp_path, "Cargo.toml", MANIFEST)
    _write(tmp_path, "src/lib.rs")

    assert _is_applicable(tmp_path) == (True, True), "the root manifest governs"
