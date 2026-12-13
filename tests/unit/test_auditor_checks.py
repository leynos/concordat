"""Unit tests for Auditor checks."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from concordat.auditor import checks
from concordat.auditor.models import (
    AuditContext,
    BranchProtection,
    CollaboratorPermission,
    LabelState,
    RepositorySnapshot,
    RequiredPullRequestReviews,
    RequiredStatusChecks,
    TeamPermission,
    WorkflowPermissions,
)
from concordat.auditor.priority import load_priority_model


def _base_context() -> AuditContext:
    """Return a baseline audit context for ``example/demo`` that tests vary."""
    repository = RepositorySnapshot(
        owner="example",
        name="demo",
        default_branch="main",
        allow_squash_merge=True,
        allow_merge_commit=False,
        allow_rebase_merge=False,
        allow_auto_merge=True,
        delete_branch_on_merge=True,
        squash_merge_commit_title="PR_TITLE",
        squash_merge_commit_message="PR_BODY",
        allow_update_branch=True,
    )
    protection = BranchProtection(
        enforce_admins=True,
        require_signed_commits=True,
        required_linear_history=True,
        require_conversation_resolution=True,
        allows_deletions=False,
        allows_force_pushes=False,
        status_checks=RequiredStatusChecks(
            strict=True, contexts=("concordat/auditor",)
        ),
        pull_request_reviews=RequiredPullRequestReviews(
            required_approvals=2,
            dismiss_stale_reviews=True,
            require_code_owner_reviews=True,
        ),
    )
    teams = (TeamPermission(slug="platform", permission="maintain"),)
    collaborators: tuple[CollaboratorPermission, ...] = ()
    labels = (
        LabelState(
            name="priority/p0-blocker",
            color="b60205",
            description="Blocking incidents.",
        ),
    )
    model = load_priority_model(
        Path("platform-standards/canon/priorities/priority-model.yaml")
    )
    return AuditContext(
        repository=repository,
        branch_protection=protection,
        teams=teams,
        collaborators=collaborators,
        labels=labels,
        priority_model=model,
        workflow_permissions=WorkflowPermissions(
            default_workflow_permissions="write",
            can_approve_pull_request_reviews=True,
        ),
    )


def _findings(context: AuditContext, rule_id: str) -> list[checks.Finding]:
    """Return the findings one rule raises for *context*."""
    registry = checks.build_registry(context.priority_model)
    return [item for item in registry.evaluate(context) if item.rule_id == rule_id]


def _with_repository(context: AuditContext, **changes: object) -> AuditContext:
    """Return *context* with its repository settings changed."""
    repository = dataclasses.replace(context.repository, **changes)
    return dataclasses.replace(context, repository=repository)


def test_the_baseline_raises_no_repository_setting_findings() -> None:
    """A repository that meets the standard has no RS-002 or RS-004 finding."""
    context = _base_context()
    assert _findings(context, "RS-002") == []
    assert _findings(context, "RS-004") == []


def test_auto_merge_is_now_required() -> None:
    """Disabled auto-merge is drift; enabled auto-merge is the standard."""
    drifted = _with_repository(_base_context(), allow_auto_merge=False)
    messages = [item.message for item in _findings(drifted, "RS-002")]
    assert len(messages) == 1
    assert "allow_auto_merge is disabled" in messages[0]
    assert _findings(drifted, "RS-002")[0].level == "error"


def test_each_squash_default_is_checked_on_its_own() -> None:
    """A wrong squash title and a wrong message are two findings."""
    drifted = _with_repository(
        _base_context(),
        squash_merge_commit_title="COMMIT_OR_PR_TITLE",
        squash_merge_commit_message="COMMIT_MESSAGES",
    )
    found = _findings(drifted, "RS-002")
    assert [item.properties for item in found] == [
        {"squash_merge_commit_title": "COMMIT_OR_PR_TITLE"},
        {"squash_merge_commit_message": "COMMIT_MESSAGES"},
    ]
    assert all("pull request" in item.message for item in found)


def test_an_unreadable_squash_default_is_drift() -> None:
    """An absent default, read as an empty string, is reported."""
    drifted = _with_repository(
        _base_context(), squash_merge_commit_title="", squash_merge_commit_message=""
    )
    assert len(_findings(drifted, "RS-002")) == 2


def test_disabled_branch_updates_are_drift() -> None:
    """The suggestion to update a pull request branch must stay on."""
    drifted = _with_repository(_base_context(), allow_update_branch=False)
    found = _findings(drifted, "RS-002")
    assert len(found) == 1
    assert "allow_update_branch is disabled" in found[0].message
    assert "rebase" in found[0].message


def test_workflow_permissions_report_each_departure() -> None:
    """Read-only defaults and no Actions approval are separate findings."""
    context = dataclasses.replace(
        _base_context(),
        workflow_permissions=WorkflowPermissions(
            default_workflow_permissions="read",
            can_approve_pull_request_reviews=False,
        ),
    )
    found = _findings(context, "RS-004")
    assert [item.level for item in found] == ["error", "error"]
    assert "'read'" in found[0].message
    assert "can_approve_pull_request_reviews" in found[1].message


def test_a_refused_workflow_permissions_read_is_a_warning() -> None:
    """A token without administration scope cannot say, so it warns once."""
    context = dataclasses.replace(
        _base_context(),
        workflow_permissions=WorkflowPermissions(None, None, refused=True),
    )
    found = _findings(context, "RS-004")
    assert [item.level for item in found] == ["warning"]
    assert "administration read" in found[0].message


def test_a_rate_limited_workflow_permissions_read_names_the_rate_limit() -> None:
    """A spent rate limit wants a wait, not administration scope."""
    context = dataclasses.replace(
        _base_context(),
        workflow_permissions=WorkflowPermissions(
            None, None, refused=True, rate_limited=True
        ),
    )
    found = _findings(context, "RS-004")
    assert [item.level for item in found] == ["warning"]
    assert "rate limit" in found[0].message
    assert "administration" not in found[0].message


def test_a_snapshot_without_workflow_permissions_warns_once() -> None:
    """A snapshot that never read the endpoint does not claim compliance."""
    context = dataclasses.replace(_base_context(), workflow_permissions=None)
    found = _findings(context, "RS-004")
    assert [item.level for item in found] == ["warning"]
    assert "was not read" in found[0].message


def test_merge_mode_detects_drift() -> None:
    """Ensure merge strategy deviations produce RS-002 findings."""
    context = _base_context()
    broken_repo = dataclasses.replace(
        context.repository,
        allow_merge_commit=True,
        allow_squash_merge=False,
    )
    context = dataclasses.replace(context, repository=broken_repo)
    registry = checks.build_registry(context.priority_model)
    findings = registry.evaluate(context)
    assert any(item.rule_id == "RS-002" for item in findings)


def test_branch_protection_missing_reports_error() -> None:
    """Verify missing branch protection is surfaced as BP-001."""
    context = _base_context()
    context = dataclasses.replace(context, branch_protection=None)
    registry = checks.build_registry(context.priority_model)
    findings = registry.evaluate(context)
    assert any(item.rule_id == "BP-001" for item in findings)


def test_priority_labels_detect_missing_label() -> None:
    """Missing canonical labels should register LB-001 findings."""
    context = _base_context()
    # Remove all labels to guarantee a finding.
    context = dataclasses.replace(context, labels=())
    registry = checks.build_registry(context.priority_model)
    findings = registry.evaluate(context)
    assert any(item.rule_id == "LB-001" for item in findings)
