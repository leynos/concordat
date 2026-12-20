"""Regenerate the policy-input fixture envelopes for dependency-family-contracts.

Each scenario lays out a synthetic checkout from the file contents written
below, then hands it to the production ``build_dependency_family_envelope`` so
the recorded envelopes are exactly what ``concordat artefact rule run`` would
send to Conftest. ``data.json`` bundles every envelope under a ``fixtures`` key
for ``conftest verify``.

Run from the repository root::

    uv run python \
        platform-standards/canon/lint-rules/dependency-family-contracts/fixtures/generate.py
"""

from __future__ import annotations

import json
import re
import tempfile
import typing as typ
from pathlib import Path

from concordat.rules.dependency_family_envelope import (
    DependencyFamilyEnvelope,
    build_dependency_family_envelope,
)

FIXTURES_DIR = Path(__file__).resolve().parent
DATA_PATH = FIXTURES_DIR / "data.json"

# The recorded repository path must not leak the temporary directory the
# scenario was laid out in; every envelope names the checkout as `.`.
RECORDED_REPOSITORY_PATH: typ.Final = "."

CARGO = """\
[package]
name = "demo"
version = "0.1.0"
edition = "2024"

[dependencies]
pyo3 = "0.28.3"
pyo3-build-config = "0.28.3"
"""
LOCK = """\
version = 4

[[package]]
name = "demo"
version = "0.1.0"
dependencies = ["pyo3", "pyo3-build-config", "serde-pyobject"]

[[package]]
name = "native"
version = "0.1.0"
dependencies = ["pyo3", "pyo3-build-config"]

[[package]]
name = "pyo3"
version = "0.28.3"

[[package]]
name = "pyo3-build-config"
version = "0.28.3"
"""
NARROW_FAMILY = """\
      pyo3:
        patterns: ['pyo3', 'pyo3-build-config']
"""
BRIDGE_PUBLISHED = """\
      pyo3:
        patterns: ['pyo3', 'pyo3-build-config', 'serde-pyobject']
"""
BRIDGE_ALIAS = """\
      pyo3:
        patterns: ['pyo3', 'pyo3-build-config', 'pyo3-serde']
"""
CATCH_ALL = """\
      minor-and-patch:
        patterns: ['*']
        update-types: [minor, patch]
"""


class Location(typ.NamedTuple):
    """The ecosystem and directory scope one Dependabot entry declares."""

    ecosystem: str = "cargo"
    directory: str = "/"
    directories: str | None = None


_DEFAULT_LOCATION: typ.Final = Location()


def on_branch(entries: str, branch: str) -> str:
    """Return *entries* (the `updates` items only) retargeted at *branch*."""
    return re.sub(
        r"^(  - package-ecosystem: .*)$",
        rf"\1\n    target-branch: {branch}",
        entries,
        flags=re.MULTILINE,
    )


_MAIN_SHA: typ.Final = "0" * 40


def checkout_on_branch(branch: str = "main") -> dict[str, str]:
    """Return Git metadata naming *branch* as the audited checkout's HEAD."""
    return {
        ".git/HEAD": f"ref: refs/heads/{branch}\n",
        f".git/refs/heads/{branch}": _MAIN_SHA + "\n",
    }


def dependabot(
    groups: str, location: Location = _DEFAULT_LOCATION, *, extra: str = ""
) -> str:
    """Return a Dependabot configuration with one entry and the given groups."""
    scope = (
        f"    directories: {location.directories}\n"
        if location.directories is not None
        else f"    directory: {location.directory}\n"
    )
    return (
        "version: 2\nupdates:\n"
        f"  - package-ecosystem: {location.ecosystem}\n{scope}"
        f"    schedule:\n      interval: daily\n    groups:\n{groups}{extra}"
    )


def define_multi(config: str, definition: str) -> str:
    """Return *config* with the top-level multi-ecosystem groups *definition*."""
    return config.replace("version: 2\n", "version: 2\n" + definition, 1)


def entries_of(config: str) -> str:
    """Return the `updates` entries of *config*, without its header."""
    return config.split("updates:\n", 1)[1]


def two_entry_config(group_entries: str, plain_entries: str) -> str:
    """Return a config listing the group entries before the plain ones."""
    return define_multi(
        "version: 2\nupdates:\n" + group_entries + entries_of(plain_entries),
        MULTI_DEFINITION,
    )


def maturin_with_multi(
    definition: str, cargo_join: str, maturin_join: str
) -> dict[str, str]:
    """Return a maturin and PyO3 checkout whose entries join the given groups."""
    config = (
        dependabot(NARROW_FAMILY + CATCH_ALL, extra=cargo_join)
        + PIP_ENTRY
        + CATCH_ALL
        + maturin_join
    )
    return {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        ".github/dependabot.yml": define_multi(config, definition)
        if definition
        else config,
    }


def base(
    groups: str = NARROW_FAMILY + CATCH_ALL, *, cargo: str = CARGO, lock: str = LOCK
) -> dict[str, str]:
    """Return a Rust checkout whose PyO3 family is covered by *groups*."""
    return {
        "Cargo.toml": cargo,
        "Cargo.lock": lock,
        ".github/dependabot.yml": dependabot(groups),
    }


def with_files(files: dict[str, str], **overrides: str | None) -> dict[str, str]:
    """Return *files* with the named paths replaced, or removed when None."""
    merged = {**files}
    for path, text in overrides.items():
        key = path.replace("__", "/").replace("_dot_", ".")
        if text is None:
            merged.pop(key, None)
        else:
            merged[key] = text
    return merged


# serde-pyobject converts PyO3 types, so the lock records the provider-origin
# edge that evidences the type boundary; the demo project's edges alone would
# only show coexistence.
SERDE_LOCK = (
    LOCK
    + '\n[[package]]\nname = "serde-pyobject"\nversion = "0.8.0"\n'
    + 'dependencies = ["pyo3 0.28.3"]\n'
)
UV_LOCK = """\
version = 1
revision = 1
requires-python = ">=3.13"

[[package]]
name = "demo"
version = "0.1.0"
source = { virtual = "." }
dependencies = [
    { name = "maturin" },
]

[[package]]
name = "maturin"
version = "1.13.3"
source = { registry = "https://pypi.org/simple" }
"""
SERDE_CARGO = CARGO + 'pyo3-serde = { package = "serde-pyobject", version = "0.8.0" }\n'
MATURIN_PYPROJECT = """\
[project]
name = "demo"
version = "0.1.0"
dependencies = ["maturin{spec}"]
"""
PYTEST_BDD_PYPROJECT = """\
[project]
name = "demo"
version = "0.1.0"
dependencies = ["pytest>=9.0", "pytest-bdd{spec}"]
"""
PYTEST_BDD_LOCK = """\
version = 1

[[package]]
name = "pytest"
version = "9.2.0"

[[package]]
name = "pytest-bdd"
version = "{version}"
"""


