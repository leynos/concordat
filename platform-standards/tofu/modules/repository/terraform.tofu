terraform {
  required_providers {
    github = {
      source = "hashicorp/github"
      # 6.8 added github_workflow_repository_permissions. 6.13 looks up the
      # organization while planning, which breaks the offline fixtures that plan
      # with a placeholder token, so the range stops below it until that is fixed.
      version = ">= 6.12, < 6.13"
    }
  }
}
