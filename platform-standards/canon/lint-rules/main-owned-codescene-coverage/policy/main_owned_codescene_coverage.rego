# CV-005: Keep CodeScene coverage publication on main.
#
# The Python envelope has already decoded each workflow document. This policy
# recognizes literal direct `cs-coverage` commands in shell scripts, including
# simple environment prefixes, but it does not interpret shell expressions,
# and it cannot read the steps a job delegates to a reusable workflow. Facts
# that cannot establish the required topology are indeterminate rather than a
# clean result, and the indeterminacy is reported as narrowly as the evidence
# allows: one job where a job is delegated, one file where a file cannot be
# decoded.
package canon.lint_rules.main_owned_codescene_coverage

import rego.v1

finding(verdict, path, message) := {
  "rule_id": "CV-005",
  "severity": "error",
  "verdict": verdict,
  "path": path,
  "line": 0,
  "msg": message,
}

raw_workflows := object.get(input, "workflows", [])

# A workflow that tests the CodeScene actions themselves may invoke them from a
# pull-request or dispatch workflow. An exemption is a reviewed record naming
# the repository, the exact workflow, the reason and the event that sends it
# back for review; a blank field is not a record and suppresses nothing. It
# covers only the two clauses that keep CodeScene calls off pull-request CI
# and in a main-only workflow: token placement, the installer digest and the
# rest stay audited.
default exemptions := []

exemptions := data.parameters.exemptions

default repository_name := null

repository_name := name if {
  is_object(input.repository)
  name := object.get(input.repository, "name", null)
}

repository_identity_usable if {
  is_string(repository_name)
  trim_space(repository_name) != ""
}

is_exempt(path) if {
  repository_identity_usable
  some exemption in exemptions
  is_object(exemption)
  repository := object.get(exemption, "repository", null)
  is_string(repository)
  repository == repository_name
  exempted_path := object.get(exemption, "path", null)
  is_string(exempted_path)
  exempted_path == path
  rationale := object.get(exemption, "rationale", null)
  is_string(rationale)
  trim_space(rationale) != ""
  review_trigger := object.get(exemption, "review_trigger", null)
  is_string(review_trigger)
  trim_space(review_trigger) != ""
}

# A job that calls a workflow of the same repository (`uses:
# ./.github/workflows/<file>`) hides that workflow's jobs behind one name. The
# envelope already holds every workflow of the checkout, so such a call is
# resolved by reading the callee's jobs as the caller's own, under the
# caller's triggers: a `workflow_call` document has none of its own. The
# expansion runs three levels deep. A call that is still unresolved after
# that, because the file is absent, the target is another repository, or the
# chain loops or runs deeper, stays a reusable job and is reported by name.
local_workflow_prefix := "./.github/workflows/"

local_call_path(job) := path if {
  is_object(job)
  uses := object.get(job, "uses", null)
  is_string(uses)
  startswith(uses, local_workflow_prefix)
  not contains(uses, "@")
  path := trim_prefix(uses, "./")
}

callee_jobs(pool, path, caller) := jobs if {
  some candidate in pool
  is_object(candidate)
  object.get(candidate, "path", null) == path
  # Carry evidence across every hop without overwriting the called job's env.
  context := {
    "parent": object.get(caller, "_call_context", {}),
    "secrets": object.get(caller, "secrets", {}),
    "env": object.get(workflow_parsed(candidate), "env", {}),
  }
  jobs := {name: object.union(job, {"_call_context": context}) |
    some name, job in workflow_jobs(candidate)
    is_object(job)
  }
  count(jobs) == count(workflow_jobs(candidate))
  count(jobs) > 0
}

resolved_calls(workflow, pool) := {name: jobs |
  caller_jobs := workflow_jobs(workflow)
  some name, job in caller_jobs
  path := local_call_path(job)
  jobs := callee_jobs(pool, path, job)
}

expand_workflow(workflow, pool) := workflow if {
  not is_object(workflow)
}

expand_workflow(workflow, pool) := workflow if {
  is_object(workflow)
  count(resolved_calls(workflow, pool)) == 0
}

expand_workflow(workflow, pool) := expanded if {
  is_object(workflow)
  calls := resolved_calls(workflow, pool)
  count(calls) > 0
  kept := {name: job |
    some name, job in workflow_jobs(workflow)
    not calls[name]
  }
  inlined := {sprintf("%s/%s", [call_name, inner_name]): inner_job |
    some call_name, inner_jobs in calls
    some inner_name, inner_job in inner_jobs
  }
  # `object.union` merges deeply, so the old `jobs` must be removed first or
  # the resolved call would survive beside its own expansion.
  parsed := object.union(
    object.remove(workflow_parsed(workflow), ["jobs"]),
    {"jobs": object.union(kept, inlined)},
  )
  expanded := object.union(object.remove(workflow, ["parsed"]), {"parsed": parsed})
}

expand_all(pool) := [expand_workflow(workflow, raw_workflows) | some workflow in pool]

workflows_level_one := expand_all(raw_workflows) if is_array(raw_workflows)

workflows_level_two := expand_all(workflows_level_one) if is_array(raw_workflows)

called_paths := {path |
  some workflow in raw_workflows
  some _, job in workflow_jobs(workflow)
  path := local_call_path(job)
}

call_only(workflow) if workflow_on(workflow) == "workflow_call"

call_only(workflow) if workflow_on(workflow) == ["workflow_call"]

call_only(workflow) if object.keys(workflow_on(workflow)) == {"workflow_call"}

inlined_only(workflow) if {
  workflow_path(workflow) in called_paths
  call_only(workflow)
}

workflows := [workflow |
  some workflow in expand_all(workflows_level_two)
  not inlined_only(workflow)
] if is_array(raw_workflows)

workflows := raw_workflows if not is_array(raw_workflows)

envelope_ok if {
  input.schema_version == 1
  input.kind == "policy-input/main-owned-codescene-coverage"
  is_array(workflows)
}