def pytest_bdd_checkout(spec: str, *, lock: str | None = None) -> dict[str, str]:
    """Return a pytest and pytest-bdd checkout, locked at *lock* when given."""
    files = {
        "pyproject.toml": PYTEST_BDD_PYPROJECT.format(spec=spec),
        ".github/dependabot.yml": dependabot(
            CATCH_ALL, Location(ecosystem="pip" if lock is None else "uv")
        ),
    }
    if lock is not None:
        files["uv.lock"] = PYTEST_BDD_LOCK.format(version=lock)
    return files


PYLINT_PYPROJECT = """\
[project]
name = "demo"
version = "0.1.0"

[dependency-groups]
dev = ["pylint==4.0.9", "astroid==4.0.4"]
"""
PYLINT_LOCK = """\
version = 1

[[package]]
name = "pylint"
version = "4.0.9"

[[package]]
name = "astroid"
version = "4.0.4"
"""
NESTED_WORKSPACE = """\
[workspace]
members = ["native"]

[workspace.dependencies]
pyo3 = "0.28.3"
pyo3-build-config = "0.28.3"
"""
NESTED_MEMBER = """\
[package]
name = "native"
version = "0.1.0"
edition = "2024"

[dependencies]
pyo3 = { workspace = true }

[build-dependencies]
pyo3-build-config = { workspace = true }
"""
NETSUKE_CARGO = """\
[package]
name = "demo"
version = "0.1.0"
edition = "2024"

[dependencies]
ortho_config = "0.9.0"

[dev-dependencies]
fluent-bundle = "0.16.0"
"""
NETSUKE_LOCK = """\
version = 4

[[package]]
name = "demo"
version = "0.1.0"
dependencies = ["ortho_config", "fluent-bundle"]

[[package]]
name = "ortho_config"
version = "0.9.0"
dependencies = ["fluent-bundle 0.16.0"]

[[package]]
name = "fluent-bundle"
version = "0.16.0"
"""

