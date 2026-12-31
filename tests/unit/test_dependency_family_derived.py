"""Specify the consumer-declared bounds and derived-input facts.

These are the facts a repository declares in `.concordat`: a compatibility
bound that must not be relaxed, and a canonical value that copied occurrences
must still match. Every selector is resolved here, outside policy evaluation,
and anything that cannot be resolved stays a fact with its reason.
"""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.dependency_family_derived import (
    AMBIGUOUS,
    RESOLVED,
    derived_inputs,
    protected_bounds,
)
from concordat.rules.dependency_family_versions import (
    HELD,
    OPEN,
    RELAXED,
    UNKNOWN,
)

if typ.TYPE_CHECKING:
    import pathlib

    from concordat.rules.dependency_family_facts import Declaration

_RELATIONSHIPS = {"pyo3-build-config-family": {"pyo3", "pyo3-build-config"}}


def _declaration(
    package: str,
    requirement: str,
    *,
    manifest: str = "Cargo.toml",
    ecosystem: str = "cargo",
) -> Declaration:
    """Return the declaration fields the bound comparison reads."""
    return typ.cast(
        "Declaration",
        {
            "manifest": manifest,
            "package": package,
            "requirement": requirement,
            "ecosystem": ecosystem,
        },
    )


def _bound(
    bound: str,
    *,
    package: str = "pyo3",
    relationship: str = "pyo3-build-config-family",
) -> dict[str, object]:
    """Return one complete protected-bound declaration."""
    return {
        "relationship": relationship,
        "package": package,
        "bound": bound,
        "rationale": "the extension relies on the 0.28 build interface",
        "review_trigger": "review when the extension migrates to 0.30",
    }


def test_a_bound_fact_names_its_package_without_a_rego_keyword() -> None:
    """The fact spells out the package name so the policy can dot-reference it.

    `package` is a reserved Rego keyword: the policy engine CI pins rejects
    `bound.package` while parsing the module, so the fact must not use it.
    """
    found = protected_bounds(
        {"protected_bounds": [_bound("<0.29")]},
        [_declaration("pyo3", ">=0.28,<0.29")],
        _RELATIONSHIPS,
        [],
    )

    assert found[0]["package_name"] == "pyo3"
    assert "package" not in found[0]


@pytest.mark.parametrize(
    ("bound", "requirement", "status"),
    [
        ("<0.29", ">=0.28,<0.29", HELD),
        ("<0.29", "0.29.1", RELAXED),
        ("<0.29", ">=0.28", OPEN),
        ("latest", "0.28.3", UNKNOWN),
    ],
)
def test_the_bound_is_compared_with_the_declaration(
    bound: str, requirement: str, status: str
) -> None:
    """A bound is judged by the declaration's requirement, never assumed held."""
    problems: list[str] = []

    found = protected_bounds(
        {"protected_bounds": [_bound(bound)]},
        [_declaration("pyo3", requirement)],
        _RELATIONSHIPS,
        problems,
    )

    assert problems == []
    assert found[0]["status"] == status
    assert found[0]["current"] == requirement


def test_a_bound_on_a_non_member_is_a_problem_and_no_fact() -> None:
    """A declaration outside the relationship cannot be read as protection."""
    problems: list[str] = []
    found = protected_bounds(
        {"protected_bounds": [_bound("<0.29", package="serde-pyobject")]},
        [_declaration("serde-pyobject", "0.8.0")],
        _RELATIONSHIPS,
        problems,
    )

    assert found == []
    assert problems == [
        (
            "a dependencies.protected_bounds entry names serde-pyobject, which is "
            "not a member of pyo3-build-config-family"
        )
    ]


def _makefile_input(
    tmp_path: pathlib.Path,
    *,
    pyo3: str,
    requirement: str,
    identifier: str = "pyo3-version",
) -> dict[str, object]:
    """Write a Makefile carrying *pyo3* and return a derived-input section."""
    (tmp_path / "Cargo.toml").write_text("", encoding="utf-8")
    (tmp_path / "Makefile").write_text(
        f"PYO3_VERSION := {pyo3}\n\ncheck:\n\t@echo $(PYO3_VERSION)\n",
        encoding="utf-8",
    )
    return {
        "derived_inputs": [
            {
                "id": identifier,
                "comparator": "satisfies",
                "canonical": {"manifest": "Cargo.toml", "package": "pyo3"},
                "selectors": [
                    {
                        "kind": "makefile-variable",
                        "path": "Makefile",
                        "variable": "PYO3_VERSION",
                    }
                ],
                "rationale": "one PyO3 line across the build",
                "review_trigger": "review when PyO3 0.29 is adopted",
            }
        ]
    }


