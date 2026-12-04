# MP-001: A job that runs on a push to main uses a GitHub-hosted runner unless
# it fills a Ubicloud cache that pull-request jobs restore.
#
# The Python envelope has already decoded each workflow document (it is the
# CV-005 workflow envelope). This policy works out which workflows a push to
# main reaches, directly or through a local reusable-workflow call, and which
# of their jobs can resolve to a Ubicloud label. A job that fills a Ubicloud
# cache stays on Ubicloud by design: Ubicloud's cache is separate from
# GitHub's, so moving the writer would leave every pull-request lane cold.
# Such a job is recognized by the cache wiring it carries, and a named
# exemption in the manifest covers any other case with a recorded reason.
#
# The policy reads text, not expressions. A runner choice it cannot read, an
# expression over `needs`, `vars`, `env` or `fromJSON`, is indeterminate rather
# than clean, and so is a workflow that cannot be decoded.
package canon.lint_rules.main_push_runner

import rego.v1

finding(verdict, path, message) := {
  "rule_id": "MP-001",
  "severity": "error",
  "verdict": verdict,
  "path": path,
  "line": 0,
  "msg": message,
}

workflows_dir := ".github/workflows"

workflows := object.get(input, "workflows", [])

envelope_ok if {
  input.schema_version == 1
  input.kind == "policy-input/main-owned-codescene-coverage"
  is_array(workflows)
}

# -- Decoded documents ---------------------------------------------------------

parsed_by_path[path] := parsed if {
  some workflow in workflows
  is_object(workflow)
  object.get(workflow, "error", null) == null
  parsed := object.get(workflow, "parsed", null)
  is_object(parsed)
  path := object.get(workflow, "path", workflows_dir)
}

# GitHub spells the trigger key `on`; a YAML 1.1 loader resolves it to `true`,
# which JSON renders as the key "true". Read both.
triggers(parsed) := parsed["on"] if "on" in object.keys(parsed)

triggers(parsed) := parsed["true"] if {
  not "on" in object.keys(parsed)
  "true" in object.keys(parsed)
}

events(on) := {on} if is_string(on)

events(on) := {event | some event in on} if is_array(on)

events(on) := {event | some event, _ in on} if is_object(on)

# A push reaches main when its filter is absent, names main, or names a glob.
push_reaches_main(on) if {
  not is_object(on)
  "push" in events(on)
}

push_reaches_main(on) if {
  is_object(on)
  "push" in object.keys(on)
  not is_object(on.push)
}

# A push filtered by tags alone never reaches a branch.
push_reaches_main(on) if {
  is_object(on)
  is_object(on.push)
  not "branches" in object.keys(on.push)
  not "tags" in object.keys(on.push)
  not "tags-ignore" in object.keys(on.push)
}

push_reaches_main(on) if {
  is_object(on)
  is_object(on.push)
  branches := object.get(on.push, "branches", [])
  some branch in branches
  branch_may_be_main(branch)
}

branch_may_be_main(branch) if branch == "main"

branch_may_be_main(branch) if contains(branch, "*")

root_workflows contains path if {
  some path, parsed in parsed_by_path
  push_reaches_main(triggers(parsed))
}

# -- Local reusable-workflow calls ---------------------------------------------

local_prefix := "./.github/workflows/"

jobs_of(parsed) := jobs if {
  jobs := object.get(parsed, "jobs", {})
  is_object(jobs)
}

jobs_of(parsed) := {} if not is_object(object.get(parsed, "jobs", {}))

callee_path(job) := trim_prefix(job.uses, "./") if {
  is_object(job)
  is_string(object.get(job, "uses", null))
  startswith(job.uses, local_prefix)
}

call_edges[path] := callees if {
  some path, parsed in parsed_by_path
  callees := {callee |
    some job in jobs_of(parsed)
    callee := callee_path(job)
  }
}

reached_paths := graph.reachable(call_edges, root_workflows)

# -- Reading a job ---------------------------------------------------------------

texts(value) := {text |
  walk(value, [_, text])
  is_string(text)
}

joined(value) := concat(" ", sort(texts(value)))

runner_text(job) := joined(object.get(job, "runs-on", ""))

# A callee job runs on the label its caller passes in `with`.
caller_runner_text(path) := concat(" ", sort({text |
  some caller_path in reached_paths
  some job in jobs_of(parsed_by_path[caller_path])
  callee_path(job) == path
  some text in texts(object.get(object.get(job, "with", {}), "runner", ""))
}))

names_inputs(job) if contains(runner_text(job), "inputs.")

names_matrix(job) if contains(runner_text(job), "matrix.")

effective_runner_text(path, job) := text if {
  not callee_path(job)
  names_inputs(job)
  text := sprintf("%s %s", [runner_text(job), caller_runner_text(path)])
}

effective_runner_text(path, job) := text if {
  not callee_path(job)
  not names_inputs(job)
  names_matrix(job)
  text := sprintf("%s %s", [runner_text(job), joined(object.get(job, "strategy", {}))])
}

effective_runner_text(_, job) := runner_text(job) if {
  not callee_path(job)
  not names_inputs(job)
  not names_matrix(job)
}