workflow_path(workflow) := path if {
  is_object(workflow)
  path := object.get(workflow, "path", ".github/workflows")
}

workflow_path(workflow) := ".github/workflows" if {
  not is_object(workflow)
}

workflow_parsed(workflow) := parsed if {
  is_object(workflow)
  parsed := object.get(workflow, "parsed", null)
  is_object(parsed)
}

# GitHub spells the trigger key `on`. A YAML 1.1 loader resolves that
# unquoted key to the boolean `True`, which JSON renders as the key "true",
# so a reader that knows only the string key finds no triggers at all and
# every trigger-derived clause below passes over an empty set. Read both.
workflow_trigger_key(workflow) := "on" if {
  parsed := workflow_parsed(workflow)
  "on" in object.keys(parsed)
}

workflow_trigger_key(workflow) := "true" if {
  parsed := workflow_parsed(workflow)
  not "on" in object.keys(parsed)
  "true" in object.keys(parsed)
}

workflow_on(workflow) := on if {
  parsed := workflow_parsed(workflow)
  key := workflow_trigger_key(workflow)
  on := parsed[key]
}

workflow_jobs(workflow) := jobs if {
  parsed := workflow_parsed(workflow)
  jobs := object.get(parsed, "jobs", null)
  is_object(jobs)
}

has_pr_trigger(workflow) if {
  on := workflow_on(workflow)
  is_string(on)
  on == "pull_request"
}

has_pr_trigger(workflow) if {
  on := workflow_on(workflow)
  is_array(on)
  "pull_request" in on
}

has_pr_trigger(workflow) if {
  on := workflow_on(workflow)
  is_object(on)
  "pull_request" in object.keys(on)
}

main_trigger_events(events) if events == {"push"}

main_trigger_events(events) if events == {"push", "workflow_dispatch"}

main_only_trigger(workflow) if {
  on := workflow_on(workflow)
  is_object(on)
  main_trigger_events(object.keys(on))
  push := on.push
  is_object(push)
  branches := object.get(push, "branches", null)
  is_array(branches)
  count(branches) == 1
  branches[0] == "main"
}

unsupported_workflow(workflow) if {
  not is_object(workflow)
}

unsupported_workflow(workflow) if {
  is_object(workflow)
  object.get(workflow, "error", null) != null
}

unsupported_workflow(workflow) if {
  is_object(workflow)
  object.get(workflow, "error", null) == null
  not is_object(object.get(workflow, "parsed", null))
}

unsupported_workflow(workflow) if {
  workflow_parsed(workflow)
  not workflow_trigger_key(workflow)
}

unsupported_workflow(workflow) if {
  workflow_on(workflow)
  not has_pr_trigger(workflow)
  not main_only_trigger(workflow)
  on := workflow_on(workflow)
  not is_string(on)
  not is_array(on)
  not is_object(on)
}

unsupported_workflow(workflow) if {
  parsed := workflow_parsed(workflow)
  "jobs" in object.keys(parsed)
  not is_object(parsed.jobs)
}

unsupported_workflow(workflow) if {
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job := jobs[name]
  not is_object(job)
}

unsupported_workflow(workflow) if {
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job := jobs[name]
  is_object(job)
  "steps" in object.keys(job)
  not is_array(job.steps)
}

unsupported_workflow(workflow) if {
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job := jobs[name]
  is_object(job)
  is_array(object.get(job, "steps", null))
  some step in job.steps
  not is_object(step)
}

unsupported_workflow(workflow) if {
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job := jobs[name]
  is_object(job)
  is_array(object.get(job, "steps", null))
  some step in job.steps
  is_object(step)
  "uses" in object.keys(step)
  not is_string(step.uses)
}

unsupported_workflow(workflow) if {
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job := jobs[name]
  is_object(job)
  is_array(object.get(job, "steps", null))
  some step in job.steps
  is_object(step)
  "with" in object.keys(step)
  not is_object(step["with"])
}

# An unreadable workflow is only relevant when it could own coverage: a
# pull-request or main-only trigger, or decoded CodeScene or coverage facts.
# Scheduled support workflows such as Dependabot automation cannot affect this
# contract and are deliberately left outside the fail-closed boundary.
unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  has_pr_trigger(workflow)
}

unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  main_only_trigger(workflow)
}

unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  has_coverage_step(workflow)
}

unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  has_codescene_step(workflow)
}

unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  workflow_exposes_token(workflow)
}

# A malformed or triggerless document cannot be classified safely, unlike a
# well-formed workflow this contract does not reach, so it remains
# indeterminate.
unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  not is_object(workflow)
}

unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  is_object(workflow)
  object.get(workflow, "error", null) != null
}

unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  is_object(workflow)
  object.get(workflow, "error", null) == null
  not is_object(object.get(workflow, "parsed", null))
}

unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  workflow_parsed(workflow)
  not workflow_trigger_key(workflow)
}

unsupported_coverage_candidate(workflow) if {
  unsupported_workflow(workflow)
  workflow_on(workflow)
  not has_pr_trigger(workflow)
  not main_only_trigger(workflow)
  on := workflow_on(workflow)
  not is_string(on)
  not is_array(on)
  not is_object(on)
}

# A reusable job delegates its steps to another workflow, which a local audit
# cannot read. That hides one job, not the document: the workflow's other jobs
# stay readable and are evaluated. The delegated job is reported on its own so
# an operator knows exactly what was not seen.
reusable_jobs(workflow) := {name |
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job := jobs[name]
  is_object(job)
  "uses" in object.keys(job)
}

coverage_relevant_workflow(workflow) if has_pr_trigger(workflow)

coverage_relevant_workflow(workflow) if main_only_trigger(workflow)

coverage_relevant_workflow(workflow) if has_coverage_step(workflow)

coverage_relevant_workflow(workflow) if has_codescene_step(workflow)

coverage_relevant_workflow(workflow) if workflow_exposes_token(workflow)