# The same packages recorded only as siblings of the demo project: no member
# records an edge to the other, so the lock shows coexistence, not a boundary.
NETSUKE_COEXIST_LOCK = NETSUKE_LOCK.replace(
    'dependencies = ["fluent-bundle 0.16.0"]\n\n', "", 1
)
FLUENT_GROUP = """\
      fluent:
        patterns: ['ortho_config', 'fluent-bundle']
"""
SHADOWING = """\
      pyo3-only:
        patterns: ['pyo3']
      family:
        patterns: ['pyo3', 'pyo3-build-config']
"""
SURFACES = (
    "language:\n  rust:\n    surfaces:\n"
    "      - path: rust/Cargo.toml\n      - path: rust/native/Cargo.toml\n"
)
PIP_ENTRY = (
    "  - package-ecosystem: pip\n    directory: /\n"
    "    schedule:\n      interval: daily\n    groups:\n"
)
UV_ENTRY = PIP_ENTRY.replace("package-ecosystem: pip", "package-ecosystem: uv")
SERDE_IGNORE = (
    "    ignore:\n      - dependency-name: {name}\n"
    "        update-types: ['version-update:semver-major']\n"
)
SERDE_A = (
    '[package]\nname = "a"\nversion = "0.1.0"\n[dependencies]\nserde = "1.0.100"\n'
)
SERDE_B = (
    '[package]\nname = "b"\nversion = "0.1.0"\n[dependencies]\nserde = "1.0.200"\n'
)
EXCEPTION = (
    "dependencies:\n  family_exceptions:\n"
    "    - relationship: pyo3-build-config-family\n"
    "      rationale: the extension stays on the 0.28 generation\n"
    "      review_trigger: review when PyO3 0.30 ships\n"
)
# One manifest's declaration is reviewed out of the relationship. The other
# member still has no bound, so the tuple is unprotected: the exemption is
# evidence about that declaration only, not a protection for the family.
MANIFEST_EXCEPTION = (
    "language:\n  rust:\n    surfaces:\n"
    "      - path: Cargo.toml\n      - path: native/Cargo.toml\n"
    "dependencies:\n  family_exceptions:\n"
    "    - relationship: pyo3-build-config-family\n"
    "      manifest: native/Cargo.toml\n"
    "      rationale: the native crate stays on the 0.28 generation\n"
    "      review_trigger: review when PyO3 0.30 ships\n"
)
INCOMPLETE_EXCEPTION = (
    "dependencies:\n  family_exceptions:\n"
    "    - relationship: pyo3-build-config-family\n"
    "      rationale: the extension stays on the 0.28 generation\n"
)
BOUNDED_CARGO = CARGO.replace('"0.28.3"', '">=0.28.3,<0.29"')
NATIVE_UNBOUNDED_CARGO = (
    '[package]\nname = "native"\nversion = "0.1.0"\n\n'
    '[dependencies]\npyo3 = "0.28.3"\npyo3-build-config = "0.28.3"\n'
)
PYO3_029_CARGO = CARGO.replace("0.28.3", "0.29.1")
PYO3_029_LOCK = LOCK.replace("0.28.3", "0.29.1")
PROTECTED_BOUND = """\
dependencies:
  protected_bounds:
    - relationship: pyo3-build-config-family
      package: pyo3
      bound: "{bound}"
      rationale: PyO3 0.29 changed the build-config interface
      review_trigger: review when the extension migrates to 0.30
"""
DERIVED_SATISFIES = """\
dependencies:
  derived_inputs:
    - id: pyo3-version
      comparator: satisfies
      canonical:
        manifest: Cargo.toml
        package: pyo3
      selectors:
        - kind: makefile-variable
          path: Makefile
          variable: PYO3_VERSION
      rationale: every tool that compiles the extension uses one PyO3 line
      review_trigger: review when PyO3 0.29 is adopted
"""
DERIVED_EQUAL = """\
dependencies:
  derived_inputs:
    - id: maturin-version
      comparator: equal
      canonical:
        manifest: pyproject.toml
        package: maturin
      selectors:
        - kind: makefile-variable
          path: Makefile
          variable: MATURIN_VERSION
      rationale: the wheel template and the build use one maturin release
      review_trigger: review when maturin 1.14 is adopted
"""
DERIVED_SIBLING_MISSING = """\
dependencies:
  derived_inputs:
    - id: maturin-version
      comparator: equal
      canonical:
        manifest: pyproject.toml
        package: maturin
      selectors:
        - kind: makefile-variable
          path: Makefile
          variable: MATURIN_VERSION
      siblings:
        - kind: makefile-variable
          path: absent.mk
          variable: MATURIN_VERSION
      rationale: the wheel template and the build use one maturin release
      review_trigger: review when maturin 1.14 is adopted
"""
DERIVED_SIBLING_DRIFTED = """\
dependencies:
  derived_inputs:
    - id: maturin-version
      comparator: equal
      canonical:
        manifest: pyproject.toml
        package: maturin
      selectors:
        - kind: makefile-variable
          path: Makefile
          variable: MATURIN_VERSION
      siblings:
        - kind: makefile-variable
          path: other.mk
          variable: MATURIN_VERSION
      rationale: the wheel template and the build use one maturin release
      review_trigger: review when maturin 1.14 is adopted
"""
ACTION_SHA = "a" * 40
REVIEWED_SHA = "b" * 40
ACTION_PIN = f"""\
dependencies:
  derived_inputs:
    - id: checkout-pin
      comparator: equal
      canonical:
        action:
          uses: actions/checkout
          path: .github/workflows/ci.yml
      reviewed:
        - sha: {REVIEWED_SHA}
          provenance: reviewed in the pinning change
      rationale: the checkout action is pinned to one reviewed commit
      review_trigger: review when the action is upgraded
"""
WORKFLOW = f"""\
name: ci
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{ACTION_SHA}
"""
MAKEFILE = """\
PYO3_VERSION := {pyo3}
MATURIN_VERSION := {maturin}

.PHONY: check
check:
\t@echo compiling pyo3 $(PYO3_VERSION) with maturin $(MATURIN_VERSION)
"""
MULTI_ECOSYSTEM = """\
version: 2
multi-ecosystem-groups:
  all:
    schedule:
      interval: daily
    patterns: ['*']
updates:
  - package-ecosystem: cargo
    directory: /
    multi-ecosystem-group: all
    schedule:
      interval: daily
"""
CONTRACT_UNKNOWN = "dependencies:\n  family_contracts:\n    - does-not-exist\n"
# The only declaration the contract sees is exempted, but its other member was
# never declared: the missing evidence must still be reported.
CONTRACT_EXEMPT_MEMBER_MISSING = """\
dependencies:
  family_contracts:
    - pyo3-build-config-family
  family_exceptions:
    - relationship: pyo3-build-config-family
      manifest: Cargo.toml
      rationale: the extension keeps the 0.28 generation
      review_trigger: review when PyO3 0.30 ships
"""
PYO3_ONLY_CARGO = """\
[package]
name = "demo"
version = "0.1.0"
edition = "2024"

[dependencies]
pyo3 = "0.28.3"
"""
PYO3_ONLY_LOCK = """\
version = 4

[[package]]
name = "demo"
version = "0.1.0"
dependencies = ["pyo3"]

[[package]]
name = "pyo3"
version = "0.28.3"
"""
FLUENT_NESTED_CARGO = """\
[package]
name = "native"
version = "0.1.0"
edition = "2024"

[dependencies]
fluent-bundle = "0.17.0"
"""
FLUENT_TWO_MANIFEST_SURFACES = """\
language:
  rust:
    surfaces:
      - path: Cargo.toml
      - path: native/Cargo.toml
"""
FLUENT_EXEMPT_NESTED = (
    FLUENT_TWO_MANIFEST_SURFACES
    + """\
dependencies:
  family_exceptions:
    - relationship: ortho-config-fluent-bundle
      manifest: native/Cargo.toml
      rationale: the nested crate stays on the previous Fluent line
      review_trigger: review when netsuke#477 lands
"""
)
BOUNDED_NESTED_MATURIN = """\
[project]
name = "nested"
version = "0.1.0"
dependencies = ["maturin>=1.13.3,<2"]
"""
BOUNDED_MATURIN_PYPROJECT = """\
[project]
name = "first"
version = "0.1.0"
dependencies = ["maturin>=1.13.3,<2"]
"""
OTHER_MATURIN_PYPROJECT = """\
[project]
name = "other"
version = "0.1.0"
dependencies = ["maturin==1.13.3"]
"""
OTHER_PIP_ENTRY = (
    "  - package-ecosystem: pip\n    directory: /packages/other\n"
    "    schedule:\n      interval: daily\n    groups:\n"
)
FLUENT_SKEW_CARGO = NETSUKE_CARGO.replace(
    'fluent-bundle = "0.16.0"', 'fluent-bundle = "0.17.0"'
)
FLUENT_SKEW_LOCK = (
    NETSUKE_LOCK + '\n[[package]]\nname = "fluent-bundle"\nversion = "0.17.0"\n'
)
# The declaration resolves 0.8.0 while the owner's edge names the 0.9.0 entry.
BRIDGE_SKEW_LOCK = """\
version = 4

[[package]]
name = "demo"
version = "0.1.0"
dependencies = ["pyo3", "pyo3-build-config", "serde-pyobject 0.9.0"]

[[package]]
name = "pyo3"
version = "0.28.3"

[[package]]
name = "pyo3-build-config"
version = "0.28.3"

[[package]]
name = "serde-pyobject"
version = "0.8.0"
dependencies = ["pyo3 0.28.3"]

[[package]]
name = "serde-pyobject"
version = "0.9.0"
"""

