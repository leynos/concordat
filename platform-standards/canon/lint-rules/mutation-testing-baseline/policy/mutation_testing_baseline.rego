# MT-001: A repository with tested Rust or Python source runs mutation testing
# on a schedule, through the shared workflow pinned to a full commit SHA.
#
# The Python envelope has already found the languages and decoded each root
# workflow. The policy looks only for calls to the two shared reusable
# workflows. It says nothing about whether those runs pass.
package canon.lint_rules.mutation_testing_baseline

import rego.v1

finding(severity, verdict, path, message) := {
  "rule_id": "MT-001",
  "severity": severity,
  "verdict": verdict,
  "path": path,
  "line": 0,
  "msg": message,
}

kind := "policy-input/mutation-testing-baseline"

envelope_ok if {
  input.schema_version == 1
  input.kind == kind
  is_array(input.workflows)
  is_array(input.problems)
  is_boolean(input.rust.tests)
  is_boolean(input.python.tests)
}

deny contains finding("error", "indeterminate", ".", "the MT-001 input is not a mutation-testing envelope") if {
  not envelope_ok
}

# -- Languages and exemptions ---------------------------------------------------

labels := {"rust": "Rust", "python": "Python"}

stems := {"rust": "cargo", "python": "mutmut"}

default exemptions := []

exemptions := data.parameters.exemptions

repository_name := input.repository.name

# An entry without `language` exempts the whole repository. A blank reason
# voids the entry, because an exemption nobody explained is not a record.
exempt(language) if {
  some exemption in exemptions
  exemption.repository == repository_name
  trim_space(exemption.reason) != ""
  object.get(exemption, "language", language) == language
}

required contains language if {
  envelope_ok
  some language in ["rust", "python"]
  input[language].tests
  not exempt(language)
}

# -- Calls ----------------------------------------------------------------------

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

scheduled(on) if {
  some entry in on.schedule
  is_string(entry.cron)
  trim_space(entry.cron) != ""
}

# shared-actions hosts the workflows, so it calls its own by path.
targets(language) := {remote} | local if {
  remote := sprintf("leynos/shared-actions/.github/workflows/mutation-%s.yml", [stems[language]])
  local := {path |
    repository_name == "leynos/shared-actions"
    path := sprintf("./.github/workflows/mutation-%s.yml", [stems[language]])
  }
}

disabled(job) if job["if"] == false

disabled(job) if trim_space(job["if"]) == "false"

disabled(job) if regex.match(`^\$\{\{\s*false\s*\}\}$`, trim_space(job["if"]))

calls contains call if {
  some workflow in input.workflows
  is_object(workflow.parsed)
  some name, job in workflow.parsed.jobs
  is_string(job.uses)
  parts := split(job.uses, "@")
  some language in ["rust", "python"]
  parts[0] in targets(language)
  not disabled(job)
  call := {
    "language": language,
    "path": workflow.path,
    "job": name,
    "target": parts[0],
    "ref": concat("@", array.slice(parts, 1, count(parts))),
    "events": events(object.get(workflow.parsed, "on", object.get(workflow.parsed, "true", {}))),
    "scheduled": is_scheduled(workflow.parsed),
  }
}

default is_scheduled(_) := false

is_scheduled(parsed) if scheduled(triggers(parsed))

# GitHub accepts a local call by path alone; one with a ref cannot run.
pinned(call) if {
  startswith(call.target, "./")
  call.ref == ""
}

pinned(call) if {
  not startswith(call.target, "./")
  regex.match(`^[0-9a-f]{40}$`, call.ref)
}

dynamic(call) if contains(call.ref, "${{")

pull_request_events := {"pull_request", "pull_request_target", "merge_group"}

defect(call, "is not pinned to a full commit SHA") if {
  not pinned(call)
  not dynamic(call)
}

defect(call, "has no schedule") if not call.scheduled

defect(call, "cannot be started by hand (no workflow_dispatch)") if {
  not "workflow_dispatch" in call.events
}

defect(call, "runs on a pull request or merge group") if {
  count(call.events & pull_request_events) > 0
}

all_defects := {
  "is not pinned to a full commit SHA",
  "has no schedule",
  "cannot be started by hand (no workflow_dispatch)",
  "runs on a pull request or merge group",
}

defects(call) := {name | some name in all_defects; defect(call, name)}

compliant(language) if {
  some call in calls
  call.language == language
  count(defects(call)) == 0
  not dynamic(call)
}

# -- Unreadable evidence --------------------------------------------------------

unreadable contains [workflow.path, reason] if {
  some workflow in input.workflows
  reason := workflow.error
  reason != null
}

unreadable contains [workflow.path, "the document is not a mapping of jobs"] if {
  some workflow in input.workflows
  workflow.error == null
  not is_object(object.get(workflow.parsed, "jobs", null))
}

# A project file that could not be read may be the only evidence of a tested
# language, so it is reported whether or not any language was found.
wholly_exempt if {
  some exemption in exemptions
  exemption.repository == repository_name
  trim_space(exemption.reason) != ""
  not "language" in object.keys(exemption)
}

deny contains finding("warning", "indeterminate", ".", message) if {
  envelope_ok
  not wholly_exempt
  some problem in input.problems
  message := sprintf("cannot tell which languages are tested: %s", [problem])
}

# -- Findings -------------------------------------------------------------------

deny contains finding("warning", "noncompliant", ".", message) if {
  some language in required
  not compliant(language)
  count({call | some call in calls; call.language == language}) == 0
  count(unreadable) == 0
  message := sprintf(
    "no scheduled mutation testing for %s: no workflow calls mutation-%s.yml",
    [labels[language], stems[language]],
  )
}

# A call that could not be seen may be in the file that could not be read.
deny contains finding("warning", "indeterminate", path, message) if {
  some language in required
  not compliant(language)
  count({call | some call in calls; call.language == language}) == 0
  some [path, reason] in unreadable
  message := sprintf("cannot tell whether %s is mutation tested: %s", [labels[language], reason])
}

deny contains finding("warning", "indeterminate", call.path, message) if {
  some call in calls
  call.language in required
  not compliant(call.language)
  dynamic(call)
  message := sprintf("job %s names the mutation workflow by an expression", [call.job])
}

deny contains finding("warning", "noncompliant", call.path, message) if {
  some call in calls
  call.language in required
  not compliant(call.language)
  some defect in defects(call)
  message := sprintf("the %s mutation call in job %s %s", [labels[call.language], call.job, defect])
}

# A second, pull-request call is wrong even beside a compliant scheduled one.
deny contains finding("warning", "noncompliant", call.path, message) if {
  some call in calls
  call.language in required
  compliant(call.language)
  count(call.events & pull_request_events) > 0
  message := sprintf(
    "the %s mutation call in job %s runs on a pull request or merge group",
    [labels[call.language], call.job],
  )
}