workflow_steps(workflow) := {step |
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job := jobs[name]
  is_object(job)
  is_array(object.get(job, "steps", null))
  step := job.steps[_]
  is_object(step)
}

step_uses(step, action) if {
  uses := object.get(step, "uses", "")
  is_string(uses)
  contains(lower(uses), action)
}

shell_assignment_prefix := `[A-Za-z_][A-Za-z0-9_]*=("[^"\r\n]*"|'[^'\r\n]*'|[^[:space:];|&()<>"'\\]*)[[:space:]]+`

codescene_cli_prefix := sprintf(
  `(?:%s)*(?:env[[:space:]]+)?(?:%s)*`,
  [shell_assignment_prefix, shell_assignment_prefix],
)

codescene_cli_command_pattern := sprintf(
  `(?m)(^|[\r\n;&|()])[[:space:]]*%scs-coverage[[:space:]]+(check|upload)([[:space:]]|$)`,
  [codescene_cli_prefix],
)

is_codescene_cli_step(step) if {
  run := object.get(step, "run", "")
  is_string(run)
  regex.match(codescene_cli_command_pattern, run)
}

is_codescene_step(step) if {
  step_uses(step, "codescene")
  not installs_cli_only(step)
}

is_codescene_step(step) if is_codescene_cli_step(step)

is_coverage_step(step) if step_uses(step, "generate-coverage")

default_rust_baseline := ".coverage-baseline.rust"

default_python_baseline := ".coverage-baseline.python"

# Omitted inputs have the shared action's defaults, so compare the effective
# pair rather than whether either workflow spells both paths explicitly.
coverage_identity(step) := {
  "rust": object.get(inputs, "baseline-rust-file", default_rust_baseline),
  "python": object.get(inputs, "baseline-python-file", default_python_baseline),
} if {
  inputs := object.get(step, "with", {})
  is_object(inputs)
}

has_coverage_step(workflow) if {
  some step in workflow_steps(workflow)
  is_coverage_step(step)
}

has_ratcheting_coverage(workflow) if {
  some step in workflow_steps(workflow)
  is_coverage_step(step)
  ratcheting_coverage_step(step)
}

has_ratcheting_coverage(workflow) if {
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job_has_ratcheting_coverage(jobs[name])
}

# A step whose ratchet is on, or switched by the matrix, carries a baseline.
ratchet_candidate_step(step, _) if ratcheting_coverage_step(step)

ratchet_candidate_step(step, job) if {
  key := matrix_ratchet_key(step)
  some leg in matrix_legs(job)
  is_object(leg)
  object.get(leg, key, null) in {true, "true"}
}

baseline_steps(workflow) := {step |
  some _, job in workflow_jobs(workflow)
  some step in job.steps
  is_coverage_step(step)
  ratchet_candidate_step(step, job)
}

# A step whose `if` is the literal false, or the expression `${{ false }}`,
# never runs, so its ratchet is not one.
step_never_runs(step) if falsey(object.get(step, "if", null))

step_never_runs(step) if {
  condition := object.get(step, "if", null)
  is_string(condition)
  regex.match(`^\s*\$\{\{\s*false\s*\}\}\s*$`, lower(condition))
}

ratcheting_coverage_step(step) if {
  not step_never_runs(step)
  inputs := object.get(step, "with", {})
  value := object.get(inputs, "with-ratchet", null)
  value == true
}

ratcheting_coverage_step(step) if {
  not step_never_runs(step)
  inputs := object.get(step, "with", {})
  object.get(inputs, "with-ratchet", null) == "true"
}

# The shared action keeps one baseline per job, so a job with several coverage
# steps ratchets on one of them. A pull-request job that generates coverage
# without any ratcheting step lacks the ratchet; its sibling steps need none.
job_has_coverage_step(job) if {
  is_object(job)
  steps := object.get(job, "steps", null)
  is_array(steps)
  some step in steps
  is_object(step)
  is_coverage_step(step)
}

has_unratcheted_coverage(workflow) if {
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job_has_coverage_step(jobs[name])
  not job_has_ratcheting_coverage(jobs[name])
  not job_ratchet_unresolved(jobs[name])
}

# A ratchet whose step is skipped on every leg never runs, so a coverage step
# that does run beside it goes unratcheted.
has_unratcheted_coverage(workflow) if {
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job := jobs[name]
  every_leg_skipped(job)
  some step in job.steps
  is_coverage_step(step)
  some leg in matrix_legs(job)
  not step_skips_leg(step, leg)
}

# A ratchet is proven, absent or unresolved. It is unresolved when the matrix
# switches it and the matrix cannot be expanded here (an axis, an `exclude` or
# an expression). Such a job is reported as indeterminate, and nothing may be
# concluded from the ratchet being missing.
unresolved_ratchet_step(step, job) if {
  is_coverage_step(step)
  matrix_ratchet_key(step)
  not matrix_legs(job)
}

job_ratchet_unresolved(job) if {
  not job_has_ratcheting_coverage(job)
  some step in job.steps
  unresolved_ratchet_step(step, job)
}

# A proven step in the same job vouches only for its own baseline. An
# unresolved step writing another one leaves that baseline unproven.
job_has_unproven_baseline(job) if {
  some step in job.steps
  unresolved_ratchet_step(step, job)
  not coverage_identity(step) in proven_identities(job)
}

proven_identities(job) := {coverage_identity(step) |
  some step in job.steps
  is_coverage_step(step)
  ratchet_candidate_step(step, job)
}

has_codescene_step(workflow) if {
  some step in workflow_steps(workflow)
  is_codescene_step(step)
}

codescene_cli_upload_pattern := sprintf(
  `(?m)(^|[\r\n;&|()])[[:space:]]*%scs-coverage[[:space:]]+upload([[:space:]]|$)`,
  [codescene_cli_prefix],
)

is_codescene_action_step(step) if step_uses(step, "codescene")