PYTEST_PYPROJECT = """\
[project]
name = "demo"
version = "0.1.0"
dependencies = ["maturin==1.13.3", "pytest==9.1.1", "pytest-bdd==9.0.0"]
"""
ROOT_WORKSPACE = """\
[workspace]
members = ["native"]

[workspace.dependencies]
pyo3 = "0.28.3"
pyo3-build-config = "0.28.3"
"""
MULTI_DEFINITION = (
    "multi-ecosystem-groups:\n  maturin-pyo3:\n    schedule:\n      interval: daily\n"
)
OTHER_DEFINITION = (
    MULTI_DEFINITION + "  other-group:\n    schedule:\n      interval: daily\n"
)
CARGO_GROUP_ENTRY = (
    "  - package-ecosystem: cargo\n    directory: /\n"
    "    multi-ecosystem-group: maturin-pyo3\n"
    "    patterns: ['pyo3', 'pyo3-build-config']\n"
)
CARGO_GROUP_ENTRY_PYO3_ONLY = (
    "  - package-ecosystem: cargo\n    directory: /\n"
    "    multi-ecosystem-group: maturin-pyo3\n    patterns: ['pyo3']\n"
)
IGNORE_FAMILY = (
    "    ignore:\n      - dependency-name: pyo3\n"
    "      - dependency-name: pyo3-build-config\n"
)
# A narrow family group covering every class, so the only thing that can split
# the family in the minor class is the ignore rule below. If the policy stopped
# reading ignore rules, both members would share this group and the fixture
# would report nothing.
CLASS_FAMILY = """\
      family:
        patterns: ['pyo3', 'pyo3-build-config']
        update-types: [major, minor, patch]
"""
CLASS_CATCH_ALL = """\
      minor-and-patch:
        patterns: ['*']
        update-types: [minor, patch]
"""
# The exemption the tuple fixture records, for the relationship it exercises.
TUPLE_EXCEPTION = (
    "dependencies:\n  family_exceptions:\n"
    "    - relationship: maturin-pyo3\n"
    "      manifest: native/pyproject.toml\n"
    "      rationale: the nested project stays on the previous maturin line\n"
    "      review_trigger: review when maturin 1.14 ships\n"
)
MINOR_IGNORE = (
    "    ignore:\n      - dependency-name: pyo3\n"
    "        update-types: ['version-update:semver-minor']\n"
)
FAMILY_MINOR_PATCH = """\
      family:
        patterns: ['pyo3', 'pyo3-build-config']
        update-types: [minor, patch]
"""
MAJOR_FAMILY_IGNORE = (
    "    ignore:\n      - dependency-name: pyo3\n"
    "        update-types: ['version-update:semver-major']\n"
    "      - dependency-name: pyo3-build-config\n"
    "        update-types: ['version-update:semver-major']\n"
)
PATCH_FAMILY_IGNORE = (
    "    ignore:\n      - dependency-name: pyo3\n"
    "        update-types: ['version-update:semver-patch']\n"
    "      - dependency-name: pyo3-build-config\n"
    "        update-types: ['version-update:semver-patch']\n"
)
PATCH_IGNORE = (
    "    ignore:\n      - dependency-name: pytest-bdd\n"
    "        update-types: ['version-update:semver-patch']\n"
)
IGNORE_MATURIN = "    ignore:\n      - dependency-name: maturin\n"
PIP_GROUP_ENTRY = (
    "  - package-ecosystem: pip\n    directory: /\n"
    "    multi-ecosystem-group: maturin-pyo3\n    patterns: ['maturin']\n"
)
JOIN_PYO3 = "    multi-ecosystem-group: maturin-pyo3\n    patterns: ['pyo3']\n"
JOIN_MATURIN = "    multi-ecosystem-group: maturin-pyo3\n    patterns: ['maturin']\n"
JOIN_MATURIN_ELSEWHERE = (
    "    multi-ecosystem-group: other-group\n    patterns: ['maturin']\n"
)
JOIN_MATURIN_MISSING = (
    "    multi-ecosystem-group: maturin-pyo3\n    patterns: ['pytest']\n"
)

