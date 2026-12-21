mock_provider "github" {
  alias = "mock"
}

run "repository_defaults" {
  command = plan

  providers = {
    github = github.mock
  }

  variables {
    name        = "concordat-repo"
    visibility  = "internal"
    topics      = ["standards", "audit"]
    description = "Repository under test"
  }

  assert {
    condition     = github_repository.this.allow_squash_merge == true
    error_message = "squash merge should remain enabled by default"
  }

  assert {
    condition = (
      github_repository.this.allow_merge_commit == false &&
      github_repository.this.allow_rebase_merge == false
    )
    error_message = "merge commits and rebase merges must be disabled by default"
  }

  assert {
    condition     = github_repository.this.allow_auto_merge == true
    error_message = "auto-merge must be enabled by default"
  }

  assert {
    condition = (
      github_repository.this.squash_merge_commit_title == "PR_TITLE" &&
      github_repository.this.squash_merge_commit_message == "PR_BODY"
    )
    error_message = "squash commits must take their title and message from the pull request"
  }

  assert {
    condition     = github_repository.this.allow_update_branch == true
    error_message = "suggesting branch updates must stay enabled"
  }

  assert {
    condition     = github_repository.this.delete_branch_on_merge == true
    error_message = "merged branches must be deleted by default"
  }

  assert {
    condition = (
      github_workflow_repository_permissions.this.default_workflow_permissions == "write" &&
      github_workflow_repository_permissions.this.can_approve_pull_request_reviews == true
    )
    error_message = "Actions must default to read and write and be able to approve pull requests"
  }
}

run "repository_apply_smoke" {
  command = apply

  providers = {
    github = github.mock
  }

  variables {
    name        = "concordat-repo"
    visibility  = "internal"
    topics      = ["standards", "audit"]
    description = "Repository under test"
  }

  assert {
    condition     = github_repository.this.allow_squash_merge == true
    error_message = "squash merge must stay enabled after apply"
  }

  assert {
    condition = (
      github_repository.this.allow_merge_commit == false &&
      github_repository.this.allow_rebase_merge == false
    )
    error_message = "merge commits and rebase merges must stay disabled after apply"
  }

  assert {
    condition = (
      github_repository.this.squash_merge_commit_title == "PR_TITLE" &&
      github_repository.this.squash_merge_commit_message == "PR_BODY" &&
      github_repository.this.allow_auto_merge == true &&
      github_workflow_repository_permissions.this.default_workflow_permissions == "write"
    )
    error_message = "the squash defaults, auto-merge and workflow permissions must hold after apply"
  }
}

run "auto_merge_cannot_be_disabled" {
  command = plan

  providers = {
    github = github.mock
  }

  variables {
    name             = "concordat-repo"
    merge_strategies = { allow_auto_merge = false }
  }

  expect_failures = [var.merge_strategies]
}