# The uploader defaults `mode` to "upload", so a step that omits the input
# does upload. Reading the effective value rather than the spelling keeps the
# rule from reporting correct wiring as broken, which would only teach people
# to edit a working workflow to satisfy the audit.
codescene_action_mode(step) := mode if {
  inputs := object.get(step, "with", {})
  is_object(inputs)
  mode := object.get(inputs, "mode", "upload")
}

# The uploader's `install` mode fetches the command-line tool and stops: it
# publishes nothing and needs no token. A token handed to such a step is still
# caught, by the token clause.
installs_cli_only(step) if {
  step_uses(step, "upload-codescene-coverage")
  codescene_action_mode(step) == "install"
}

is_upload_step(step) if {
  is_codescene_action_step(step)
  codescene_action_mode(step) == "upload"
}

is_upload_step(step) if {
  run := object.get(step, "run", "")
  is_string(run)
  regex.match(codescene_cli_upload_pattern, run)
}

has_explicit_upload(workflow) if {
  some step in workflow_steps(workflow)
  is_upload_step(step)
}

has_token_reference(value) if {
  some _, descendant in walk(value)
  is_string(descendant)
  # GitHub reads secret names without regard to case.
  contains(upper(descendant), "CS_ACCESS_TOKEN")
}

has_token(environment) if {
  is_object(environment)
  "CS_ACCESS_TOKEN" in object.keys(environment)
}

has_token(environment) if {
  is_object(environment)
  some key in object.keys(environment)
  has_token_reference(environment[key])
}

has_token_input(inputs) if {
  is_object(inputs)
  some key in object.keys(inputs)
  has_token_reference(inputs[key])
}

workflow_exposes_token(workflow) if {
  some _, job in workflow_jobs(workflow)
  has_token_reference(job._call_context)
}

workflow_exposes_token(workflow) if {
  parsed := workflow_parsed(workflow)
  has_token(object.get(parsed, "env", {}))
}

workflow_exposes_token(workflow) if {
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job := jobs[name]
  is_object(job)
  has_token(object.get(job, "env", {}))
}

workflow_exposes_token(workflow) if {
  some step in workflow_steps(workflow)
  has_token(object.get(step, "env", {}))
}

workflow_exposes_token(workflow) if {
  some step in workflow_steps(workflow)
  inputs := object.get(step, "with", {})
  has_token_input(inputs)
}

# A `run` body naming the token puts the secret in a shell process that code
# a pull request controls can read, so it counts as receiving the token.
workflow_exposes_token(workflow) if {
  some step in workflow_steps(workflow)
  run := object.get(step, "run", null)
  is_string(run)
  has_token_reference(run)
}

workflow_exposes_token(workflow) if {
  some step in workflow_steps(workflow)
  is_codescene_action_step(step)
  inputs := object.get(step, "with", {})
  is_object(inputs)
  "access-token" in object.keys(inputs)
}

main_coverage_publisher(workflow) if {
  main_only_trigger(workflow)
  has_ratcheting_coverage(workflow)
  has_explicit_upload(workflow)
}

qualifying_main_coverage_publisher(workflow) if {
  main_coverage_publisher(workflow)
  not unsupported_workflow(workflow)
}

coverage_identity_published(step) if {
  some workflow in workflows
  qualifying_main_coverage_publisher(workflow)
  some publisher_step in baseline_steps(workflow)
  coverage_identity(publisher_step) == coverage_identity(step)
}

has_unmatched_pr_coverage_identity(workflow) if {
  some step in baseline_steps(workflow)
  not coverage_identity_published(step)
  not coverage_identity_possibly_published(step)
}

# Any main-only uploader counts, proven publisher or not: its unresolved
# ratchet may be the one that writes this baseline.
coverage_identity_possibly_published(step) if {
  some workflow in workflows
  main_only_trigger(workflow)
  not unsupported_workflow(workflow)
  has_explicit_upload(workflow)
  some _, job in workflow_jobs(workflow)
  some publisher_step in job.steps
  unresolved_ratchet_step(publisher_step, job)
  coverage_identity(publisher_step) == coverage_identity(step)
}

main_coverage_publisher_exists if {
  some workflow in workflows
  main_coverage_publisher(workflow)
}

# A main-only uploader whose ratchet is unresolved may be the publisher.
main_coverage_publisher_unresolved if {
  some workflow in workflows
  main_only_trigger(workflow)
  has_explicit_upload(workflow)
  some _, job in workflow_jobs(workflow)
  job_ratchet_unresolved(job)
}

# A trunk job with an unresolved ratchet may cover a platform it may run on:
# one its runner names, or any where the runner is unknown.
trunk_ratchet_unresolved(platform) if {
  some workflow in workflows
  trunk_ratchet_workflow(workflow)
  some _, job in workflow_jobs(workflow)
  job_ratchet_unresolved(job)
  job_may_run_on(job, platform)
}

job_may_run_on(job, _) if not job_platforms(job)

job_may_run_on(job, platform) if platform in job_platforms(job)

# --------------------------------------------------------------------------
# Clause 1: a pull-request coverage step keeps its report local.
#
# `generate-coverage` defaults `publish-artefact` to "true", so a lane that
# omits the input uploads the report as a workflow artefact. The clause is
# about the effective value, not about whether the caller spelt the input.
# --------------------------------------------------------------------------

falsey(value) if value == false

falsey(value) if {
  is_string(value)
  lower(value) == "false"
}

local_artefact_step(step) if {
  inputs := object.get(step, "with", {})
  is_object(inputs)
  falsey(object.get(inputs, "publish-artefact", true))
}

has_publishing_coverage(workflow) if {
  some step in workflow_steps(workflow)
  is_coverage_step(step)
  not local_artefact_step(step)
}

# --------------------------------------------------------------------------
# Clause 2: the single main publisher is serialized, and the token is named
# only in the credential-check step and the upload's access-token input.
# --------------------------------------------------------------------------

