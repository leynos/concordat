"""Specify which languages the MT-001 envelope finds in a checkout."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules import packages

if typ.TYPE_CHECKING:
    import pathlib

RUST_TEST = "#[tokio::test]\nasync fn t() {}\n"
PYTHON_TEST = "def test_x():\n    pass\n"


@pytest.mark.parametrize(
    ("files", "rust", "python"),
    [
        pytest.param(
            {"rust/Cargo.toml": "", "rust/src/lib.rs": RUST_TEST},
            True,
            False,
            id="nested-manifest",
        ),
        pytest.param(
            {"Cargo.toml": "", "fixtures/demo/tests/t.rs": RUST_TEST},
            False,
            False,
            id="fixture-tests-are-not-the-suite",
        ),
        pytest.param(
            {
                "pyproject.toml": "[tool.ruff]\n",
                "scripts/tests/test_x.py": PYTHON_TEST,
            },
            False,
            False,
            id="tool-configuration-is-not-a-project",
        ),
        pytest.param(
            {
                "pyproject.toml": '[project]\nname = "x"\n',
                "tests/test_x.py": "class T:\n    def testAddition(self): ...\n",
            },
            False,
            True,
            id="unittest-method-prefix",
        ),
        pytest.param(
            {
                "py/pyproject.toml": '[project]\nname = "x"\n',
                "py/tests/test_x.py": PYTHON_TEST,
                "Cargo.toml": "",
                "tests/t.rs": RUST_TEST,
            },
            True,
            True,
            id="both-languages",
        ),
    ],
)
def test_envelope_reports_tested_languages(
    tmp_path: pathlib.Path,
    files: dict[str, str],
    *,
    rust: bool,
    python: bool,
) -> None:
    """Count a language only when a project of it has a test."""
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    envelope = typ.cast(
        "dict[str, typ.Any]",
        packages.default_envelope_builder("mutation-testing-baseline", tmp_path),
    )

    assert (envelope["rust"]["tests"], envelope["python"]["tests"]) == (rust, python), (
        envelope
    )
