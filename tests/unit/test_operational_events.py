"""Observe the real operation boundaries without exposing their inputs."""

from __future__ import annotations

import logging
import typing as typ

import pytest

from concordat import credentials, estate_execution
from concordat.errors import OperationalRuleError
from concordat.rules import run_rule
from scripts import parabellum_checkout
from scripts import parabellum_sweep as sweep

if typ.TYPE_CHECKING:
    from pathlib import Path


def test_operation_fields_exclude_secrets(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Inspect the complete event for successes and a credential-bearing failure."""
    caplog.set_level(logging.DEBUG, logger="concordat.operations")
    marker = "private-environment-value"
    environment = dict.fromkeys(credentials.CREDENTIAL_KEYS, marker)
    environment["TF_PLUGIN_CACHE_DIR"] = str(tmp_path)
    options = estate_execution.ExecutionOptions(
        github_owner="org", github_token=marker, environment=environment
    )
    estate_execution._prepare_execution_environment(options)
    parabellum_checkout._git(
        ["--version"], operation="resolve-git-head", resource=marker
    )
    with pytest.raises(OperationalRuleError):
        parabellum_checkout._git([marker], operation=marker, resource=marker)
    run_rule("documentation-presence", tmp_path)
    row = sweep._excluded_record(marker, marker, version="1")
    sweep._append_record(tmp_path / "ledger.jsonl", [], row)
    events = [
        r.__dict__["event"] for r in caplog.records if r.name == "concordat.operations"
    ]
    _assert_operation_outcomes(events)
    for event in events:
        assert all(len(str(value)) <= 64 for value in event.values())
    for forbidden in (*credentials.CREDENTIAL_KEYS, *environment.values()):
        assert forbidden not in repr(events)


def _assert_operation_outcomes(events: list[dict[str, typ.Any]]) -> None:
    """Require timed, labelled events for every exercised boundary."""
    assert {event["category"] for event in events} == {
        "cache",
        "git",
        "error",
        "rule",
        "sweep",
    }
    assert all(event["elapsed_seconds"] >= 0 for event in events)
    assert all(event["tool"] and event["operation"] for event in events)
    assert events[-1]["verdict"] == "excluded"
    assert any(event["error_class"] == "OperationalRuleError" for event in events)