# The credential-check step is one of the two places that may name the token.
# GitHub evaluates a comparison of the secret with the empty string before the
# shell starts, so only `true` or `false` enters the process, wherever in the
# script it is written. Any other expression naming the token puts the value
# in the script, and so does a POSIX, PowerShell or cmd expansion of it. The
# step carries no `if:` and no `env`.
token_comparison := `(?i)\$\{\{\s*secrets\.cs_access_token\s*(!=|==)\s*''\s*\}\}`

# The scan does not try to find where an expression ends, since a quoted `}}`
# can hide that: a name anywhere after another `${{` is refused.
token_interpolation := `(?is)\$\{\{.*cs_access_token|\$\{?(?:env:)?cs_access_token|[%!]cs_access_token[%!:]`

token_secret_input := "${{ secrets.CS_ACCESS_TOKEN }}"

token_check_step(step) if {
  is_object(step)
  step_id := object.get(step, "id", "")
  is_string(step_id)
  regex.match(`^[A-Za-z_][A-Za-z0-9_-]*$`, step_id)
  not "if" in object.keys(step)
  not "env" in object.keys(step)
  run := object.get(step, "run", null)
  is_string(run)
  regex.match(token_comparison, run)
  not regex.match(token_interpolation, regex.replace(run, token_comparison, "compared"))
}

passes_token_secret(step) if {
  inputs := object.get(step, "with", {})
  is_object(inputs)
  value := object.get(inputs, "access-token", "")
  is_string(value)
  regex.replace(value, `(?i)cs_access_token`, "CS_ACCESS_TOKEN") == token_secret_input
}

# Clause 5: an uploader names the token only in two kinds of place, the check
# step's command and the `access-token` input of a CodeScene action step
# whose value is exactly the secret (any mode). A `run` body
# interpolating it puts the secret in a shell process that checked-out code
# can read, an `env` binding at any level reaches every step beneath it, and
# another action's input hands it across a boundary nobody approved. Every
# key and scalar of the document is read, case-folded, since expression
# contexts are case-insensitive.
names_token(value) if {
  is_string(value)
  contains(lower(value), "cs_access_token")
}

names_token_at(_, value) if names_token(value)

names_token_at(path, _) if {
  count(path) > 0
  names_token(path[count(path) - 1])
}

sanctioned_token_path(workflow, ["jobs", job_name, "steps", index, "run"]) if {
  token_check_step(workflow_jobs(workflow)[job_name].steps[index])
}

sanctioned_token_path(workflow, ["jobs", job_name, "steps", index, "with", "access-token"]) if {
  step := workflow_jobs(workflow)[job_name].steps[index]
  is_codescene_action_step(step)
  passes_token_secret(step)
}

stray_token_paths(workflow) := {concat(".", [sprintf("%v", [part]) | some part in path]) |
  walk(workflow_parsed(workflow), [path, value])
  names_token_at(path, value)
  not sanctioned_token_path(workflow, path)
}

workflow_concurrency(workflow) := value if {
  parsed := workflow_parsed(workflow)
  value := object.get(parsed, "concurrency", null)
}

has_concurrency_block(workflow) if {
  is_object(workflow_concurrency(workflow))
}

has_concurrency_block(workflow) if {
  value := workflow_concurrency(workflow)
  is_string(value)
  trim_space(value) != ""
}

# A cancelled publisher abandons both its upload and the ratchet baseline it
# was writing; a queued one publishes later and the later push's baseline
# wins. Only an absent or literally false `cancel-in-progress` queues: an
# expression may evaluate true on the very push it matters for.
publisher_cancels_in_progress(workflow) if {
  value := workflow_concurrency(workflow)
  is_object(value)
  "cancel-in-progress" in object.keys(value)
  not falsey(value["cancel-in-progress"])
}

publisher_paths := {path |
  some workflow in workflows
  main_coverage_publisher(workflow)
  path := workflow_path(workflow)
}

# --------------------------------------------------------------------------
# Clause 3: the removed installer digest is gone from every workflow.
# --------------------------------------------------------------------------

codescene_installer_script := "install-cs-coverage-tool.sh"

passes_installer_checksum(workflow) if {
  some step in workflow_steps(workflow)
  inputs := object.get(step, "with", {})
  is_object(inputs)
  "installer-checksum" in object.keys(inputs)
}

# Narrow by construction: a step that both fetches the CodeScene installer
# script and computes a digest of it. Recognizing less is a loud failure on
# the next adoption; recognizing more is a silent one nobody would chase.
refreshes_installer_digest(workflow) if {
  some step in workflow_steps(workflow)
  run := object.get(step, "run", "")
  is_string(run)
  contains(run, codescene_installer_script)
  contains(lower(run), "sha256")
}

# --------------------------------------------------------------------------
# A delegated job is reported by name, on the workflows where coverage could
# live. A scheduled support workflow that calls a shared automation workflow
# cannot affect this contract and is left alone.
# --------------------------------------------------------------------------

deny contains f if {
  envelope_ok
  some workflow in workflows
  not unsupported_workflow(workflow)
  coverage_relevant_workflow(workflow)
  some name in reusable_jobs(workflow)
  f := finding("indeterminate", workflow_path(workflow), sprintf("job %v delegates to a reusable workflow this audit cannot read", [name]))
}

# Clause 4: a platform that ratchets on pull requests ratchets on the trunk.
#
# `generate-coverage` keys the ratchet baseline by `runner.os` and saves it
# only on a push to main, so a Windows or macOS pull-request ratchet whose
# platform never runs on the trunk compares against an empty baseline
# forever.
# --------------------------------------------------------------------------

runner_labels(job) := [label |
  runs_on := object.get(job, "runs-on", null)
  is_string(runs_on)
  label := runs_on
]

runner_labels(job) := labels if {
  runs_on := object.get(job, "runs-on", null)
  is_array(runs_on)
  count(runs_on) > 0
  every entry in runs_on {
    is_string(entry)
  }
  labels := runs_on
}

label_platform(text) := "Windows" if {
  contains(text, "windows")
}