SCENARIOS: dict[str, dict[str, str]] = {
    # Both PyO3 packages in one narrow group ahead of the catch-all.
    "compliant_family": base(),
    # No narrow group: both fall to the catch-all.
    "split_family": base(CATCH_ALL),
    # A narrow group matches both, but an earlier group takes pyo3 first.
    "shadowed_family": base(SHADOWING + CATCH_ALL),
    # Every member is held back for its breaking class: nothing can move, so
    # the missing narrow group is not reported.
    "family_all_ignored_catch_all": {
        "Cargo.toml": CARGO,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(CATCH_ALL, extra=IGNORE_FAMILY),
    },
    # An optional member and a target-specific one still count as declared.
    "optional_member": base(
        CATCH_ALL,
        cargo=CARGO.replace(
            'pyo3-build-config = "0.28.3"',
            'pyo3-build-config = { version = "0.28.3", optional = true }',
        ),
    ),
    # A nested workspace member reaches Dependabot through its covered root.
    "nested_manifest_split": {
        ".concordat": SURFACES,
        "rust/Cargo.toml": NESTED_WORKSPACE,
        "rust/native/Cargo.toml": NESTED_MEMBER,
        "rust/Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(CATCH_ALL, Location(directory="/rust")),
    },
    "nested_manifest_grouped": {
        ".concordat": SURFACES,
        "rust/Cargo.toml": NESTED_WORKSPACE,
        "rust/native/Cargo.toml": NESTED_MEMBER,
        "rust/Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, Location(directory="/rust")
        ),
    },
    # A member of the root workspace is read through it, undeclared: the split
    # is seen in the member, and the grouped variant is clean.
    "workspace_member_split": {
        "Cargo.toml": ROOT_WORKSPACE,
        "native/Cargo.toml": NESTED_MEMBER,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(CATCH_ALL),
    },
    "workspace_member_grouped": {
        "Cargo.toml": ROOT_WORKSPACE,
        "native/Cargo.toml": NESTED_MEMBER,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(NARROW_FAMILY + CATCH_ALL),
    },
    # A workspace member is reached by both the member-directory job and the
    # workspace-root job. The member job ignores every family member, but the
    # root job leaves them free, so the family can still move and the missing
    # narrow group must be reported rather than hidden behind the member job.
    "workspace_member_root_job_updates": {
        "Cargo.toml": ROOT_WORKSPACE,
        "native/Cargo.toml": NESTED_MEMBER,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(
            CATCH_ALL, Location(directory="/native"), extra=IGNORE_FAMILY
        )
        + entries_of(dependabot(CATCH_ALL)),
    },
    # The member-directory job groups the family, but the workspace-root job
    # reaches the same member dependencies through its catch-all alone. The
    # root job can still split the family, so the member job's narrow group
    # must not suppress the grouping finding.
    "workspace_member_grouped_root_ungrouped": {
        "Cargo.toml": ROOT_WORKSPACE,
        "native/Cargo.toml": NESTED_MEMBER,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, Location(directory="/native")
        )
        + entries_of(dependabot(CATCH_ALL)),
    },
    # The member job shadows its narrow family group while the root job has no
    # narrow family group at all. The shadowed job needs DF-003 (move it ahead)
    # and the ungrouped root job needs DF-001 (add a group); one shadowed job
    # must not suppress the other job's missing-group repair.
    "workspace_member_shadowed_root_ungrouped": {
        "Cargo.toml": ROOT_WORKSPACE,
        "native/Cargo.toml": NESTED_MEMBER,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(
            SHADOWING + CATCH_ALL, Location(directory="/native")
        )
        + entries_of(dependabot(CATCH_ALL)),
    },
    # The root job matches every family member with a narrow group, but an
    # earlier group takes pyo3 first. That shadowing in the root job is still
    # a DF-003 split even though the member job groups the family cleanly.
    "workspace_member_grouped_root_shadowed": {
        "Cargo.toml": ROOT_WORKSPACE,
        "native/Cargo.toml": NESTED_MEMBER,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, Location(directory="/native")
        )
        + entries_of(dependabot(SHADOWING + CATCH_ALL)),
    },
    # The workspace-root job ignores every family member for every class, so
    # the grouped member job is the only job that can move the family and the
    # relationship is protected in every class.
    "workspace_member_grouped_root_ignored_family": {
        "Cargo.toml": ROOT_WORKSPACE,
        "native/Cargo.toml": NESTED_MEMBER,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, Location(directory="/native")
        )
        + entries_of(dependabot(CATCH_ALL, extra=IGNORE_FAMILY)),
    },
    # The workspace-root job ignores only the major class, so it can still
    # split the family in minor and patch while the grouped member job remains
    # clean in major. The report names the two classes the root job can move.
    "workspace_member_grouped_root_major_ignored": {
        "Cargo.toml": ROOT_WORKSPACE,
        "native/Cargo.toml": NESTED_MEMBER,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, Location(directory="/native")
        )
        + entries_of(dependabot(CATCH_ALL, extra=MAJOR_FAMILY_IGNORE)),
    },
    # A renamed bridge: Dependabot matches the published name, not the alias.
    "renamed_bridge_unprotected": base(
        NARROW_FAMILY + CATCH_ALL, cargo=SERDE_CARGO, lock=SERDE_LOCK
    ),
    "renamed_bridge_grouped_by_published_name": base(
        BRIDGE_PUBLISHED + CATCH_ALL, cargo=SERDE_CARGO, lock=SERDE_LOCK
    ),
    "renamed_bridge_grouped_by_alias": base(
        BRIDGE_ALIAS + CATCH_ALL, cargo=SERDE_CARGO, lock=SERDE_LOCK
    ),
    # maturin (Python) and PyO3 (Rust): an exact pin is not protection.
    "maturin_exact_pin": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        "uv.lock": UV_LOCK,
        ".github/dependabot.yml": dependabot(NARROW_FAMILY + CATCH_ALL)
        + UV_ENTRY
        + CATCH_ALL,
    },
    # An ignore rule on a member of an independently versioned tuple protects it.
    "maturin_pyo3_ignored": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        "uv.lock": UV_LOCK,
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, extra=SERDE_IGNORE.format(name="pyo3")
        )
        + UV_ENTRY
        + CATCH_ALL,
    },
    # Every member is held back for its breaking class, so nothing can drift
    # apart and the family is not reported.
    "maturin_family_all_ignored": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        "uv.lock": UV_LOCK,
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, extra=IGNORE_FAMILY
        )
        + UV_ENTRY
        + CATCH_ALL,
    },
    "maturin_bounded": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec=">=1.13.3,<2.0.0"),
        "uv.lock": UV_LOCK,
        ".github/dependabot.yml": dependabot(NARROW_FAMILY + CATCH_ALL)
        + UV_ENTRY
        + CATCH_ALL,
    },
    # One multi-ecosystem group takes maturin and PyO3 into a single pull
    # request, but that coordinates delivery only: it selects no compatible
    # versions, so the tuple is still unprotected without a bound or ignore.
    "maturin_multi_group": maturin_with_multi(
        MULTI_DEFINITION, JOIN_PYO3, JOIN_MATURIN
    ),
    # Both PyO3 packages join one multi-ecosystem group, but their own entries
    # provide no narrow group for the family: which job handles them for an
    # update class is unverified, so the relationship is indeterminate.
    "family_multi_group_precedence_unverified": {
        **base(CATCH_ALL),
        ".github/dependabot.yml": define_multi(
            dependabot(
                CATCH_ALL,
                extra="    multi-ecosystem-group: maturin-pyo3\n"
                "    patterns: ['pyo3', 'pyo3-build-config']\n",
            ),
            MULTI_DEFINITION,
        ),
    },
    # Only PyO3's entry joins: maturin still arrives alone.
    "maturin_multi_group_one_member": maturin_with_multi(
        MULTI_DEFINITION, JOIN_PYO3, ""
    ),
    # The members join different groups, so they arrive in different pull requests.
    "maturin_multi_group_split": maturin_with_multi(
        OTHER_DEFINITION, JOIN_PYO3, JOIN_MATURIN_ELSEWHERE
    ),
    # The entries name a group the file never defines: Dependabot rejects it.
    "maturin_multi_group_undefined": maturin_with_multi("", JOIN_PYO3, JOIN_MATURIN),
    # The group is defined and joined, but its patterns do not take maturin.
    "maturin_multi_group_patterns_miss": maturin_with_multi(
        MULTI_DEFINITION, JOIN_PYO3, JOIN_MATURIN_MISSING
    ),
    # The shape Dependabot needs: an entry that joins a group runs only that
    # group, so each ecosystem also keeps a plain entry for everything else.
    # Dependabot runs one job per entry and each job applies its own `ignore`
    # rules, so every job that reaches a member has to ignore it: the group
    # entries carry the ignores here, and the plain entries repeat them.
    "maturin_two_entries": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        ".github/dependabot.yml": two_entry_config(
            CARGO_GROUP_ENTRY + IGNORE_FAMILY + PIP_GROUP_ENTRY + IGNORE_MATURIN,
            dependabot(NARROW_FAMILY + CATCH_ALL, extra=IGNORE_FAMILY)
            + PIP_ENTRY
            + CATCH_ALL
            + IGNORE_MATURIN,
        ),
    },
    # A `target-branch` entry updates another branch's manifests, so its
    # breaking-class ignore says nothing about the job that can still take the
    # update on the audited branch. Crediting it would call the tuple
    # protected; the plain audited-branch entry can still move maturin.
    "maturin_release_branch_ignore": {
        **base(),
        **checkout_on_branch("main"),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        ".github/dependabot.yml": dependabot(NARROW_FAMILY + CATCH_ALL)
        + PIP_ENTRY
        + CATCH_ALL
        + on_branch(
            entries_of(
                dependabot(CATCH_ALL, Location(ecosystem="uv"), extra=IGNORE_MATURIN)
            ).replace("package-ecosystem: pip", "package-ecosystem: uv"),
            "release",
        ),
    },
    # An entry whose `target-branch` names the audited branch still updates
    # that branch, so it counts as coverage. Excluding every target-branch
    # entry would drop the only group and report the family as unmonitored.
    "maturin_target_branch_audited": {
        **base(),
        **checkout_on_branch("main"),
        ".github/dependabot.yml": on_branch(
            dependabot(NARROW_FAMILY + CATCH_ALL), "main"
        ),
    },
    # The audited-branch jobs hold every tuple member back, while a release
    # entry in the same pip ecosystem ignores nothing. It is excluded because
    # its target branch is not the audited one; without branch filtering it
    # would become a covering job that moves maturin and report DF-002.
    "maturin_release_branch_unignored": {
        **base(),
        **checkout_on_branch("main"),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        ".github/dependabot.yml": two_entry_config(
            CARGO_GROUP_ENTRY + IGNORE_FAMILY + PIP_GROUP_ENTRY + IGNORE_MATURIN,
            dependabot(NARROW_FAMILY + CATCH_ALL, extra=IGNORE_FAMILY)
            + PIP_ENTRY
            + CATCH_ALL
            + IGNORE_MATURIN,
        )
        + on_branch(
            entries_of(dependabot(CATCH_ALL, Location(ecosystem="pip"))),
            "release",
        ),
    },
    # No Git metadata means the audited branch is unknown, so a target-branch
    # entry's scope cannot be compared. That is uncertainty, not confirmed
    # missing coverage.
    "maturin_branch_unknown": {
        **base(),
        ".github/dependabot.yml": on_branch(
            dependabot(NARROW_FAMILY + CATCH_ALL), "main"
        ),
    },
    # The group entry is the job that handles maturin and it ignores the
    # breaking class, but the plain pip entry does not. Reading the handling
    # entry's rules alone would call the tuple protected; the plain job can
    # still move maturin, so it must be reported.
    "maturin_ignore_on_group_only": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        ".github/dependabot.yml": two_entry_config(
            CARGO_GROUP_ENTRY + PIP_GROUP_ENTRY + IGNORE_MATURIN,
            dependabot(NARROW_FAMILY + CATCH_ALL) + PIP_ENTRY + CATCH_ALL,
        ),
    },
    # The group entry takes maturin and does not ignore it, so the plain
    # entry's breaking-class ignore protects nothing: that job can still move
    # maturin on its own and the tuple can drift. Neither member is protected
    # elsewhere, so DF-002 is the only possible finding.
    "maturin_ignore_beside_group": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        ".github/dependabot.yml": two_entry_config(
            CARGO_GROUP_ENTRY + PIP_GROUP_ENTRY,
            dependabot(NARROW_FAMILY + CATCH_ALL)
            + PIP_ENTRY
            + CATCH_ALL
            + IGNORE_MATURIN,
        ),
    },
    # pytest-bdd 9.0.1 ended the pytest 9.1 and 9.2 incompatibility the pytest
    # relationship records, so a lock or a floor at or above it needs no ceiling.
    "pytest_bdd_locked_fixed": pytest_bdd_checkout("", lock="9.0.1"),
    "pytest_bdd_floor_fixed": pytest_bdd_checkout(">=9.0.1"),
    # Below the fix, by lock or by floor, the tuple is unprotected. 9.0.0 still
    # breaks on pytest 9.2.
    "pytest_bdd_locked_old": pytest_bdd_checkout("", lock="8.1.0"),
    "pytest_bdd_locked_before_fix": pytest_bdd_checkout("", lock="9.0.0"),
    "pytest_bdd_floor_before_fix": pytest_bdd_checkout(">=9.0.0"),
    # Nothing known about the version: the ceiling cannot be dropped, and the
    # update class is unknown too, so the relationship is indeterminate.
    "pytest_bdd_unknown": pytest_bdd_checkout(""),
    # The femtologging shape: pytest-bdd is ignored in the plain entry and the
    # group entry does not take it, so nothing updates it and the pytest tuple
    # is held back.
    "pytest_bdd_ignored_beside_group_entry": {
        "pyproject.toml": PYTEST_PYPROJECT,
        ".github/dependabot.yml": define_multi(
            "version: 2\nupdates:\n"
            + PIP_GROUP_ENTRY
            + "  - package-ecosystem: pip\n    directory: /\n"
            "    schedule:\n      interval: daily\n    groups:\n"
            + CATCH_ALL
            + "    ignore:\n      - dependency-name: pytest-bdd\n"
            "        update-types: ['version-update:semver-major']\n",
            MULTI_DEFINITION,
        ),
    },
    # One member ignores only the minor class, which a narrow group covers for
    # the major and patch classes. The ignore splits the family in the minor
    # class alone; treating it as a hold-back in every class would report the
    # patch class, where the narrow group takes both members, as split.
    "family_minor_ignore_patch_grouped": {
        "Cargo.toml": CARGO,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(
            CLASS_FAMILY + CLASS_CATCH_ALL, extra=MINOR_IGNORE
        ),
    },
    # Dependabot runs each covering entry as its own job. The first job ignores
    # the major class for every family member and the second ignores only the
    # patch class, so the second job can still move the family in the major
    # class: the family is not held back there and the major-class grouping
    # finding must be reported.
    "family_jobs_ignore_different_classes": {
        "Cargo.toml": CARGO,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(
            FAMILY_MINOR_PATCH, extra=MAJOR_FAMILY_IGNORE
        )
        + entries_of(dependabot(FAMILY_MINOR_PATCH, extra=PATCH_FAMILY_IGNORE)),
    },
    # A multi-ecosystem entry whose entry-level group takes only pyo3 while
    # its entry patterns miss the family, beside a plain job that ignores both
    # members. The active multi-ecosystem job keeps pyo3 eligible, so holdback
    # must use it too and report the partially held-back family instead of
    # treating both members as held back and suppressing the finding.
    "family_multi_group_entry_group_one_member": {
        "Cargo.toml": CARGO,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": define_multi(
            "version: 2\nupdates:\n"
            "  - package-ecosystem: cargo\n    directory: /\n"
            "    multi-ecosystem-group: maturin-pyo3\n"
            "    patterns: ['serde']\n"
            "    schedule:\n      interval: daily\n    groups:\n"
            "      pyo3-only:\n        patterns: ['pyo3']\n"
            + entries_of(dependabot(NARROW_FAMILY + CATCH_ALL, extra=IGNORE_FAMILY)),
            MULTI_DEFINITION,
        ),
    },
    # A catch-all listed ahead of an existing narrow family group takes both
    # members first. The narrow group matches the whole family and is shadowed,
    # so the repair is DF-003 (move it ahead), not DF-001 (add a group).
    "catch_all_shadows_family": {
        "Cargo.toml": CARGO,
        "Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(CATCH_ALL + NARROW_FAMILY),
    },
    # The only ceiling on maturin is in the nested manifest the repository has
    # reviewed out of the tuple. Honouring the exemption leaves the tuple
    # unprotected, which is DF-002; reading the exempted declaration would
    # find a bound and report nothing, hiding the lack of protection.
    "tuple_exemption_elsewhere": {
        "Cargo.toml": CARGO,
        "Cargo.lock": LOCK,
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        "uv.lock": UV_LOCK,
        "native/pyproject.toml": BOUNDED_NESTED_MATURIN,
        ".concordat": TUPLE_EXCEPTION,
        ".github/dependabot.yml": define_multi(
            "version: 2\nupdates:\n"
            + entries_of(dependabot(NARROW_FAMILY + CATCH_ALL))
            + "  - package-ecosystem: uv\n    directory: /\n"
            "    schedule:\n      interval: daily\n    groups:\n"
            + CATCH_ALL
            + "  - package-ecosystem: pip\n    directory: /native\n"
            "    schedule:\n      interval: daily\n    groups:\n" + CATCH_ALL,
            MULTI_DEFINITION,
        ),
    },
    # A patch-only ignore rule empties the update but does not protect the
    # breaking class, so the tuple can still drift apart.
    "pytest_bdd_patch_ignored": {
        "pyproject.toml": PYTEST_PYPROJECT,
        ".github/dependabot.yml": dependabot(
            CATCH_ALL, Location(ecosystem="pip"), extra=PATCH_IGNORE
        ),
    },
    # The merged cuprum shape: a lone group entry leaves the rest of the
    # ecosystem unhandled, so a family that needs a narrow group reads as split.
    "family_lone_group_entry": {
        **base(),
        ".github/dependabot.yml": define_multi(
            "version: 2\nupdates:\n" + CARGO_GROUP_ENTRY_PYO3_ONLY,
            MULTI_DEFINITION,
        ),
    },
    # A pure-Python repository with a copied wheel template: PyO3 is absent, so
    # the maturin relationship does not apply and no lockstep is invented.
    "pure_python_template": {
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        ".github/dependabot.yml": dependabot(CATCH_ALL, Location(ecosystem="pip")),
    },
    # A catalog relationship that records no migration still renders its finding.
    "pylint_catch_all": {
        "pyproject.toml": PYLINT_PYPROJECT,
        "uv.lock": PYLINT_LOCK,
        ".github/dependabot.yml": dependabot(CATCH_ALL, Location(ecosystem="uv")),
    },
    # Type identity: ortho_config and fluent-bundle in one group.
    "fluent_grouped": {
        "Cargo.toml": NETSUKE_CARGO,
        "Cargo.lock": NETSUKE_LOCK,
        ".github/dependabot.yml": dependabot(FLUENT_GROUP + CATCH_ALL),
    },
    # The lock lists both packages only as siblings of the demo project and
    # records no edge between them: the type boundary cannot be judged.
    "fluent_coexist_only": {
        "Cargo.toml": NETSUKE_CARGO,
        "Cargo.lock": NETSUKE_COEXIST_LOCK,
        ".github/dependabot.yml": dependabot(FLUENT_GROUP + CATCH_ALL),
    },
    "fluent_split": {
        "Cargo.toml": NETSUKE_CARGO,
        "Cargo.lock": NETSUKE_LOCK,
        ".github/dependabot.yml": dependabot(CATCH_ALL),
    },
    "fluent_without_lock": {
        "Cargo.toml": NETSUKE_CARGO,
        ".github/dependabot.yml": dependabot(FLUENT_GROUP + CATCH_ALL),
    },
    # Unrelated duplicate crate versions are not a defect.
    "unrelated_duplicates": {
        "Cargo.toml": SERDE_A,
        "native/Cargo.toml": SERDE_B,
        ".concordat": (
            "language:\n  rust:\n    surfaces:\n"
            "      - path: Cargo.toml\n      - path: native/Cargo.toml\n"
        ),
        "Cargo.lock": 'version = 4\n[[package]]\nname = "serde"\nversion = "1.0.100"\n',
        # Each standalone surface has its own lock, as Cargo gives a package
        # no other; a shared lock would leave the second surface unjudged. The
        # two locks pin distinct versions so a policy that compared them would
        # flag the unrelated crates.
        "native/Cargo.lock": (
            'version = 4\n[[package]]\nname = "serde"\nversion = "1.0.200"\n'
        ),
        ".github/dependabot.yml": dependabot(
            CATCH_ALL, Location(directories="['/', '/native']")
        ),
    },
    # An undeclared manifest that names no related package cannot hide a
    # relationship, so it draws no finding.
    "undeclared_unrelated_manifest": {
        "tools/Cargo.toml": SERDE_A,
        ".github/dependabot.yml": dependabot(CATCH_ALL),
    },
    # An undeclared manifest that cannot be decoded may hide one: fail closed.
    "undeclared_unparsable_manifest": {
        "tools/Cargo.toml": "[package\nname = ",
        ".github/dependabot.yml": dependabot(CATCH_ALL),
    },
    # A Cargo manifest no declared surface governs is not read, and says so.
    "undeclared_manifest": {
        "rust/Cargo.toml": CARGO,
        "rust/Cargo.lock": LOCK,
        ".github/dependabot.yml": dependabot(NARROW_FAMILY + CATCH_ALL),
    },
    # An intentionally older generation recorded as a reviewed exception.
    "split_with_exception": {
        **base(CATCH_ALL),
        ".concordat": EXCEPTION,
    },
    # An exception without a review trigger is a problem, not an exemption.
    "split_with_incomplete_exception": {
        **base(CATCH_ALL),
        ".concordat": INCOMPLETE_EXCEPTION,
    },
    # No Dependabot configuration: nothing can be established.
    "no_dependabot": {"Cargo.toml": CARGO, "Cargo.lock": LOCK},
    # A Rust manifest that cannot be parsed.
    "unparsable_manifest": {
        "Cargo.toml": "[package\nname = ",
        ".github/dependabot.yml": dependabot(CATCH_ALL),
    },
    # A Python project outside the root is not read, and says so.
    "nested_pyproject": {
        "sub/pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        ".github/dependabot.yml": dependabot(CATCH_ALL, Location(ecosystem="pip")),
    },
    # Nothing declared: no relationship applies.
    "no_declarations": {".github/dependabot.yml": dependabot(CATCH_ALL)},
    # A target-specific member is still a declared member of the family.
    "target_specific_member": base(
        NARROW_FAMILY + CATCH_ALL,
        cargo=CARGO.replace(
            'pyo3-build-config = "0.28.3"',
            "[target.'cfg(unix)'.dependencies]\npyo3-build-config = \"0.28.3\"",
        ),
    ),
    # A lock gives one member two identities: the exchanged type has no single one.
    "renamed_bridge_version_skew": base(
        BRIDGE_PUBLISHED + CATCH_ALL,
        cargo=SERDE_CARGO,
        lock=BRIDGE_SKEW_LOCK,
    ),
    # A declared Fluent version differs from the one ortho_config links.
    "fluent_boundary_mismatch": {
        "Cargo.toml": FLUENT_SKEW_CARGO,
        "Cargo.lock": FLUENT_SKEW_LOCK,
        ".github/dependabot.yml": dependabot(FLUENT_GROUP + CATCH_ALL),
    },
    # A documented bound still holds.
    "protected_bound_held": {
        **base(),
        ".concordat": PROTECTED_BOUND.format(bound="<0.29"),
    },
    # The declaration now admits a version the documented bound excluded.
    "protected_bound_relaxed": {
        **base(cargo=PYO3_029_CARGO, lock=PYO3_029_LOCK),
        ".concordat": PROTECTED_BOUND.format(bound="<0.29"),
    },
    # A bound this audit cannot parse is indeterminate, not held.
    "protected_bound_unknown": {
        **base(),
        ".concordat": PROTECTED_BOUND.format(bound="latest"),
    },
    # A copied Makefile still satisfies the canonical PyO3 line.
    "derived_satisfied": {
        **base(),
        ".concordat": DERIVED_SATISFIES,
        "Makefile": MAKEFILE.format(pyo3="0.28.3", maturin="1.13.3"),
    },
    # The Build file has drifted from the canonical PyO3 line.
    "derived_drifted": {
        **base(),
        ".concordat": DERIVED_SATISFIES,
        "Makefile": MAKEFILE.format(pyo3="0.29.0", maturin="1.13.3"),
    },
    # An equal comparison catches a copied maturin pin that moved alone.
    "derived_equal_drifted": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        "uv.lock": UV_LOCK,
        ".concordat": DERIVED_EQUAL,
        "Makefile": MAKEFILE.format(pyo3="0.28.3", maturin="1.14.0"),
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, extra=IGNORE_FAMILY
        )
        + UV_ENTRY
        + CATCH_ALL,
    },
    # A declared sibling file is missing: the canonical value cannot be checked
    # against it, so the derived input is indeterminate.
    "derived_sibling_missing": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        "uv.lock": UV_LOCK,
        ".concordat": DERIVED_SIBLING_MISSING,
        "Makefile": MAKEFILE.format(pyo3="0.28.3", maturin="1.13.3"),
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, extra=IGNORE_FAMILY
        )
        + UV_ENTRY
        + CATCH_ALL,
    },
    # A declared sibling has drifted from the canonical value.
    "derived_sibling_drifted": {
        **base(),
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        "uv.lock": UV_LOCK,
        ".concordat": DERIVED_SIBLING_DRIFTED,
        "Makefile": MAKEFILE.format(pyo3="0.28.3", maturin="1.13.3"),
        "other.mk": "MATURIN_VERSION := 1.14.0\n",
        ".github/dependabot.yml": dependabot(
            NARROW_FAMILY + CATCH_ALL, extra=IGNORE_FAMILY
        )
        + UV_ENTRY
        + CATCH_ALL,
    },
    # An action pin with no matching review is unapproved.
    "action_pin_unreviewed": {
        **base(),
        ".concordat": ACTION_PIN,
        ".github/workflows/ci.yml": WORKFLOW,
    },
    # Duplicate pip/uv coverage beside an unreviewed action pin, so a
    # wrong-kind envelope has two things a policy could wrongly judge.
    "duplicate_pip_uv_action_pin": {
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        "uv.lock": UV_LOCK,
        ".concordat": ACTION_PIN,
        ".github/workflows/ci.yml": WORKFLOW,
        ".github/dependabot.yml": dependabot(CATCH_ALL)
        + PIP_ENTRY
        + UV_ENTRY
        + CATCH_ALL,
    },
    # pip and uv entries over one project update the same requirement twice.
    "duplicate_pip_uv": {
        "pyproject.toml": MATURIN_PYPROJECT.format(spec="==1.13.3"),
        "uv.lock": UV_LOCK,
        ".github/dependabot.yml": dependabot(CATCH_ALL)
        + PIP_ENTRY
        + UV_ENTRY
        + CATCH_ALL,
    },
    # A contract naming no known relationship is indeterminate.
    "contract_unknown": {
        **base(),
        ".concordat": CONTRACT_UNKNOWN,
    },
    # Exempting the only declared member does not excuse the missing one.
    "contract_exempt_member_missing": {
        "Cargo.toml": PYO3_ONLY_CARGO,
        "Cargo.lock": PYO3_ONLY_LOCK,
        ".concordat": CONTRACT_EXEMPT_MEMBER_MISSING,
        ".github/dependabot.yml": dependabot(NARROW_FAMILY + CATCH_ALL),
    },
    # The exempted declaration's older identity is not compared with the linked
    # one, so the reviewed exception does not fire the finding it records.
    "fluent_exempt_nested_skew": {
        "Cargo.toml": NETSUKE_CARGO,
        "native/Cargo.toml": FLUENT_NESTED_CARGO,
        "Cargo.lock": FLUENT_SKEW_LOCK,
        "native/Cargo.lock": FLUENT_SKEW_LOCK,
        ".concordat": FLUENT_EXEMPT_NESTED,
        ".github/dependabot.yml": dependabot(
            FLUENT_GROUP + CATCH_ALL, Location(directories="['/', '/native']")
        ),
    },
    # One declaration carries a ceiling while another is held back by a
    # breaking-class ignore rule: together they protect the member.
    "maturin_mixed_protection": {
        **base(),
        "pyproject.toml": BOUNDED_MATURIN_PYPROJECT,
        "packages/other/pyproject.toml": OTHER_MATURIN_PYPROJECT,
        ".github/dependabot.yml": dependabot(NARROW_FAMILY + CATCH_ALL)
        + PIP_ENTRY
        + CATCH_ALL
        + OTHER_PIP_ENTRY
        + CATCH_ALL
        + SERDE_IGNORE.format(name="maturin"),
    },
}


