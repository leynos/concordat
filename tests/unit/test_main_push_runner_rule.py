"""Specify dispatch for the main-push runner package."""

from __future__ import annotations

import typing as typ

from concordat.rules import packages
from concordat.rules.codescene_coverage_envelope import ENVELOPE_KIND

if typ.TYPE_CHECKING:
    import pathlib


def test_main_push_runner_reads_the_decoded_workflow_envelope(
    tmp_path: pathlib.Path,
) -> None:
    """Resolve the envelope through the kind the manifest declares.

    The package shares the CV-005 workflow envelope and names it only in its
    manifest's `sensor.input`, so the kind is the whole of what matches the two.
    """
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        "on:\n  push:\n    branches: [main]\njobs:\n  test:\n"
        "    runs-on: ubuntu-latest\n    steps: []\n",
        encoding="utf-8",
    )

    envelope = typ.cast(
        "dict[str, typ.Any]",
        packages.default_envelope_builder("main-push-runner", tmp_path),
    )

    assert envelope["kind"] == ENVELOPE_KIND, envelope
    assert [workflow["path"] for workflow in envelope["workflows"]] == [
        ".github/workflows/ci.yml"
    ], envelope