label_platform(text) := "macOS" if {
  not contains(text, "windows")
  contains(text, "macos")
}

label_platform(text) := "Linux" if {
  not contains(text, "windows")
  not contains(text, "macos")
  some marker in ["ubuntu", "ubicloud", "linux"]
  contains(text, marker)
}

runner_is_expression(job) if {
  some label in runner_labels(job)
  contains(label, "${{")
}

# A label list is a conjunction: the runner must carry every label, so the
# joined text is one runner's description and is classified once.
job_platform(job) := platform if {
  not runner_is_expression(job)
  labels := runner_labels(job)
  count(labels) > 0
  platform := label_platform(lower(concat(" ", labels)))
}

# A label written as an expression is a choice between the literals it can
# select, most often a fork fallback between two Linux labels. It is
# classified only when every literal it could select classifies, and all of
# them agree; that concludes nothing the document does not already say. A
# mixed expression, or one naming a label this rule does not recognize, stays
# indeterminate rather than being guessed.
#
# Only a literal in value position can be selected: one that directly follows
# `&&`, `||` or the opening `${{`. A literal beside a comparison or inside a
# call (`github.actor == 'dependabot[bot]'`) is an operand, not a runner.
expression_literals(text) := {literal |
  some match in regex.find_n(`(?:&&|\|\||\$\{\{)\s*'[^']*'`, text, -1)
  some raw in regex.find_n(`'[^']*'`, match, 1)
  literal := lower(trim(raw, "'"))
}

# A `matrix.<key>` reference in value position names the runner each matrix
# leg sets. When the job's ratchet is switched by the matrix, only the legs
# that ratchet decide the platform that must also run on the trunk. A leg's
# value may itself be an expression, read the same way.
matrix_legs(job) := legs if {
  strategy := object.get(job, "strategy", {})
  is_object(strategy)
  matrix := object.get(strategy, "matrix", {})
  is_object(matrix)
  # Only a matrix made of `include` entries is read; an axis or an `exclude`
  # would need GitHub's full expansion and override rules, so it is left
  # unresolved rather than guessed.
  every key in object.keys(matrix) {
    key == "include"
  }
  legs := object.get(matrix, "include", [])
  is_array(legs)
}

ratchet_switch_keys(job) := {key |
  some step in object.get(job, "steps", [])
  is_object(step)
  is_coverage_step(step)
  key := matrix_ratchet_key(step)
}

job_has_literal_ratchet(job) if {
  some step in object.get(job, "steps", [])
  is_object(step)
  is_coverage_step(step)
  ratcheting_coverage_step(step)
}

# A leg ratchets when a coverage step that runs on it does: an unconditional
# ratchet covers every such leg; a switched one covers the legs that set its
# key true.
platform_legs(job) := [leg |
  some leg in matrix_legs(job)
  is_object(leg)
  leg_ratchets(job, leg)
]

leg_ratchets(job, leg) if {
  some step in object.get(job, "steps", [])
  is_object(step)
  is_coverage_step(step)
  step_ratchets_leg(step, leg)
  not step_skips_leg(step, leg)
}

leg_ratchets(job, _) if {
  not job_has_literal_ratchet(job)
  count(ratchet_switch_keys(job)) == 0
}

step_ratchets_leg(step, _) if ratcheting_coverage_step(step)

step_ratchets_leg(step, leg) if {
  key := matrix_ratchet_key(step)
  object.get(leg, key, null) in {true, "true"}
}

# A step skips a leg only where its `if` proves it: a plain `&&` conjunction
# with a term comparing a matrix key, which the leg sets to a boolean, to the
# other boolean. An `||`, a parenthesis or a key the leg leaves unset (GitHub
# coerces null) proves nothing, so the step is taken to run.
step_skips_leg(step, leg) if {
  some term in conjuncts(object.get(step, "if", null))
  parts := regex.find_all_string_submatch_n(`^\s*matrix\.([A-Za-z_][A-Za-z0-9_-]*)\s*(==|!=)\s*(true|false)\s*$`, term, 1)
  value := object.get(leg, parts[0][1], null)
  is_boolean(value)
  comparison_fails(value, parts[0][2], parts[0][3] == "true")
}

comparison_fails(value, "==", wanted) if value != wanted

comparison_fails(value, "!=", wanted) if value == wanted

# The whole condition may be wrapped in one `${{ }}`. A string that only
# begins with one is text to GitHub, not a conjunction.
conjuncts(condition) := split(regex.replace(body, `'[^']*'`, "'L'"), "&&") if {
  is_string(condition)
  body := trim_suffix(trim_prefix(trim_space(condition), "${{"), "}}")
  every token in ["||", "(", "${{", "}}"] {
    not contains(body, token)
  }
}

matrix_value_literals(raw) := expression_literals(raw) if contains(raw, "${{")

matrix_value_literals(raw) := {lower(raw)} if not contains(raw, "${{")

# A matrix value beside a comparison is an operand of a condition, not a
# runner the expression can select.
compared_matrix_value := `matrix\.[A-Za-z_][A-Za-z0-9_-]*[[:space:]]*(==|!=|<=|>=|<|>)`

matrix_refs(label) := {key |
  selectable := regex.replace(label, compared_matrix_value, "compared ")
  some match in regex.find_all_string_submatch_n(`(?:&&|\|\||\$\{\{)\s*matrix\.([A-Za-z_][A-Za-z0-9_-]*)`, selectable, -1)
  key := match[1]
}

matrix_values_for(job, key) := {value |
  some leg in platform_legs(job)
  raw := object.get(leg, key, null)
  is_string(raw)
  some value in matrix_value_literals(raw)
}

unresolved_matrix_ref(job) if {
  some label in runner_labels(job)
  some key in matrix_refs(label)
  count(matrix_values_for(job, key)) == 0
}

# A relevant leg whose value is missing, not a string, or an expression with no
# recognised literal leaves the platform undecided, so it is not discarded.
unresolved_matrix_ref(job) if {
  some label in runner_labels(job)
  some key in matrix_refs(label)
  some leg in platform_legs(job)
  not leg_value_resolves(leg, key)
}

