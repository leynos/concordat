# main-push-runner

Audits the runners of the jobs that run on a push to `main`. The audit is
read-only. It evaluates the decoded-workflow envelope that
`main-owned-codescene-coverage` also uses, built by
`concordat artefact rule run`; it never executes a workflow.

## MP-001

Post-merge CI runs on GitHub-hosted runners. A job that a push to `main`
reaches must not resolve to a Ubicloud label on that push.

- **Reach.** A workflow is reached when its `push` trigger has no branch
  filter (a filter on tags alone reaches no branch), names `main`, or names a
  glob. A workflow another reached workflow calls with a local
  `uses: ./.github/workflows/...` is reached too, and its runner comes from the
  caller's `with`. A pull-request-only workflow, a push to other branches only,
  and a job guarded by `github.event_name == 'pull_request'` or `!= 'push'`
  (with no `||`) are out of scope.
- **Compliant routing.** A runner expression whose push arm is GitHub-hosted,
  such as
  `${{ github.event_name == 'push' && 'ubuntu-latest' ||
  'ubicloud-standard-2' }}`,
  passes, and so does the mirror form that gives Ubicloud to `pull_request`
  and a hosted runner otherwise.
- **Cache writers stay.** A job that fills a Ubicloud cache which
  pull-request jobs restore stays on Ubicloud. The rule recognizes the wiring:
  `ubicloud/cache`, `export-ubicloud-cache-credentials`, an `actions/cache`
  step (Ubicloud serves it transparently on its runners),
  `cache-provider: external`, or an `expect-cache` input, in the job or in the
  local workflow it calls. The cache is separate from GitHub's, so a writer
  moved to a hosted runner would starve the pull-request lanes.
- **Indeterminate.** A runner chosen from `needs`, `vars`, `env` or
  `fromJSON`, or a workflow that cannot be decoded, is indeterminate.

## Named exemptions

The `exemptions` parameter lists jobs that stay on Ubicloud on a push to `main`
without filling a cache. Each names the repository (`owner/name`, read from the
`origin` remote), the workflow file, the job, and the reason. An entry with a
blank reason is ignored.

## Out of scope

The rule does not judge whether a cache writer does more than the cache needs
(a full lint or test run beyond the build that fills it). That trim is a
per-repository decision, not a verdict.