def test_a_copied_makefile_variable_that_has_drifted_does_not_match(
    tmp_path: pathlib.Path,
) -> None:
    """The canonical requirement is read from the manifest, the copy from the file."""
    found = derived_inputs(
        tmp_path,
        _makefile_input(tmp_path, pyo3="0.29.0", requirement="0.28.3"),
        [_declaration("pyo3", "0.28.3")],
        [],
    )

    selector = found[0]["selectors"][0]
    assert found[0]["canonical"]["status"] == RESOLVED
    assert selector["status"] == RESOLVED
    assert selector["value"] == "0.29.0"
    assert selector["matches"] is False


def test_a_workflow_expression_is_unresolved_not_matched(
    tmp_path: pathlib.Path,
) -> None:
    """A value the audit does not evaluate is indeterminate, never equal."""
    workflow = tmp_path / ".github" / "workflows" / "ci.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(
        "jobs:\n  build:\n    steps:\n"
        "      - run: make check\n"
        "        env:\n"
        '          PYO3_VERSION: "${{ matrix.pyo3 }}"\n',
        encoding="utf-8",
    )

    found = derived_inputs(
        tmp_path,
        {
            "derived_inputs": [
                {
                    "id": "pyo3-version",
                    "comparator": "satisfies",
                    "canonical": {"manifest": "Cargo.toml", "package": "pyo3"},
                    "selectors": [
                        {
                            "kind": "workflow-env",
                            "path": ".github/workflows/ci.yml",
                            "variable": "PYO3_VERSION",
                            "tool": "make",
                        }
                    ],
                    "rationale": "one PyO3 line across the build",
                    "review_trigger": "review when PyO3 0.29 is adopted",
                }
            ]
        },
        [_declaration("pyo3", "0.28.3")],
        [],
    )

    selector = found[0]["selectors"][0]
    assert selector["status"] == "unresolved"
    assert selector["matches"] is None


def test_two_disagreeing_occurrences_are_ambiguous(
    tmp_path: pathlib.Path,
) -> None:
    """A selector with more than one distinct value has no single answer."""
    (tmp_path / "Makefile").write_text(
        "a:\n\tpython -m pip install pyo3==0.28.3\n\n"
        "b:\n\tpython -m pip install pyo3==0.29.0\n",
        encoding="utf-8",
    )
    (tmp_path / "Cargo.toml").write_text("", encoding="utf-8")

    found = derived_inputs(
        tmp_path,
        {
            "derived_inputs": [
                {
                    "id": "pyo3-copy",
                    "comparator": "equal",
                    "canonical": {"manifest": "Cargo.toml", "package": "pyo3"},
                    "selectors": [
                        {
                            "kind": "makefile-recipe",
                            "path": "Makefile",
                            "tool": "pyo3",
                        }
                    ],
                    "rationale": "one PyO3 line across the build",
                    "review_trigger": "review when PyO3 0.29 is adopted",
                }
            ]
        },
        [_declaration("pyo3", "==0.28.3")],
        [],
    )

    assert found[0]["selectors"][0]["status"] == AMBIGUOUS


def test_a_mapping_protected_bounds_section_is_a_problem() -> None:
    """A mapping cannot read as an empty list, or its bounds vanish silently."""
    problems: list[str] = []

    found = protected_bounds(
        {"protected_bounds": {"bound": "<0.29"}},
        [_declaration("pyo3", ">=0.28")],
        _RELATIONSHIPS,
        problems,
    )

    assert found == []
    assert problems == ["dependencies.protected_bounds in .concordat is not a list"]


def test_a_mapping_derived_inputs_section_is_a_problem(
    tmp_path: pathlib.Path,
) -> None:
    """The same shape check applies to the derived-input list."""
    problems: list[str] = []

    found = derived_inputs(
        tmp_path,
        {"derived_inputs": {"id": "pyo3-version"}},
        [_declaration("pyo3", "0.28.3")],
        problems,
    )

    assert found == []
    assert problems == ["dependencies.derived_inputs in .concordat is not a list"]


def test_an_unknown_comparison_is_unresolved(tmp_path: pathlib.Path) -> None:
    """A `satisfies` clause the audit cannot evaluate is DF-006, not a match."""
    found = derived_inputs(
        tmp_path,
        _makefile_input(tmp_path, pyo3="0.28.3", requirement="!=1.2.*"),
        [_declaration("pyo3", "!=1.2.*")],
        [],
    )

    selector = found[0]["selectors"][0]
    assert selector["status"] == "unresolved"
    assert selector["matches"] is None
    assert "comparison" in (selector["reason"] or "")