leg_value_resolves(leg, key) if {
  raw := object.get(leg, key, null)
  is_string(raw)
  label_selects_literals(raw)
  count(matrix_value_literals(raw)) > 0
}

expression_values(job) := values if {
  runner_is_expression(job)
  labels := runner_labels(job)
  values := {value |
    some label in labels
    some value in expression_literals(label)
  } | {value |
    some label in labels
    some key in matrix_refs(label)
    some value in matrix_values_for(job, key)
  }
}

# An arm of a `||` chain selects a runner when it is a string literal or a
# matrix value (resolved from the legs above), either alone or behind a
# condition (`cond && 'label'`), which is how the estate writes its fork
# fallback. A bare variable or context arm (`vars.RUNNER || 'x'`) may select
# anything, so its literal default does not conclude the platform.
selecting_operand := `('L'|matrix\.[A-Za-z_][A-Za-z0-9_-]*)`

selecting_arm(arm) if regex.match(sprintf(`^%s$`, [selecting_operand]), trim_space(arm))

selecting_arm(arm) if regex.match(sprintf(`&&[[:space:]]*%s$`, [selecting_operand]), trim_space(arm))

# Literals collapse to `'L'` and parenthesised groups to `()` (to a nesting of
# three), so an `||` inside a condition or a quoted label is not an arm break.
blank_group(text) := regex.replace(text, `\([^()]*\)`, "()")

expression_body(label) := body if {
  matches := regex.find_all_string_submatch_n(`^[[:space:]]*\$\{\{(.*)\}\}[[:space:]]*$`, label, 1)
  literal_free := regex.replace(matches[0][1], `'[^']*'`, "'L'")
  body := blank_group(blank_group(blank_group(literal_free)))
}

label_selects_literals(label) if not contains(label, "${{")

label_selects_literals(label) if {
  body := expression_body(label)
  every arm in split(body, "||") {
    selecting_arm(arm)
  }
}

expression_selects_literals(job) if {
  every label in runner_labels(job) {
    label_selects_literals(label)
  }
}

job_platform(job) := platform if {
  not unresolved_matrix_ref(job)
  expression_selects_literals(job)
  values := expression_values(job)
  count(values) > 0
  classified := {value | some value in values; label_platform(value)}
  count(classified) == count(values)
  platforms := {candidate | some value in values; candidate := label_platform(value)}
  count(platforms) == 1
  some platform in platforms
}

# The platforms a job's ratchet runs on. Usually one. A job whose runner is
# exactly one matrix value runs each leg on its own value, so its legs may
# span platforms, each of which the trunk must then cover.
job_platforms(job) := set() if {
  every_leg_skipped(job)
} else := {platform} if {
  platform := job_platform(job)
} else := matrix_runner_platforms(job)

every_leg_skipped(job) if {
  legs := matrix_legs(job)
  count(legs) > 0
  every leg in legs {
    is_object(leg)
    not leg_ratchets(job, leg)
  }
}

matrix_runner_platforms(job) := platforms if {
  labels := runner_labels(job)
  count(labels) == 1
  parts := regex.find_all_string_submatch_n(`^\s*\$\{\{\s*matrix\.([A-Za-z_][A-Za-z0-9_-]*)\s*\}\}\s*$`, labels[0], 1)
  key := parts[0][1]
  legs := platform_legs(job)
  count(legs) > 0
  every leg in legs {
    leg_platform(leg, key)
  }
  platforms := {platform | some leg in legs; platform := leg_platform(leg, key)}
}

leg_platform(leg, key) := platform if {
  raw := object.get(leg, key, null)
  is_string(raw)
  not contains(raw, "matrix.")
  label_selects_literals(raw)
  values := matrix_value_literals(raw)
  count(values) > 0
  every value in values {
    label_platform(value)
  }
  platforms := {candidate | some value in values; candidate := label_platform(value)}
  count(platforms) == 1
  some platform in platforms
}

job_has_ratcheting_coverage(job) if {
  is_object(job)
  steps := object.get(job, "steps", null)
  is_array(steps)
  some step in steps
  is_object(step)
  is_coverage_step(step)
  ratcheting_coverage_step(step)
}

# A ratchet switched by the job's matrix (`with-ratchet: ${{ matrix.ratchet }}`)
# ratchets on every leg whose entry sets that key true. The job ratchets when
# at least one leg does. A step that never runs switches nothing.
matrix_ratchet_key(step) := key if {
  not step_never_runs(step)
  inputs := object.get(step, "with", {})
  value := object.get(inputs, "with-ratchet", null)
  is_string(value)
  parts := regex.find_all_string_submatch_n(`^\$\{\{\s*matrix\.([A-Za-z_][A-Za-z0-9_-]*)\s*\}\}$`, value, 1)
  key := parts[0][1]
}

job_has_ratcheting_coverage(job) if {
  is_object(job)
  steps := object.get(job, "steps", null)
  is_array(steps)
  some step in steps
  is_object(step)
  is_coverage_step(step)
  ratchet_candidate_step(step, job)
}

ratcheting_coverage_jobs(workflow) := {name |
  jobs := workflow_jobs(workflow)
  some name in object.keys(jobs)
  job_has_ratcheting_coverage(jobs[name])
}

pr_ratchet_workflow(workflow) if {
  has_pr_trigger(workflow)
  not unsupported_workflow(workflow)
}

trunk_ratchet_workflow(workflow) if {
  main_only_trigger(workflow)
  not unsupported_workflow(workflow)
}

pr_ratcheted_platforms := {platform |
  some workflow in workflows
  pr_ratchet_workflow(workflow)
  some name in ratcheting_coverage_jobs(workflow)
  some platform in job_platforms(workflow_jobs(workflow)[name])
}

