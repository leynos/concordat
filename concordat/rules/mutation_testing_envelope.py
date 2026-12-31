"""Build the `policy-input/mutation-testing-baseline` envelope.

MT-001 asks two questions of a checkout: which of Rust and Python it holds
with tests, and what its workflows call. The languages are read from every
manifest in the tree, not only one at the root, so that a workspace in a
subdirectory is still counted and its absence of mutation testing is either
reported or recorded as an exemption.
"""

from __future__ import annotations

import re
import tomllib
import typing as typ

from .dependency_family_discovery import walk_files
from .nested_cargo import origin_slug
from .workflow_evidence import WorkflowFile, load_workflows

if typ.TYPE_CHECKING:
    import pathlib

ENVELOPE_SCHEMA_VERSION: typ.Final = 1
ENVELOPE_KIND: typ.Final = "policy-input/mutation-testing-baseline"

# Trees that hold inputs to tests or other people's code. `walk_files` already
# leaves out hidden, vendored and build directories.
_UNOWNED_DIRECTORIES: typ.Final = frozenset({
    "examples",
    "fixtures",
    "templates",
    "testdata",
    "third_party",
})
_RUST_TEST: typ.Final = re.compile(
    r"^\s*#\[\s*(?:(?:\w+::)*(?:test|rstest|test_case|scenario|gtest))\b",
    re.MULTILINE,
)
# pytest collects `test_`; unittest's prefix is `test`, as in `testAddition`.
_PYTHON_TEST: typ.Final = re.compile(r"^\s*(?:async\s+)?def\s+test", re.MULTILINE)


class Repository(typ.TypedDict):
    """The checkout identity an exemption is written against."""

    name: str | None


class Language(typ.TypedDict):
    """One language's projects, and whether any of them has a test."""

    manifests: list[str]
    tests: bool


class MutationTestingEnvelope(typ.TypedDict):
    """The `policy-input/mutation-testing-baseline` document."""

    schema_version: int
    kind: str
    repository: Repository
    rust: Language
    python: Language
    problems: list[str]
    workflows: list[WorkflowFile]


def _read(path: pathlib.Path, problems: list[str]) -> str:
    """Return a file's text, recording why it could not be read.

    Returns
    -------
    str
        The text, with undecodable bytes replaced, or the empty string.
    """
    if path.is_symlink():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        problems.append(f"cannot read {path.name}: {error.strerror}")
        return ""


def _is_python_project(manifest: pathlib.Path, problems: list[str]) -> bool:
    """Return whether *manifest* declares a Python project.

    A `pyproject.toml` that only configures tools, as a Rust repository's often
    does, declares none. One that cannot be parsed counts as a project.

    Returns
    -------
    bool
        True for `setup.py` or a `pyproject.toml` with project metadata.
    """
    if manifest.name == "setup.py":
        return True
    try:
        document = tomllib.loads(_read(manifest, problems))
    except tomllib.TOMLDecodeError:
        return True
    tool = document.get("tool")
    return "project" in document or (isinstance(tool, dict) and "poetry" in tool)


def _is_python_test(path: pathlib.Path) -> bool:
    """Return whether pytest would collect *path* by its default names.

    Returns
    -------
    bool
        True for `test_*.py` and `*_test.py`.
    """
    return path.suffix == ".py" and (
        path.name.startswith("test_") or path.stem.endswith("_test")
    )


def _language(
    roots: list[pathlib.Path],
    candidates: list[pathlib.Path],
    pattern: re.Pattern[str],
    problems: list[str],
) -> bool:
    """Return whether any candidate below a project root declares a test.

    Returns
    -------
    bool
        True as soon as one test is found.
    """
    return any(
        pattern.search(_read(path, problems))
        for path in candidates
        if any(path.is_relative_to(root) for root in roots)
    )


def _owned_files(checkout: pathlib.Path, problems: list[str]) -> list[pathlib.Path]:
    """Return the files of the repository's own projects.

    Returns
    -------
    list[pathlib.Path]
        Every file the walk enters, less fixtures, examples and templates.
    """
    return [
        path
        for path in walk_files(checkout, problems)
        if _UNOWNED_DIRECTORIES.isdisjoint(path.relative_to(checkout).parts[:-1])
    ]


def _named(checkout: pathlib.Path, manifests: list[pathlib.Path]) -> list[str]:
    """Return the manifests as repository-relative POSIX paths.

    Returns
    -------
    list[str]
        The paths, in walk order.
    """
    return [path.relative_to(checkout).as_posix() for path in manifests]


def build_mutation_testing_envelope(
    checkout: pathlib.Path,
    _parameters: object = None,
) -> MutationTestingEnvelope:
    """Assemble the MT-001 policy input for one local checkout.

    Parameters
    ----------
    checkout:
        Path to the checkout under audit.

    Returns
    -------
    MutationTestingEnvelope
        The languages the checkout holds with tests, and its root workflows.
    """
    problems: list[str] = []
    files = _owned_files(checkout, problems)
    cargo = [path for path in files if path.name == "Cargo.toml"]
    python = [
        path
        for path in files
        if path.name in {"pyproject.toml", "setup.py"}
        and _is_python_project(path, problems)
    ]
    rust_tests = _language(
        [path.parent for path in cargo],
        [path for path in files if path.suffix == ".rs"],
        _RUST_TEST,
        problems,
    )
    python_tests = _language(
        [path.parent for path in python],
        [path for path in files if _is_python_test(path)],
        _PYTHON_TEST,
        problems,
    )

    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "kind": ENVELOPE_KIND,
        "repository": {"name": origin_slug(checkout)},
        "rust": {"manifests": _named(checkout, cargo), "tests": rust_tests},
        "python": {"manifests": _named(checkout, python), "tests": python_tests},
        "problems": problems,
        "workflows": load_workflows(checkout),
    }