def build_scenario(files: dict[str, str]) -> DependencyFamilyEnvelope:
    """Lay *files* out as a checkout and return the production envelope."""
    with tempfile.TemporaryDirectory(prefix="dependency-family-fixture-") as scratch:
        checkout = Path(scratch)
        for relative, text in files.items():
            path = checkout / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        envelope = build_dependency_family_envelope(checkout)
    envelope["repository"]["path"] = RECORDED_REPOSITORY_PATH
    return envelope


def render() -> str:
    """Return the bundled fixtures document as text."""
    fixtures = {name: build_scenario(files) for name, files in SCENARIOS.items()}
    # Base the wrong-kind case on a scenario that also exercises the paths a
    # foreign envelope must not reach: DF-008's duplicate coverage and DF-009's
    # unreviewed pin. A policy that judged them anyway would report more than
    # the one rejection.
    # The wrong-kind payload carries both an unreviewed action pin and duplicate
    # pip/uv coverage, so a policy that judged either would add a finding beside
    # the single rejection. With the declared kind it produces both.
    wrong_kind = {
        **fixtures["duplicate_pip_uv_action_pin"],
        "kind": "policy-input/other",
    }
    fixtures["wrong_kind"] = typ.cast("DependencyFamilyEnvelope", wrong_kind)
    return json.dumps({"fixtures": fixtures}, indent=2, sort_keys=False) + "\n"


def main() -> None:
    """Write `data.json` beside this script."""
    DATA_PATH.write_text(render(), encoding="utf-8")


if __name__ == "__main__":
    main()