trunk_ratcheted_platforms := {platform |
  some workflow in workflows
  trunk_ratchet_workflow(workflow)
  some name in ratcheting_coverage_jobs(workflow)
  some platform in job_platforms(workflow_jobs(workflow)[name])
}

ratchet_scope_workflow(workflow) if pr_ratchet_workflow(workflow)

ratchet_scope_workflow(workflow) if trunk_ratchet_workflow(workflow)

unclassified_ratchet_jobs(workflow) := {name |
  ratchet_scope_workflow(workflow)
  some name in ratcheting_coverage_jobs(workflow)
  not job_platforms(workflow_jobs(workflow)[name])
}

unresolved_ratchet_jobs(workflow) := {name |
  ratchet_scope_workflow(workflow)
  some name, job in workflow_jobs(workflow)
  job_has_unproven_baseline(job)
}

# --------------------------------------------------------------------------
# A repository with no coverage lane at all is not a CV-005 subject: there is
# nothing for a publisher to publish. A repository that generates coverage
# anywhere is.
# --------------------------------------------------------------------------

repository_has_coverage_lane if {
  some workflow in workflows
  has_coverage_step(workflow)
}

deny contains f if {
  not envelope_ok
  f := finding("indeterminate", ".github/workflows", "workflow envelope has an unknown shape")
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  unsupported_coverage_candidate(workflow)
  f := finding("indeterminate", workflow_path(workflow), "workflow shape cannot be evaluated safely")
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  has_pr_trigger(workflow)
  not unsupported_workflow(workflow)
  has_codescene_step(workflow)
  not is_exempt(workflow_path(workflow))
  f := finding("noncompliant", workflow_path(workflow), "pull-request workflow invokes CodeScene")
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  has_pr_trigger(workflow)
  not unsupported_workflow(workflow)
  workflow_exposes_token(workflow)
  f := finding("noncompliant", workflow_path(workflow), "pull-request workflow receives CS_ACCESS_TOKEN")
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  has_pr_trigger(workflow)
  not unsupported_workflow(workflow)
  has_coverage_step(workflow)
  has_unratcheted_coverage(workflow)
  f := finding("noncompliant", workflow_path(workflow), "pull-request workflow lacks ratcheting coverage generation")
}

deny contains f if {
  envelope_ok
  main_coverage_publisher_exists
  some workflow in workflows
  has_pr_trigger(workflow)
  not unsupported_workflow(workflow)
  has_unmatched_pr_coverage_identity(workflow)
  f := finding("noncompliant", workflow_path(workflow), "pull-request coverage baseline has no matching main publisher")
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  has_codescene_step(workflow)
  not unsupported_workflow(workflow)
  not has_pr_trigger(workflow)
  not main_only_trigger(workflow)
  not is_exempt(workflow_path(workflow))
  f := finding("noncompliant", workflow_path(workflow), "CodeScene publication is not restricted to a main-only workflow")
}

deny contains f if {
  envelope_ok
  repository_has_coverage_lane
  not main_coverage_publisher_exists
  not main_coverage_publisher_unresolved
  f := finding("noncompliant", ".github/workflows", "no main-only workflow writes the ratchet baseline and explicitly uploads CodeScene coverage")
}

# Clause 1: a pull-request coverage report stays local to its run.
deny contains f if {
  envelope_ok
  some workflow in workflows
  has_pr_trigger(workflow)
  not unsupported_workflow(workflow)
  has_publishing_coverage(workflow)
  f := finding("noncompliant", workflow_path(workflow), "pull-request coverage does not set publish-artefact false")
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  not unsupported_workflow(workflow)
  has_explicit_upload(workflow)
  some path in stray_token_paths(workflow)
  f := finding("noncompliant", workflow_path(workflow), sprintf("CodeScene uploader names CS_ACCESS_TOKEN outside the check step's command and the upload's access-token input, at %s", [path]))
}

# Clause 2: two overlapping pushes to main must not race to write the
# baseline every pull request is then measured against.
deny contains f if {
  envelope_ok
  some workflow in workflows
  qualifying_main_coverage_publisher(workflow)
  not has_concurrency_block(workflow)
  f := finding("noncompliant", workflow_path(workflow), "main coverage publisher has no concurrency block")
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  qualifying_main_coverage_publisher(workflow)
  publisher_cancels_in_progress(workflow)
  f := finding("noncompliant", workflow_path(workflow), "main coverage publisher cancels in progress rather than queueing")
}

deny contains f if {
  envelope_ok
  count(publisher_paths) > 1
  f := finding("noncompliant", ".github/workflows", sprintf("more than one main-only workflow uploads CodeScene coverage: %v", [concat(", ", sort(publisher_paths))]))
}

# Clause 3: the installer digest the uploader no longer reads is gone.
deny contains f if {
  envelope_ok
  some workflow in workflows
  not unsupported_workflow(workflow)
  passes_installer_checksum(workflow)
  f := finding("noncompliant", workflow_path(workflow), "workflow passes the removed installer-checksum input")
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  not unsupported_workflow(workflow)
  refreshes_installer_digest(workflow)
  f := finding("noncompliant", workflow_path(workflow), "workflow refreshes the CodeScene installer digest")
}

# Clause 4: a platform ratcheting on pull requests ratchets on the trunk.
deny contains f if {
  envelope_ok
  some platform in pr_ratcheted_platforms
  not platform in trunk_ratcheted_platforms
  not trunk_ratchet_unresolved(platform)
  f := finding("noncompliant", ".github/workflows", sprintf("pull requests ratchet coverage on %v with no %v lane on the trunk push", [platform, platform]))
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  some name in unclassified_ratchet_jobs(workflow)
  f := finding("indeterminate", workflow_path(workflow), sprintf("coverage job %v has no recognized runner platform", [name]))
}

deny contains f if {
  envelope_ok
  some workflow in workflows
  some name in unresolved_ratchet_jobs(workflow)
  f := finding("indeterminate", workflow_path(workflow), sprintf("coverage job %v has a matrix-switched ratchet this audit cannot resolve", [name]))
}
