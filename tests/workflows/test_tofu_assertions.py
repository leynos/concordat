"""Exercise the CI assertion gate with real Conftest runs."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
POLICIES = Path("platform-standards/tofu/policies")


@pytest.mark.parametrize("scenario", ["complete", "empty", "missing", "failure"])
def test_tofu_assertion_gate(tmp_path: Path, scenario: str) -> None:
    """Require all three suites and propagate an assertion failure to Make."""
    shutil.copy(ROOT / "Makefile", tmp_path)
    policies = shutil.copytree(ROOT / POLICIES, tmp_path / POLICIES)
    if scenario == "empty":
        for suite in policies.glob("*_test.rego"):
            suite.unlink()
    elif scenario == "missing":
        (policies / "team_test.rego").unlink()
    elif scenario == "failure":
        with (policies / "team_test.rego").open("a", encoding="utf-8") as suite:
            suite.write("\ntest_controlled_failure if { false }\n")

    make = shutil.which("make")
    assert make is not None
    result = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv
        [make, "verify-tofu"], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert (result.returncode == 0) == (scenario == "complete"), (
        result.stdout + result.stderr
    )
    if scenario == "failure":
        assert "test_controlled_failure" in result.stdout + result.stderr