def test_a_declared_sibling_is_checked_too(tmp_path: pathlib.Path) -> None:
    """A sibling pin is part of the check set, so drift is not missed."""
    (tmp_path / "Cargo.toml").write_text("", encoding="utf-8")
    (tmp_path / "a.mk").write_text("VERSION := 1.2.3\n", encoding="utf-8")
    (tmp_path / "b.mk").write_text("VERSION := 9.9.9\n", encoding="utf-8")

    found = derived_inputs(
        tmp_path,
        {
            "derived_inputs": [
                {
                    "id": "copy",
                    "comparator": "equal",
                    "canonical": {"manifest": "Cargo.toml", "package": "maturin"},
                    "selectors": [
                        {
                            "kind": "makefile-variable",
                            "path": "a.mk",
                            "variable": "VERSION",
                        }
                    ],
                    "siblings": [
                        {
                            "kind": "makefile-variable",
                            "path": "b.mk",
                            "variable": "VERSION",
                        }
                    ],
                    "rationale": "one release across both templates",
                    "review_trigger": "review when the release changes",
                }
            ]
        },
        [_declaration("maturin", "==1.2.3", ecosystem="uv")],
        [],
    )

    kinds = [(s["path"], s["matches"]) for s in found[0]["selectors"]]
    assert kinds == [("a.mk", True), ("b.mk", False)]


def test_a_bound_with_an_unusable_manifest_is_dropped() -> None:
    """A non-text manifest must not widen a bound to every manifest."""
    problems: list[str] = []
    entry = _bound("<0.29") | {"manifest": 42}

    found = protected_bounds(
        {"protected_bounds": [entry]},
        [_declaration("pyo3", ">=0.28,<0.29")],
        _RELATIONSHIPS,
        problems,
    )

    assert found == []
    assert any("manifest that is not text" in p for p in problems), problems


@pytest.mark.parametrize("key", ["selectors", "siblings"])
@pytest.mark.parametrize(
    "value", [{"kind": "makefile-variable"}, None], ids=["table", "null"]
)
def test_a_container_that_is_not_a_list_is_a_problem(
    tmp_path: pathlib.Path, key: str, value: object
) -> None:
    """A table or a `null` where a list belongs must not read as an absent check."""
    problems: list[str] = []
    entry = {
        "id": "copy",
        "comparator": "equal",
        "canonical": {"manifest": "Cargo.toml", "package": "maturin"},
        "rationale": "one release across both templates",
        "review_trigger": "review when the release changes",
        key: value,
    }

    found = derived_inputs(
        tmp_path,
        {"derived_inputs": [entry]},
        [_declaration("maturin", "==1.2.3", ecosystem="uv")],
        problems,
    )

    assert found[0]["selectors"] == []
    assert any(key in problem for problem in problems), problems


def test_an_omitted_container_is_not_a_problem(tmp_path: pathlib.Path) -> None:
    """Omitting `siblings` declares no sibling check, which is valid."""
    problems: list[str] = []
    (tmp_path / "Cargo.toml").write_text("", encoding="utf-8")

    found = derived_inputs(
        tmp_path,
        {
            "derived_inputs": [
                {
                    "id": "copy",
                    "comparator": "equal",
                    "canonical": {"manifest": "Cargo.toml", "package": "maturin"},
                    "selectors": [],
                    "rationale": "one release across both templates",
                    "review_trigger": "review when the release changes",
                }
            ]
        },
        [_declaration("maturin", "==1.2.3", ecosystem="uv")],
        problems,
    )

    assert found[0]["selectors"] == []
    assert problems == []


def test_a_diagnostic_echo_does_not_pin_the_tool(tmp_path: pathlib.Path) -> None:
    """A recipe that only prints a version names no installed version."""
    (tmp_path / "Makefile").write_text("show:\n\techo pyo3==0.28.3\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text("", encoding="utf-8")

    found = derived_inputs(
        tmp_path,
        {
            "derived_inputs": [
                {
                    "id": "pyo3-copy",
                    "comparator": "equal",
                    "canonical": {"manifest": "Cargo.toml", "package": "pyo3"},
                    "selectors": [
                        {"kind": "makefile-recipe", "path": "Makefile", "tool": "pyo3"}
                    ],
                    "rationale": "one PyO3 line across the build",
                    "review_trigger": "review when PyO3 0.29 is adopted",
                }
            ]
        },
        [_declaration("pyo3", "==0.28.3")],
        [],
    )

    selector = found[0]["selectors"][0]
    assert selector["status"] == "missing"
    assert selector["matches"] is None