# A caller job has no runs-on of its own; its label travels in `with`.
call_runner_text(job) := joined(object.get(object.get(job, "with", {}), "runner", ""))

effective_runner_text(_, job) := call_runner_text(job) if {
  callee_path(job)
  not contains(call_runner_text(job), "matrix.")
}

effective_runner_text(_, job) := text if {
  callee_path(job)
  contains(call_runner_text(job), "matrix.")
  text := sprintf("%s %s", [call_runner_text(job), joined(object.get(job, "strategy", {}))])
}

on_ubicloud(path, job) if contains(effective_runner_text(path, job), "ubicloud")

# `github.event_name == 'push' && 'ubuntu-latest' || 'ubicloud-...'` sends the
# push to GitHub.
hosted_on_push(path, job) if {
  regex.match(
    `github\.event_name\s*==\s*'push'\s*&&\s*'(ubuntu|windows|macos)[^']*'`,
    effective_runner_text(path, job),
  )
}

# The mirror shape: Ubicloud for pull requests, GitHub for everything else.
hosted_on_push(path, job) if {
  regex.match(
    `github\.event_name\s*==\s*'pull_request'\s*&&\s*'ubicloud[^']*'\s*\|\|\s*'(ubuntu|windows|macos)[^']*'`,
    effective_runner_text(path, job),
  )
}

# A job guarded to skip a push never runs on main.
skips_push(job) if {
  condition := object.get(job, "if", "")
  is_string(condition)
  regex.match(`github\.event_name\s*==\s*'pull_request'`, condition)
  not contains(condition, "||")
}

skips_push(job) if {
  condition := object.get(job, "if", "")
  is_string(condition)
  regex.match(`github\.event_name\s*!=\s*'push'`, condition)
  not contains(condition, "||")
}

unreadable_runner(path, job) if {
  text := effective_runner_text(path, job)
  not contains(text, "ubicloud")
  some marker in ["needs.", "fromJSON", "vars.", "env."]
  contains(text, marker)
}

# -- Cache writers -------------------------------------------------------------

# The shared actions that compile on Ubicloud through its cache proxy, or save
# the ratchet baseline the pull-request lane restores, fill that cache too.
cache_markers := [
  "ubicloud/cache",
  "export-ubicloud-cache-credentials",
  "actions/cache",
  ".github/actions/setup-rust",
  ".github/actions/generate-coverage",
  ".github/actions/publish-coverage-baseline",
]

writes_cache(value) if {
  some text in texts(value)
  some marker in cache_markers
  contains(text, marker)
}

writes_cache(value) if {
  walk(value, [_, node])
  is_object(node)
  node["cache-provider"] == "external"
}

writes_cache(value) if {
  walk(value, [_, node])
  is_object(node)
  "expect-cache" in object.keys(node)
}

job_writes_cache(path, job) if writes_cache(job)

job_writes_cache(path, job) if {
  callee := callee_path(job)
  writes_cache(parsed_by_path[callee])
}

# -- Exemptions ----------------------------------------------------------------

exemptions := object.get(data.parameters, "exemptions", [])

exempt(path, job_name) if {
  some entry in exemptions
  entry.repository == object.get(object.get(input, "repository", {}), "name", null)
  trim_space(object.get(entry, "reason", "")) != ""
  sprintf("%s/%s", [workflows_dir, entry.workflow]) == path
  entry.job == job_name
}

# -- Verdicts ------------------------------------------------------------------

deny contains finding("indeterminate", workflows_dir, msg) if {
  not envelope_ok
  msg := "policy input is not a policy-input/main-owned-codescene-coverage envelope at schema version 1"
}

deny contains finding("indeterminate", path, msg) if {
  envelope_ok
  some workflow in workflows
  is_object(workflow)
  reason := object.get(workflow, "error", null)
  reason != null
  path := object.get(workflow, "path", workflows_dir)
  msg := sprintf("workflow could not be read: %s", [reason])
}

# A callee reached only through a caller is judged from the caller's label, and
# its own `inputs.runner` is not a runner choice.
judged_directly(path, job) if {
  not names_inputs(job)
}

judged_directly(path, job) if {
  names_inputs(job)
  path in root_workflows
}

deny contains finding("noncompliant", path, msg) if {
  envelope_ok
  some path in reached_paths
  some job_name, job in jobs_of(parsed_by_path[path])
  is_object(job)
  judged_directly(path, job)
  not skips_push(job)
  on_ubicloud(path, job)
  not hosted_on_push(path, job)
  not job_writes_cache(path, job)
  not exempt(path, job_name)
  msg := sprintf(
    "job %s runs on Ubicloud on a push to main and fills no Ubicloud cache; choose a GitHub-hosted runner on push, for example `github.event_name == 'push' && 'ubuntu-latest' || '<ubicloud label>'`, or name an exemption with a reason",
    [job_name],
  )
}

deny contains finding("indeterminate", path, msg) if {
  envelope_ok
  some path in reached_paths
  some job_name, job in jobs_of(parsed_by_path[path])
  is_object(job)
  not skips_push(job)
  unreadable_runner(path, job)
  not exempt(path, job_name)
  msg := sprintf("job %s selects its runner from an expression this audit cannot read", [job_name])
}
