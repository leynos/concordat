# Concordat implementation roadmap

The roadmap below sequences the delivery of Concordat, the GitHub estate
management suite. Work prioritizes configuration health and consistency,
focusing on merge behaviour, branch governance, and issue prioritization.
Phases build cumulatively; each phase depends on completion of preceding steps.

## 1. Audit foundations for the GitHub estate

Phase 1 establishes authoritative configuration sources, telemetry, and audit
visibility without altering production behaviour.

### 1.1. Bootstrap the platform-standards repository

Define the single source of truth for desired organization state and reusable
automation assets.

- [x] 1.1.1. Author repository, branch, and team modules in
      `platform-standards/tofu`
  with merge strategy flags, branch deletion, and default permission maps.
  Acceptance: `tofu validate` and `tofu test` succeed in continuous integration
  using mocked providers.
- [x] 1.1.2. Populate canonical workflow, policy, and template directories
      referenced
  by the Auditor. Acceptance: repository consumers can fetch pinned artefacts
  via the documented manifest path.
- [ ] 1.1.3. Check in an initial organization inventory dataset to seed drift
      reports.
  Acceptance: nightly Auditor dry runs can enumerate the full repository
  catalogue without missing entries.
- [x] 1.1.4. Extend `concordat enrol` so that, in addition to writing
      `.concordat`, it
  opens a pull request in `platform-standards` adding the repository to the
  OpenTofu inventory. Acceptance: when the platform-standards URL (or its
  environment-variable equivalent) is configured, enrolling a repository
  produces both the `.concordat` commit (optional push) and a passing IaC PR
  that runs `tofu fmt`, `tflint`, and `tofu validate`.
- [x] 1.1.5. Teach estates about the GitHub namespace they govern by persisting
  `github_owner` in the concordat config file and rejecting enrolments that
  target other owners. Acceptance: `concordat estate init` records the owner and
  `concordat enrol` refuses to add repositories whose slug does not begin with
  it; invoking `concordat ls` without namespaces defaults to the recorded owner.

### 1.2. Introduce canonical artefact management

Provide a first-class workflow for comparing and deploying canonical
platform-standards artefacts (including lint rule packages) from the Concordat
template tree into published platform-standards repositories.

- [x] 1.2.1. Ship a manifest-driven artefact status and sync tool with both
      table and
  interactive user interfaces. Acceptance:
  `python -m scripts.canon_artifacts status <published-root>` prints a stable
  table; `python -m scripts.canon_artifacts tui <published-root>` launches a
  Textual menu when dev dependencies are installed; unit tests cover
  missing/out-of-date cases.
- [x] 1.2.2. Document the canonical artefact synchronization workflow in the
      users'
  guide and design documentation. Acceptance: operators can follow the docs to
  identify drift and deploy updates into a local platform-standards checkout.
- [ ] 1.2.3. Integrate the artefact tooling into the main CLI as
      `concordat artefact`
  with `catalogue`, `estate`, and `rule` command groups. Acceptance:
  `concordat artefact catalogue list` and `concordat artefact estate status`
  behave consistently with the spike tooling and support `--format json` for
  automation.
- [ ] 1.2.4. Define a semantically versioned canonical manifest schema (for
      example
  `schema_version: 2`) that adds `version` while retaining integrity metadata
  (sha256). Acceptance: concordat can read both schema versions and reports
  “template vs published version” in `concordat artefact estate status`.
- [ ] 1.2.5. Introduce a lockfile for published estates (for example
  `canon/artefacts.lock.yaml`) that records deployed versions and estate-owned
  configuration overrides. Acceptance: status commands rely on the lockfile for
  version reporting; sync operations update the lockfile deterministically.
- [ ] 1.2.6. Define a lint rule package format under
      `canon/lint-rules/<rule-id>/`
  with a `rule.yaml` entrypoint describing sensor inputs, parameters, and
  mutations. Acceptance: `concordat artefact rule validate <rule-id>` validates
  the rule schema, runs policy tests where present, and surfaces parameter
  defaults and allowed overrides. Progress: the first rule package
  (`rust-makefile-baseline`, audit-only) exists with `rule.yaml`, a Rego
  sensor, fixtures, and policy tests, and
  `concordat artefact rule run <rule-id> --repo PATH --format table` (or
  `--format json`) evaluates it against a local checkout (Operation Parabellum
  vertical slice; `docs/execplans/parabellum-vertical-slice.md`).
  `rule validate` and the mutation vocabulary remain open.

### 1.3. Ship the estate execution CLI

Connect the estate configuration template to OpenTofu execution to let
operators preview and apply changes from concordat.

- [x] 1.3.1. Cache estate repositories under the concordat X Desktop Group
      (XDG) cache
  directory (for example, `~/.cache/concordat/estates/<alias>`) and clone the
  cached state into a temporary execution directory for each run. Acceptance:
  repeated executions of the same command reuse the cache, but leave no residue
  in `/tmp` unless `--keep-workdir` is passed.
- [x] 1.3.2. Implement `concordat plan`, using tofupy to run `tofu plan` inside
      the
  execution directory after synthesizing `terraform.tfvars` from the estate
  metadata. Acceptance: the command clones the active estate, writes a tfvars
  file containing the `github_owner` (GitHub owner) value, requires
  `GITHUB_TOKEN`, and exits with the same status code as OpenTofu.
- [x] 1.3.3. Implement `concordat apply` with the same workspace preparation
      but using
  tofupy's apply entrypoint (and support for `--auto-approve`). Acceptance: the
  command reconciles the estate against the cached repository and reports
  success/failure without leaving temporary files behind.

### 1.4. Persist estate tfstate in Scaleway Object Storage

Move OpenTofu state into a shared, versioned backend so operators and
Continuous Integration (CI) jobs never diverge. Remote persistence also unlocks
locking and rollbacks without adding DynamoDB or other AWS-only dependencies.

- [x] 1.4.1. Add `platform-standards/tofu/backend.tf` and the accompanying
      backend
  directory, declaring the `s3` backend with no inline credentials. Acceptance:
  running `tofu init -backend-config backend/scaleway.tfbackend` succeeds
  locally and in CI, and the required OpenTofu version is pinned to `>= 1.12.0`.
- [x] 1.4.2. Implement `concordat estate persist` as an interactive workflow
      that
  prompts for bucket, region, endpoint, and key suffix, validates that the
  Scaleway bucket has versioning enabled, writes `backend/<alias>.tfbackend`
  plus `backend/persistence.yaml`, and opens a pull request with the change.
  Acceptance: pytest-bdd coverage exercises success, validation failure, and
  `--force` replacement flows without leaking credentials to disk.
- [x] 1.4.3. Teach `concordat plan`/`concordat apply` to read
      `persistence.yaml`, pass
  `-backend-config` to `tofu init`, and refuse to run when the expected
  AWS/Scaleway environment variables are missing. Acceptance: integration tests
  confirm remote state is used when configured, local state remains untouched
  otherwise, and logs expose bucket/key details but no secrets.
- [x] 1.4.4. Extend `docs/users-guide.md` with operator guidance (sourced from
      Section
  2.8.4 of the design doc) that explicitly documents: (1) how to set required
  environment variables for AWS (`AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY`,
  plus optional `AWS_SESSION_TOKEN` for temporary credentials) and for Scaleway
  (`SCW_ACCESS_KEY` + `SCW_SECRET_KEY`, which the CLI maps onto the AWS
  variable names); (2) lock troubleshooting steps and common failure modes; and
  (3) disaster-recovery procedures using bucket versioning, including how to
  locate and restore specific object version IDs. Acceptance:
  `make markdownlint`, `make fmt`, and `make nixie` continue to pass after the
  documentation changes.

### 1.5. Stand up non-blocking audit execution

Surface configuration drift and compliance gaps while keeping enforcement in
evaluate mode.

- [x] 1.5.1. Package the Auditor GitHub Action with Static Analysis Results
      Interchange
  Format (SARIF) output, covering merge mode, branch protection, permission,
  and label checks. Acceptance: scheduled runs populate the Code Scanning
  dashboard with classified findings.
- [ ] 1.5.2. Schedule OpenTofu plans against a sandbox organization identity
      using the
  GitHub provider. Acceptance: nightly plans complete under one hour with drift
  deltas archived.
- [ ] 1.5.3. Wire compliance telemetry into the reporting stack, producing a
      baseline
  scorecard for repository posture. Acceptance: the platform team can rank
  repositories by configuration risk within the dashboard.
- [ ] 1.5.4. Publish the `concordat/file` OpenTofu provider data source that
      evaluates
  Rego planner rules and emits RFC 6902 patches for TOML manifests (e.g.,
  `Cargo.toml`). Acceptance: nightly `tofu plan` consumes the data source and
  fails with a descriptive summary when `patch_count > 0`.

## 2. Enforce merge and branch governance

Phase 2 activates enforced guardrails for pull requests and branch hygiene,
raising the quality bar while providing remediation tooling.

### 2.1. Promote merge policy to an enforced ruleset

Enable merge gating based on Auditor status and standardized repository flags.

- [ ] 2.1.1. Convert the organization ruleset module to
      `enforcement = "active"` once
  Phase 1 telemetry shows false positive rates under 5 per cent. Acceptance:
  protected branches require the Auditor check and block merges on
  `error`-level findings.
- [ ] 2.1.2. Apply `delete_branch_on_merge = true` across managed repositories
      via
  OpenTofu. Acceptance: drift reports show zero repositories with the flag
  disabled after `tofu apply`.
- [ ] 2.1.3. Restrict merge strategies to the approved set (squash only unless
      the
  manifest opts into rebase). Acceptance: Auditor reports no repositories
  exposing disallowed merge modes.

### 2.2. Standardize branch protections

Codify consistent branch rules with measurable compliance.

- [ ] 2.2.1. Enforce required status checks, dismissal of stale reviews, and
      linear
  history on default branches through OpenTofu-managed rulesets. Acceptance:
  GitHub API inspection returns the prescribed configuration for 100 per cent
  of governed repositories.
- [ ] 2.2.2. Integrate change control exemptions via
      `standards-exemptions.yaml`,
  ensuring expiry dates exist for all branch rule relaxations. Acceptance:
  Auditor downgrades exempted findings to `note` while flagging missing or
  expired exemptions.
- [ ] 2.2.3. Deliver runbooks for resolving merge gate failures, validated with
      three
  pilot repository teams. Acceptance: post-pilot feedback scores the guidance
  at least 4/5 for clarity.
- [ ] 2.2.4. Add the `concordat_file_toml_remediation_pr` resource that applies
      the
  planned patches with comment-preserving edits, commits to a branch, and opens
  a remediation PR. Acceptance: an operator-triggered `tofu apply` run creates
  a PR touching `Cargo.toml` without altering comments or the default branch
  directly.

## 3. Institutionalize issue prioritization

Phase 3 introduces the canonical priority taxonomy, aligns GitHub Projects with
it, and enforces the standard via automated sync and audit pipelines.

### 3.1. Publish the canonical priority model

Create the single source of truth for priority semantics and expose it to all
downstream automation.

- [ ] 3.1.1. Author `canon/priorities/priority-model.yaml` in
      `platform-standards` with
  the `P0`–`P3` label metadata, Projects v2 field schema, and alias mappings.
  Acceptance: the file ships with unit tests that load and validate its
  structure.
- [ ] 3.1.2. Version the model with a Git tag (for example, `priorities/v1`) and
  document the change control process. Acceptance: both OpenTofu modules and
  the Auditor pin to the tag in their configs.
- [ ] 3.1.3. Announce the model and migration plan to repository owners,
      providing a
  playbook for interpreting the new priority names. Acceptance: feedback survey
  records >80 per cent comprehension among pilot teams.

### 3.2. Apply labels and Projects fields declaratively

Roll out the canonical state across the estate using OpenTofu.

- [ ] 3.2.1. Deliver `modules/repo-priority-labels` and
  `modules/projects-v2-priority-field` under `platform-standards/tofu`,
  including documentation and examples. Acceptance: `tofu test` succeeds for
  both modules with fixtures representing real repositories and projects.
- [ ] 3.2.2. Update the top-level OpenTofu configuration to iterate over the
      managed
  repository list and relevant Projects v2 boards. Acceptance: a dry run
  `tofu plan` enumerates intended label and field changes without attempting
  out-of-scope mutations.
- [ ] 3.2.3. Run a pilot `tofu apply` against 10 per cent of repositories and
      two
  Projects boards. Acceptance: Auditor drift reports confirm no unexpected
  changes, and affected teams sign off on the new labels.

### 3.3. Wire synchronization and audit enforcement

Keep labels and project fields consistent and make the configuration
non-optional.

- [ ] 3.3.1. Publish `canon/.github/workflows/priority-sync.yml`, the reusable
      GitHub
  workflow that keeps Projects Priority fields and issue labels in sync.
  Acceptance: two pilot repositories consume the workflow and report no sync
  drift over a two-week trial.
- [ ] 3.3.2. Extend the Auditor with PR-001 through PR-004 priority checks (as
      defined
  in the design doc) and ship them initially as warnings. Acceptance: Auditor
  SARIF output shows the new rule IDs with actionable guidance.
- [ ] 3.3.3. Open organization-wide PRs (via `multi-gitter`) to adopt the sync
      workflow
  and raise the Auditor checks to `error` once false positive rates drop under
  five per cent. Acceptance: Code Scanning gates block merges that violate the
  canonical model after the enforcement switch.

## 4. Sustain and expand automation

Phase 4 reduces manual effort and broadens coverage once governance is stable.

### 4.1. Automate safe remediations and onboarding

Scale Concordat with self-service and targeted automation.

- [ ] 4.1.1. Identify configuration drifts suitable for automatic correction
      (for
  example, reenabling branch protection settings) and gate them behind guarded
  `tofu apply` jobs. Acceptance: automated remediations resolve at least 80 per
  cent of recurring drift categories without manual follow-up.
- [ ] 4.1.2. Ship a self-service onboarding CLI that provisions manifests,
      applies the
  required labels, and scaffolds workflows. Acceptance: three pilot teams
  onboard new repositories end-to-end without platform intervention.
- [ ] 4.1.3. Implement periodic policy retrospectives using compliance metrics
      to
  retire redundant checks and capture new governance requirements. Acceptance:
  each quarter concludes with an action list approved by the platform steering
  group.

### 4.2. Enforce quality-gate integrity

Deliver the Quality-Gate Integrity audit domain (design document Section
3.1.1): sensors that detect quality gates which cannot fail or never run, and
actuators that remediate them. Each check ships as a lint rule package under
`canon/lint-rules/` per the Section 2.1.2 format.

- [ ] 4.2.1. Add the `github-api` sensor and actuator types to the lint rule
      package
  contract (Section 2.1.2) before shipping any API-backed check, including the
  observability requirements of Section 3.2.2. The `conftest` sensor over a
  static input tree cannot express checks that read live repository state, and
  deterministic-edit mutations cannot post comments or open issues. Acceptance:
  `concordat artefact rule validate` accepts a package declaring
  `sensor.type: github-api` and `github-api` actuators (`comment`, `issue`); an
  explicit `rule acquire` command or service uses the read-only Auditor
  credential for fallible authenticated GitHub API acquisition and writes a
  snapshot, while `rule run` reads a supplied local snapshot (including replay)
  and makes zero network calls; it rejects a missing snapshot without
  attempting network access even when credentials are present. A fixture that
  fails after fetching some entities but before publishing the snapshot reports
  an operational failure, writes no partial snapshot file, and proves that
  `rule run` never observes a partial or truncated snapshot from the failed
  acquisition; `rule mutate` performs the side effect against a mocked API;
  each emits a structured log line carrying the check ID, operation, and entity
  IDs, and the sweep publishes bounded per-check metrics and fires alerts only
  for incomplete sweeps, sustained aggregate API failures above a defined
  threshold, a rate-limit budget below a defined threshold, and the specified
  terminal outcomes: `retry_exhausted` for known no-dispatch or known retryable
  `429` or `5xx` responses exhausting their retry budget, `reconcile_failed`,
  and `shutdown_aborted` with `phase="unknown_outcome"`. Individual API
  failures go to structured logs, metrics, and traces without alerting. The
  read-only Auditor acquisition credential is separate from actuator execution
  credentials. Credentials are accepted only from configured secret stores or
  securely injected environment variables; credentials or secret values
  supplied through a CLI argument, committed file, backend file, or log are
  rejected. A preflight permission check rejects insufficient or excessively
  broad credentials before a sweep. Token scopes are no broader than the
  operation permits, and no credential or secret value is persisted or logged.
  Fixtures cover each prohibited source, a broad-scope token, preflight
  rejection, and CV-003's dual-store secret provisioning. This item is a
  prerequisite for CV-003, AM-001, AM-002, DP-001, and DP-002.
- [ ] 4.2.2. Implement the atomic concurrency boundary for `github-api`
      actuators
  (design document Section 2.1.2): server-side idempotency where the operation
  provides it (secret `PUT` upserts, remediation-branch ref creation) and the
  single-flight git-ref lease elsewhere (comments, issues), with the
  deduplication key embedded in every created effect so it can be found again.
  Acceptance, per effect type (comment, issue, and the branch-mediated
  annotation):
  - **Concurrent sweeps.** At least two actuator workers start concurrently
    against a fixture with the same deduplication key. For each non-idempotent
    `POST` effect type, exactly one external effect exists afterwards, and
    every non-winning worker terminates in
    `duplicate_suppressed` or `reconciled_existing` — never in an error.
  - **Server-idempotent secret replay.** Concurrent and replayed `PUT` fixtures
    for both the Actions and Dependabot secret stores converge to the same
    final value and state. They expect no single winner and no lease; lease
    assertions remain scoped to the non-idempotent tracking-issue fallback.
  - **Lost response.** A fixture where the server creates the effect, but the
    client loses the response. The worker reconciles against the embedded key,
    finds the effect, issues no second create, and reports
    `reconciled_existing`.
  - **Timeout and connection-loss dispatch distinction.** Separate fixtures
    cover pre-dispatch timeout and connection loss, which are known transients
    that may retry directly within budget, and post-dispatch timeout and
    connection loss, which are unknown outcomes that require reconciliation of
    the embedded key before any retry; if reconciliation finds the effect, no
    second create is issued, and if absent, one retry is permitted within
    budget. Recovery leaves exactly one final effect, with an uncertain
    dispatch state following the post-dispatch path.
  - **5xx dispatch distinction.** Separate fixtures cover a known no-dispatch
    transient `5xx`, which may retry directly, and a post-dispatch `5xx`, whose
    outcome is unknown and which must reconcile the embedded key before any
    retry. Recovery leaves exactly one final effect.
  - **Fenced stale worker.** A fixture delays a stale worker after its final
    existence read; after expiry, a second worker uses the lease store's atomic
    conditional claim with the expected current lease version/SHA and commits
    a new owner and fencing token, then the stale worker attempts creation. The
    stale worker is blocked from creating; the accepted result has exactly one
    final effect and preserves reconciliation.
  - **Partial failure (branch-mediated annotation).** A fixture where an
    intermediate create succeeds but a later call fails. The next sweep
    reconciles the embedded key, reuses or safely cleans the intermediate state,
    and completes exactly one final effect without a duplicate.
  - **Transient failure.** Fixtures returning `429` (with `Retry-After`) and a
    known no-dispatch `503` before succeeding. Retries are bounded by the
    documented attempt and time budgets, and exactly one effect exists after
    recovery.
  - **Permanent failure and retry exhaustion.** A fixture returning `403`
    fails fast without retrying, and a known no-dispatch fixture exhausting the
    retry budget reports `retry_exhausted`; neither retries unboundedly. Both
    outcomes surface in logs and metrics, while terminal `retry_exhausted`
    emits an alert.
  - **Shutdown.** Fixtures interrupting a worker before creation and after a
    creation whose outcome is unknown. Neither deletes nor duplicates an effect:
    the lease is released or left to expire, `shutdown_aborted` is emitted with
    the phase reached, and the next sweep reconciles the key before retrying,
    ending with exactly one effect.
  - **Terminal accounting.** `reconciliation_required` remains a non-terminal
    state. Every completed actuator attempt emits exactly one terminal outcome
    from the Section 2.1.2 vocabulary; logs and metrics never contain secret
    values.
  - **CV-003 partial store failure.** A fixture where the first secret store
    succeeds and the second fails is partial completion, not one atomic
    failure: reconciliation re-reads both Actions and Dependabot stores, and
    replay converges both to the intended state before retrying or recovering
    only the missing or failed store. Each attempt has one valid terminal
    outcome, and secret values never appear in logs, process arguments, or
    temporary files.
  - Sequential repeat-sweep tests are retained, but do not stand alone as the
    idempotency proof: a sequential pass cannot observe the interleaving that
    check-before-create fails to exclude.
- [ ] 4.2.3. Add the required `github-api` actuator state-machine property test
  (design document Section 3.1.4), in addition to the named fixtures above.
  Hypothesis (or an equivalent property framework) generates interleavings of
  at least two workers for one key across comments, tracking issues, and branch
  annotations as applicable, including retries, lease expiry, conditional
  claims, lost responses, partial failures, reconciliation failures, shutdown,
  and a stale worker releasing after another worker conditionally claims the
  expired lease. Acceptance requires the reference-model invariants and oracle
  comparison for effects and create/`PUT` call counts scoped by deduplication
  key and effect type, with a target-store dimension for CV-003; lease/fencing;
  retries and budget; terminal outcome; and logs, metrics, alerts, trace
  attributes, structured error payloads, and recorded snapshots after every
  operation. The oracle rejects the stale release, preserves the successor's
  lease and fencing, and verifies that the stale worker creates no effect. It
  also requires secret values to be absent from every observable channel. A
  fixed Hypothesis seed is printed on CI failure, and the failing sequence is
  reproducible through the normal test framework. For CV-003, generated
  operations also include concurrent and replayed Actions and Dependabot secret
  `PUT` interleavings. The property test requires independent per-store
  convergence, including first-store-success/second-store-failure partial
  completion and recovery, makes no lease or single-winner assumption for
  `PUT`, and asserts exactly one terminal outcome per attempt plus secret-safe
  logs, metrics, alerts, trace attributes, structured error payloads, and
  recorded snapshots.
- [x] 4.2.4. Ship the QG-002 audit as `whitaker-provisioning`: Whitaker is
  provisioned only through shared-actions `install-whitaker`, pinned to a
  certified revision (a descendant of a `certified/install-whitaker/<version>`
  tag with unchanged runtime content); every other install, download or direct
  run of a Whitaker tool in workflows, composite actions, Makefiles and scripts
  is refused. QG-003 is superseded by the user's 2026-09-24 ruling that the
  lint suite is a rolling release and is never pinned, which the action itself
  enforces. Acceptance: fixtures for each refused route, including ortho-config
  #492's release-asset script, raise QG-002, while the action at a certified
  revision, an installer cache, a lint run, a named developer-environment
  exemption, the owning repository and the producer stay compliant.
- [ ] 4.2.5. Ship the QG-002 mutation: a file patch replacing a bespoke install
      step
  with the `install-whitaker` step at a certified revision. Acceptance: the
  mutated fixture checkouts evaluate compliant.
- [ ] 4.2.6. Ship the test-runner completeness rule package (QG-004): sensors
      for
  nextest-only suites lacking a doctest target, unlocked test-tool installs,
  and missing `TEST_CMD` fallback; mutations patch the Makefile with
  `TEST_CMD`, a `test-doc` target, and aggregate wiring. Acceptance: a fixture
  whose doctests are never executed is detected, and the mutated Makefile runs
  doctests under `make test`.
- [ ] 4.2.7. Ship the duplicate-gate-work rule packages (QG-005 to QG-007), per
  [RFC 0003](rfcs/rfc-0003-no-duplicate-test-and-coverage-work.md): a test-only
  lane must not duplicate a coverage lane on the same trigger at the same
  scope, platform, nextest profile, resolved feature set, and test selection;
  two legs of one matrix that are otherwise equivalent must not resolve to one
  feature set; and a publish dry run must not repeat the workspace check and
  test the job has already run, the skip being asked for only where both have
  demonstrably run. Sequenced after QG-004 because it consumes the
  workflow-text sensor and the comment-preserving patch machinery that QG-002
  to QG-004 introduce, and because QG-005's remediation turns on the nextest
  profile that the QG-004 Makefile patch establishes. Acceptance: fixtures
  `test-lane-duplicates-coverage`, `all-features-equals-defaults`, and
  `dry-run-repeats-check-and-tests` each raise the intended finding, while
  `test-lane-different-profile`, `disjoint-filters-two-jobs`,
  `linux-and-windows-default-features`, `dry-run-after-tests-only`, and
  `pruned-keeps-packaging` raise nothing; feature sets resolve including
  Cargo's default features, so the mutation that compares feature-list
  arguments as text stops `all-features-equals-defaults` raising, and the
  mutation that drops the profile from the equality predicate makes
  `test-lane-different-profile` raise. QG-005 ships without an actuator, naming
  the duplicate leg and the coverage lane that covers it, because choosing the
  surviving lane is a local judgement; QG-007 reports any pruning that removes
  per-crate `cargo package`. The feature-set resolver, the profile resolver and
  the test-selection comparator each carry Hypothesis property tests for the
  invariants in Section 6 of RFC 0003 (idempotent resolution, equality as an
  equivalence relation, and the metamorphic relations that a feature outside
  the default set always destroys equality and that disjoint selections never
  compare equal), written from the RFC rather than the implementation.
- [ ] 4.2.8. Ship the remaining coverage-pipeline rule packages (CV-002, CV-004;
  CV-001 is superseded by the shipped CV-005, which states its requirement
  alongside the publisher clauses it depends on): pull-request jobs must keep
  coverage local, enforce the ratchet against the baseline written on `main`,
  and contain no CodeScene action or token; a main-only push workflow must
  upload; exactly one ratcheting invocation must exist per job. Acceptance:
  fixtures for upload-from-PR, missing main workflow, summary-only pins, and
  PR-scoped baselines each raise findings; compliant fixtures keep the PR
  ratchet and main-only upload; mutations emit the canonical coverage-main
  workflow and job patches.
- [x] 4.2.9. Ship the main-owned CodeScene coverage publication rule (CV-005;
      rule
  0.4.0 later dropped the upload-guard, environment and digest-variable clauses
  described below, per the user rulings of 6 and 28 November): pull-request
  workflows generate coverage with the main-derived local ratchet, set
  `publish-artefact: 'false'`, and never invoke CodeScene or receive
  `CS_ACCESS_TOKEN`; exactly one main-only push workflow writes the ratchet
  baseline and uploads with `mode: upload` from a step guarded on `github.ref`
  and the credential with no disjunction, under a concurrency block that queues
  rather than cancels; no workflow carries the removed installer digest; and
  every platform ratcheting on pull requests also ratchets on the trunk push.
  Acceptance: the `main-owned-codescene-coverage` package has compliant,
  PR-check, PR-upload, missing-main, missing-ratchet, malformed, and
  reusable-job fixtures; a compliant and a non-compliant fixture for each
  clause above; a compliant and a non-compliant pair written with the
  YAML-boolean trigger key, which is what the dual reading needs; and a
  Hypothesis suite that generates topologies across both trigger-key spellings
  and compares them with the real policy.
- [ ] 4.2.10. Implement the dual-store secret sensor (CV-003) in the Auditor:
  enumerate secret names in the Actions and Dependabot stores via the GitHub
  API and cross-reference every `if: env.X != ''` workflow guard. Acceptance: a
  repository whose guard secret exists in only one store is reported with the
  absent store named; `concordat` gains a provisioning command that sets an
  operator-supplied token in both stores. The provisioning command sources the
  token from a secret store and never persists or logs it. Recovery and replay
  cover first-store success followed by second-store failure by re-reading both
  Actions and Dependabot stores, converging each to the intended state, and
  retrying or recovering only the missing or failed store. The acceptance test
  asserts the token appears in no log line, process argument, or temporary file.
- [ ] 4.2.11. Implement the automerge-jam and workflow-health sensors (AM-001,
  AM-002) as scheduled Auditor sweeps: Dependabot pull requests `BLOCKED`
  specifically by a stale or timed-out required status check (with all other
  merge requirements satisfied), and workflows whose recent runs uniformly
  conclude `startup_failure`. Acceptance: the AM-001 sensor classifies the
  block cause and comments `@dependabot rebase` only on stale-check jams,
  leaving a fixture blocked by a missing approval untouched; the AM-002
  actuator opens a tracking issue; and a second sweep over the same fixture
  posts no duplicate `@dependabot rebase` comment and opens no duplicate
  tracking issue, and — a case that a sequential re-run cannot reach — two
  concurrent sweeps over the same fixture also yield exactly one comment and
  one issue, the losers reporting `duplicate_suppressed`, via the single-flight
  lease keyed on the pull-request head and the workflow ID.
- [ ] 4.2.12. Implement the dependency-pin actionability sensors (DP-001,
      DP-002):
  cross-reference open Dependabot alerts' first patched versions against
  manifest requirements, and detect git-revision pins lacking a
  `TODO(<issue-url>)` resolving to an open issue. Acceptance: a fixture
  manifest pinning below a patched version raises DP-001 with the blocked alert
  numbers, and the DP-001 actuator opens exactly one migration issue per
  blocked alert, keyed by the stable alert key and protected by the alert-keyed
  single-flight lease. The DP-002 actuator inserts the `TODO` annotation
  through the comment-preserving TOML remediation provider and opens exactly
  one tracking issue per git-revision dependency, keyed by that stable
  git-revision key; the annotation is deduplicated by the remediation-branch
  ref using the same key. Sequential repeat sweeps leave exactly one migration
  issue, tracking issue, and `TODO` annotation for each corresponding key.
  Concurrent repeat sweeps produce the same exact-one counts: one migration
  issue per alert, one tracking issue per git-revision dependency, and one
  `TODO` annotation per git revision. Migration issues remain protected by the
  alert-keyed lease, and `TODO` annotations remain deduplicated by the
  git-revision remediation-branch ref.
- [x] 4.2.13. Ship the Dependabot update-shape rule (DB-005): every `updates`
      entry
  runs daily and ends with one catch-all group taking minor and patch updates
  alone, any group before it is narrower than `*`, `github-actions` entries
  cover `/` and every local action under `.github/actions`, and cargo
  `versioning-strategy` is `auto` or `lockfile-only`. Acceptance: the
  `dependabot-update-shape` package has a compliant fixture and a failing
  fixture for each clause, including a leading catch-all, a security-only
  catch-all, a nested action outside a one-segment glob and a split pair of
  `github-actions` entries; a Hypothesis suite generates configurations and
  compares the real policy with independent expectations; and an estate run
  over every repository's default branch agrees with the rollout's own
  validator on the clauses they share.
- [x] 4.2.14. Ship the report-only dependency-family rule (DF-001 to DF-003 and
      DF-006,
  leynos/concordat#270): relationships the estate has recorded, such as PyO3
  and its build config, maturin and PyO3, and ortho_config with fluent-bundle,
  are checked against the Dependabot configuration from facts collected outside
  policy evaluation. Acceptance: fixtures for a split family, a shadowed group,
  a renamed bridge, nested and optional manifests, an exact-pin tuple, a
  reviewed exception and missing evidence (all indeterminate); negative
  fixtures for unrelated duplicate versions and a pure-Python template; and a
  pilot over cuprum, femtologging, tei-rapporteur and netsuke. Derived-input
  equality (DF-004) and bound relaxation (DF-005) are follow-on work.
- [ ] 4.2.15. Ship the nested-cargo guard rails (DF12-109): checks that keep
      nested and
  fixture `cargo` builds on a warm, shared cache. The first, fixture lockfile
  alignment (NC-001, NC-002, `nested-cargo-fixture-lockfiles`), is shipped: a
  fixture lock resolves only registry packages the workspace lock resolves, and
  a fixture manifest with dependencies is locked. Acceptance: the pinned corpus
  (netsuke before and after #913, rstest-bdd before and after #895) gives the
  expected result for every case. The second, a test's own cargo runs (NC-007,
  NC-008, `nested-cargo-offline-tests`), is shipped at `warning` severity: a
  test-scope spawn carries command-local offline evidence, and a test entry
  point that has a nested build for it to protect runs `cargo fetch --locked`
  first. Acceptance: leynos/whitaker before and after #518 and
  leynos/theoremc's main give the expected result for every case, and the
  fixture-lock package's exemptions do not reach it. Promotion to `error` is a
  separate change made once the estate survey is clean. On 23 November 2026 the
  three clean packages were measured at 0 findings across the estate: fixture
  lockfiles (NC-001, NC-002) and CI wiring (NC-006) already report at `error`
  severity, and fixture manifests (NC-003) was promoted from `warning` to
  `error`. Fixture manifest coverage (NC-003, `nested-cargo-fixture-manifests`)
  is shipped as the third: every standalone manifest with a registry dependency
  is covered by a `cargo` entry of `dependabot.yml`. The nextest configuration
  check (NC-004, NC-005, `nested-cargo-nextest`) is the fourth: where Rust
  tests spawn `cargo` or `rustc`, the configuration serializes them, sets a
  `slow-timeout` and a `global-timeout`, and names each spawning test binary in
  a grouped override. The CI wiring check (NC-006, `nested-cargo-ci-wiring`) is
  the fourth: no workflow sets `CARGO_TARGET_DIR` to a per-run or temporary
  path, and a job that opts out of `setup-rust`'s wrapper export names
  `RUSTC_WRAPPER` itself. The cold-build check (NC-009, NC-010,
  `nested-cargo-cold-build`) follows, shipped at `warning` severity: a
  test-scope command that compiles must not build into a private target
  directory (NC-009), and a test source that compiles in a timed test must have
  a preparation declared outside it (NC-010): a nextest setup script covering
  it, a named preparation test in its crate, or a call to a preparation gate in
  its crate, with the names configurable. Acceptance: rstest-bdd before and
  after #916 (the three tests of #910 report, and the head reports none of
  them), the ortho-config per-scenario target before its fix (reported as
  indeterminate, because the value comes from another file), netsuke after #913
  and #939 and a clean repository give the expected result for every case.
- [x] 4.2.16. Ship the test-builds check (NC-011, NC-012, NC-013,
  `nested-cargo-test-builds`, DF12-109) at `warning` severity: every function
  in test scope that owns a real compile is declared in
  `.concordat-nested-builds.toml` with what the build is the test of and the
  warm-up that pays for it (NC-011); a build of the test infrastructure itself
  is never acceptable and cannot be exempted (NC-012); a declared warm-up must
  resolve to a Makefile goal before `test`, a nextest setup script or an
  existing function (NC-013). Acceptance: the package's Rego suite and the
  reader's unit tests cover a declared builder, an undeclared spawn, a
  harness-only builder, a scratch crate that uses the harness, a trybuild
  suite, an unreadable spawn and a stale declaration.
- [x] 4.2.17. Ship the consumer declaration clause (FC-001,
  `rust-consumer-compatibility`, DF12-156): every publicly distributed Rust
  library declares `[package.metadata.df12.consumer]` and `rust-version`, as a
  warning. Acceptance: behaviour scenarios cover compliant, internal, mixed,
  undeclared and excepted repositories through the CLI.
- [ ] 4.2.18. Require the shared fresh-consumer check on pull requests, weekly
      and
  before publishing (FC-002, FC-003, DF12-156), once the action has merged.
- [x] 4.2.19. Ship the pull-request run cancellation rule (RC-001, RC-002,
  `pr-run-cancellation`, leynos/concordat#388): every workflow triggered by
  `pull_request` or `pull_request_target` has a cancelling `concurrency` block,
  at workflow level or on every job not disabled with `if: false`, and each
  cancelling group names the pull request through
  `github.event.pull_request.number` or `github.head_ref`. An unreadable
  workflow, trigger or concurrency block is indeterminate rather than a pass;
  exemptions name an exact workflow, or a repository, with a rationale and a
  review trigger. Acceptance: the package's Rego suite covers the reference
  shape, the job-level and reusable-caller shapes, every trigger spelling, each
  non-cancelling value including an expression the declared event proves false,
  indeterminate evidence and both exemption kinds; both this rule and
  `main-owned-codescene-coverage` are evaluated over one checkout to hold the
  reconciliation with the main-only publisher; the BDD scenarios drive the real
  policy through `concordat artefact rule run`; and an estate survey populates
  the Ubicloud subset before promotion. Shipped at `warning` severity, with the
  `severity` parameter raising it to `error`.
- [x] 4.2.20. Require a per-run group for non-pull-request runs (RC-002, amends
  leynos/concordat#388): a workflow that also runs on `push`, a schedule or a
  dispatch carries `github.run_id` in its cancelling group. A shared
  `github.ref` fallback lets GitHub replace a pending run for an earlier push to
  `main`, so an intermediate commit gets no run. The reference group falls
  back from `github.event.pull_request.number` to `github.run_id`. Acceptance:
  Rego tests cover the run-id fallback, a bare ref fallback, no fallback, a
  quoted literal, a pull-request-only workflow, a job-level group and an
  exemption.
- [ ] 4.2.21. Ship the Dependabot governance rule packages (DB-001 to DB-004):
  manifest-scan sensor diffing package roots against `dependabot.yml` entries,
  cooldown policy checks (tiered for semver ecosystems, `default-days` for
  non-semver), pinned shared auto-merge workflow verification, and detection of
  lockfile-wide audit steps gating Dependabot pull requests paired with a
  scheduled-audit presence check. Acceptance: fixtures reproducing the estate
  defects (uncovered workspace member, deadlocking audit gate) raise findings,
  and mutations patch `dependabot.yml` and deploy the canonical workflows.
  Fixtures whose auto-merge or scheduled-audit workflow references the shared
  workflow by a branch (e.g., `@main`) or a mutable tag (e.g., `@latest`) are
  flagged non-compliant; a commit SHA passes, and a tag passes only when an
  immutable-tag mechanism is explicitly verified. Semantic-version and
  major-version tags do not pass automatically.
- [ ] 4.2.22. Ship the mutation-testing rule package (MT-001): sensors for the
  scheduled workflow calling the pinned shared mutation-testing workflow
  without being merge-blocking; the mutation deploys the canonical workflow.
  Acceptance: a repository without mutation testing raises the finding and the
  deployed workflow passes `act` validation. Fixtures pinning the shared
  mutation-testing workflow to a branch or mutable tag raise the finding; a
  commit SHA passes, and a tag passes only when an immutable-tag mechanism is
  explicitly verified. Semantic-version and major-version tags do not pass
  automatically.

### 4.3. Enforce licensing integrity and toolchain baselines

Deliver the Licensing Integrity and Toolchain Baseline audit domains (design
document Sections 3.1.2 and 3.1.3): licence presence, currency, and
declared-licence consistency for every repository, language toolchain floors
pinned to the `leynos/agent-template-python` and `leynos/agent-template-rust`
templates, and the language-independent question of how a consumed tool arrives
at all. Each check ships as a lint rule package under `canon/lint-rules/` per
the Section 2.1.2 format.

- [ ] 4.3.1. Ship the licensing rule packages (LC-001 to LC-003): root `LICENSE`
  presence, copyright year matched against the latest commit's committer year,
  and SPDX identity of each `LICENSE` cross-referenced against manifest and
  README declarations under the nearest-ancestor rule. Acceptance: fixtures for
  a missing `LICENSE`, a stale year range, and a manifest declaring a different
  licence from its governing `LICENSE` each raise the intended finding; the
  LC-002 mutation extends the year range, and LC-001 degrades to a tracking
  issue when no manifest names a licence. The LC-002 year comparator and the
  LC-003 nearest-ancestor resolver carry Hypothesis property tests for the
  invariants in Section 3.1.4 (totality and monotonicity of resolution, LC-002
  mutation idempotence), with mutmut confirming the properties bite.
- [ ] 4.3.2. Build the Python applicability sensor and vendor the
  `agent-template-python` baseline: enumerate `*.py` files, `pyproject.toml`
  manifests, Python-invoking workflow steps, and Ansible plugin directories;
  extract the template's ruff and pylint baselines at a pinned tag into
  rule-package data. Acceptance: fixtures modelling incidental Python (a Rust
  repository with helper scripts, a Python-implemented GitHub Action, an
  Ansible collection) are all detected as in scope, and the vendored baseline
  regenerates deterministically from the pinned tag.
- [ ] 4.3.3. Ship the Python formatting and linting rule packages (PY-001 to
  PY-005): ruff format and check wiring bound into the format and lint gates,
  pylint present in the lint gate, and both configurations matching or
  exceeding the vendored template baseline. Acceptance: fixtures with a missing
  format target, a soft-skipped lint step, a disabled template rule, and an
  over-broad ignore list each raise findings; mutations patch the configuration
  without disturbing comments.
- [ ] 4.3.4. Ship the Python documentation, version-floor, and tooling rule
      packages
  (PY-006 to PY-010): interrogate at `fail-under = 100`, a `requires-python`
  floor of at least 3.12, version declarations reconciled against that floor
  (scalar declarations equal the floor; every matrix entry sits at or above the
  floor, which need not itself appear), and pytest-xdist and ty wiring with the
  exemption path honoured. Acceptance: a fixture declaring 3.11 in CI against a
  3.12 manifest floor raises PY-008 naming the divergent file, while fixtures
  whose CI matrix tests 3.12 and 3.13, and whose matrix begins at 3.13, both
  raise nothing against a `requires-python >=3.12` floor; an exempted fixture
  downgrades PY-009 to `note`. The PY-008 version-reconciliation comparator
  carries Hypothesis property tests for the floor and matrix invariants of
  Section 3.1.4 (including the metamorphic relations: a version above the floor
  never becomes a finding, a version below it always does).
- [x] 4.3.5. Ship the Markdown formatting rule package (PD-002 to PD-006): `fmt`
  and `check-fmt` call `mdtablefix` and `markdownlint-cli2` directly over the
  Git-selected Markdown set, `.markdownlint-cli2.jsonc` carries the estate
  baseline, and CI lints Markdown through the pinned
  `DavidAnson/markdownlint-cli2-action`. Acceptance: fixtures for the
  `mdformat-all` wrapper, missing select flags, soft-skipped tools, drifted
  configuration, and shell-installed CI linting each raise findings; the
  canonical `.markdownlint-cli2.jsonc` ships under `canon/lint/markdown/`.
  Progress: shipped audit-only as `markdown-formatting-baseline` with a Rego
  sensor, generated fixtures, policy tests, and envelope selection by the
  manifest's declared `sensor.input` kind; mutations remain open.
- [x] 4.3.6. Ship the spelling configuration rule package (PD-007 to PD-013),
      from
  issue #118 as revised by typos-config-builder 0.1.x: the spelling target runs
  the pinned `gate` at or above the floor release, bindingly; no legacy pins,
  helper targets, or vendored machinery remain; CI neither runs Typos directly
  nor drift-checks `typos.toml`; the builder's cache is ignored; and
  `typos.local.toml` declares schema 1; and `AGENTS.md` carries the builder's
  canonical spelling block. Acceptance: compliant and noncompliant generated
  fixtures for every check, each clause mutation-proved in both directions, and
  live runs over `leynos/cuprum` (compliant), a `v0.1.1` repository, and a
  pre-release drift-check repository.
- [x] 4.3.7. Ship the uv gate rule package (UV-001 to UV-007), from the uv
      hardening
  programme: the vendored `uv_gate.py` is a canonical copy; nothing overrides
  its cache; recipes reach uv only through it; `uv.lock` is committed; no
  recipe refreshes, upgrades, locks, purges, or retries outside a maintenance
  target; tool specs and Git dependencies are pinned, with a release tag
  accepted for typos-config-builder as the spelling baseline requires.
  Acceptance: compliant and noncompliant generated fixtures for every check,
  each clause mutation-proved, and the behavioural tests running the real
  policy over a checkout that vendors the canonical helper.
- [x] 4.3.8. Ship the documentation-presence rule package (DG-001, DG-002),
      from the
  interrogate roll-out (DF12-104): a command `make lint` reaches runs
  interrogate at 100 over every owned Python file, with no relaxing flag or
  exclusion beyond test data and vendored trees, and the run is exact (verbose
  level 2 and a failure on any `MISSED` row). Acceptance: compliant and
  noncompliant generated fixtures for every check, and behavioural tests
  running the real policy over generated checkouts.
- [x] 4.3.9. Extend the documentation-presence package to Rust (DG-003,
      DG-004), from
  the `missing_docs` roll-out (DF12-103): every owned library crate denies
  `missing_docs` (own table, inherited workspace table or crate-root attribute,
  with a reasoned crate-root `expect` accepted for generated items), and a
  clippy run is reachable from `make lint`. Acceptance: compliant and
  noncompliant generated fixtures for every check, and unit tests for the Rust
  facts the envelope records.
- [x] 4.3.10. Ship the YAML lint rule package (YL-001 to YL-005), from
      DF12-101: the
  `lint` gate runs `yamllint --strict` over the Git-tracked YAML and actionlint
  bindingly; the estate yamllint base is present verbatim and the local
  configuration only extends it; `.github/actionlint.yaml` declares the estate
  runner labels; and CI installs the tools through the pinned
  `install-yaml-lint` action with no hand-rolled install. Acceptance: compliant
  and noncompliant generated fixtures for every check, and the estate survey
  recorded with the rollout. Progress: shipped audit-only as
  `yaml-lint-baseline`; mutations remain open.
- [ ] 4.3.11. Ship the Rust formatting and linting rule packages (RT-001 to
      RT-005):
  rustfmt wiring and template-matched configuration, clippy presence with
  `[lints]` entries at the template level or stricter, and Whitaker presence
  delegating gate bindingness to `rust-makefile-baseline`. Acceptance: fixtures
  with drifted `rustfmt.toml` keys and a downgraded `[lints]` entry each raise
  findings; mutations restore the canonical values comment-preservingly.
- [x] 4.3.12. Ship the Rust build-defaults rule package (RT-008, RT-009, RT-017,
  RT-018) as `rust-build-defaults`, audit-only: the parallel `rustc` frontend
  and the mold linker as defaults, the `rustflags` sources held equal because
  Cargo replaces one with another rather than merging them, and the Cranelift
  codegen backend either configured for the development profile or refused by a
  recorded exception naming the pinned toolchain channel. BD-001 to BD-006 read
  only the files Cargo and rustup auto-discover, because a repository whose
  flags live behind an opt-in Make target has no `.cargo/config.toml` and fails
  on that alone.
- [x] 4.3.13. Extend `rust-build-defaults` to the builds that replace its
      defaults
  (RT-019 to RT-021, BD-007 to BD-009): coverage paths and dev-profile release
  builds select LLVM where Cranelift is the default, and Makefile gate recipes
  and direct cargo workflow steps that assign `RUSTFLAGS` restate the fast
  flags. The envelope now carries the `makeutil` report and decoded workflows
  (ADR-003).
- [x] 4.3.14. Ship the Rust toolchain policy rule (RT-022 to RT-027, DF12-102):
      the
  `rust-toolchain-policy` package pins the channel exactly, keeps a nightly
  within a 56-day window, requires a Dependabot `rust-toolchain` entry, and
  requires a declared MSRV to be exercised by CI. RT-006 stays until RT-023 is
  live estate-wide, then a separate change retires it.
- [x] 4.3.15. Flag dated toolchain literals that bypass the pin (RT-028, #356):
      no
  workflow or root `Makefile` restates a dated nightly instead of reading
  `rust-toolchain.toml`, unless the date is bound to a named variable or
  workflow `env` entry to declare the pin deliberately separate. The clause
  ships at `warning` severity so the estate can be surveyed first.
- [x] 4.3.16. Ship the prover tooling rule (PT-001 to PT-005, DF12-102): the
  `rust-prover-tooling` package holds a repository that uses Kani or Verus to
  one `rust-prover-tools` pin, installation in CI only through the shared
  `install-prover-tools` action pinned by SHA, no local installer scripts and
  no tests of installation, with exceptions recorded as data in `.concordat`.
  Acceptance: over the estate's main branches it reads the repositories the
  survey script reads as done as compliant, the one with local installers as
  noncompliant, and the excepted one as compliant. PT-006 then added that proof
  code is run in CI (version 0.2.0), found by parsing Rust sources; over the
  estate's main branches it reads netsuke's Verus proofs as unrun and every
  other repository with proof code as run.
- [x] 4.3.17. Ship the duplication gate scope rule (NS-001 to NS-004,
      DF12-104): the
  `python-duplication-gate` package holds a repository that configures
  `df12-duplication` to an uncapped scan (`top = 0`), no selected test tree and
  roots that each select Python files, with none of it waivable. Acceptance:
  over the estate's main branches it reads the repositories with `top = 0` and
  excluded test trees as compliant and those with a positive `top` as
  noncompliant.
- [x] 4.3.18. Ship the Rust test environment rule (TE-001 to TE-004): the
  `rust-test-environment` package holds each workspace member's Clippy
  configuration to disallowing `std::env::set_var`, `remove_var` and
  `set_current_dir` and the wrapper crates' entry points, allows only a
  site-level `#[expect(.., reason = "..")]` as suppression, and rejects
  configuration that lowers the lint, with none of it waivable. Acceptance: the
  audit reads a guarded workspace with sanctioned sites as compliant, and a
  missing entry, an `allow`, a crate-level `expect` and a lints-table `allow`
  as noncompliant.
- [x] 4.3.19. Ship the gate workspace coverage rule (GC-001): the
  `gate-workspace-coverage` package holds the commands a Rust gate runs for
  `cargo clippy`, `cargo nextest run`, `cargo test` (and its doctests) and
  Whitaker to selecting every workspace member, naming the narrowing commands
  and the prose examples that show them, exempting a crate only by name with a
  rationale and a review trigger, and reporting commands it cannot place as
  indeterminate. It ships at `warning` severity. Acceptance: the audit reads a
  gate that spells out `--workspace` for each tool as compliant, and a bare
  command in a root-package workspace, a `-p` list that misses a member,
  `default-members` narrowing, Whitaker's own `--all` and a CI matrix whose
  every entry narrows as noncompliant.
- [x] 4.3.20. Ship the Whitaker exclusions rule (WX-001 to WX-003; DF12-121):
      the
  `whitaker-exclusions` package holds every `excluded_*` key in a `dylint.toml`
  to carrying a reason, keeps a whole-crate exclusion of a governed crate to a
  named decision with a reason and a review trigger, and reports an exclusion
  that names nothing as stale. It ships at `warning` severity. Acceptance: the
  audit reads a path exclusion with a comment as compliant, and an uncommented
  one, femtologging's three whole-crate exclusions and a stale crate name as
- [x] 4.3.21. Ship the Rust lint tables rule (LT-001 to LT-004; DF12-121): the
  `rust-lint-tables` package holds every Cargo package a repository owns,
  whether a workspace designed as one, one grown from a single crate, or a
  standalone PyO3 extension, to the canon baseline in `data/baseline.toml`,
  `unsafe_code` forbidden except for named boundary crates with a Miri command
  and an ADR. It ships at `warning` severity. Acceptance: the audit reads a
  workspace whose members all inherit the baseline as compliant, and a member
  without `[lints] workspace = true`, a root package that does not opt in,
  femtologging's four-lint extension table and a boundary crate without Miri as
  noncompliant.
- [x] 4.3.22. Ship the gate lint coverage rule (LC-001 to LC-004; DF12-121): the
  `gate-lint-coverage` package holds a Rust repository's lint gate, per Cargo
  surface, to Clippy and Whitaker checking all targets and every feature, every
  lint command denying warnings, and `make lint` reaching `cargo doc --no-deps`
  over every library with `RUSTDOCFLAGS` denying warnings. A lane list built by
  a script is indeterminate, not interpreted. It ships at `warning` severity.
  Acceptance: the audit reads a gate that checks everything as compliant, and a
  Clippy without `--all-targets`, a missing feature lane, a command that does
  not deny warnings and a gate with no `cargo doc` as noncompliant, for a
  designed workspace, a grown one and a Python extension.
- [ ] 4.3.23. Ship the remaining Rust toolchain and acceleration rule packages
      (RT-006,
  RT-007, RT-010, RT-011): nightly pins no older than one year, required
  toolchain components, Polonius-next for application-only repositories, and
  nextest via the canonical `TEST_CMD` fallback. Acceptance: fixtures for a
  stale nightly, a missing `rust-analyzer` component, and a binary-only crate
  without Polonius-next each raise findings; RT-006 opens a tracking issue
  rather than patching the pin, and the RT-011 mutation reuses the QG-004
  Makefile patch. The RT-006 nightly-age comparator carries a Hypothesis
  property test asserting the one-year boundary of Section 3.1.4.
- [ ] 4.3.24. Ship the `rust-build-defaults` mutations (actuators). The package
      is
  audit-only today: comment-preserving TOML patches adding the flags, the
  Linux-only linker table, and the backend configuration are a separate change,
  and the exception clause has no mutation at all because recording one
  requires a measurement rather than an edit.
- [ ] 4.3.25. Ship the compiler-cache rule packages (RT-012 to RT-016), per
  [RFC 0002](rfcs/rfc-0002-sccache-configuration-ruleset.md): every compiling
  Rust job carries a configured backend and an action-exported wrapper; the
  `setup-rust` pin is one SHA across same-tree references and not one of a
  named set known to export neither half, with a uniformly unknown pin reported
  as an explicit indeterminate rather than a pass; a statistics step runs after
  the build through `SCCACHE_PATH`, including on failure; each cache key family
  has exactly one writer per workflow; and sccache is not installed into a job
  that compiles nothing. Sequenced after RT-011 because it extends the same
  family over the workflow-text sensor that QG-002 to QG-004 introduce, and
  reuses the comment-preserving patching those items establish. Acceptance:
  fixtures `compiling-job-no-backend`, `known-bad-pin`, `stats-on-success-only`,
  `two-writers-one-key`, and `non-compiling-job-installs-sccache` each raise
  the intended finding, `uniform-unknown-pin` reports indeterminate, and
  `sccache-dir-owned`, `twelve-identical-pins`, `stats-always`,
  `two-keys-two-writers`, `caller-side-absolute-path`, and
  `non-compiling-job-opts-out` raise nothing; the mutation narrowing the
  backend predicate to `SCCACHE_GHA_ENABLED` alone makes `sccache-dir-owned`
  raise, and the mutation replacing the compiling-fact scope with an event-name
  guard stops `release-job-binstall-dry-run` raising. Actuators add the backend
  variable, repin, append the statistics step, and disable the surplus cache
  writer, each comment-preservingly; the wrapper line is never added, because
  setting it caller-side by bare name is the whitaker #409 defect. The
  wrapper-naming clause remains CI-016 rather than taking a new identifier. The
  RT-013 pin comparator and the RT-015 writer count carry Hypothesis property
  tests for the invariants in Section 6 of RFC 0002: both verdicts are
  invariant under permutation, one distinct SHA never yields divergence, and
  the three RT-013 classes are total and disjoint.
- [x] 4.3.26. Ship the TA-001 audit as `tool-acquisition` (DF12-124), the first
  package of the tool-acquisition family in
  [RFC 0001](rfcs/rfc-0001-binary-only-tool-installation-in-ci.md): a command
  whose command word is `cargo install` and that names a tool to consume, in a
  workflow, composite action, Makefile or script, is reported with the
  shared-actions action that replaces it (`install-nixie`, `install-mdtablefix`,
  `install-makeutil`, `install-nfpm`, or `install-tool` and `cargo binstall`
  otherwise); a handwritten `cargo binstall` of a tool with its own action is
  reported too. It ships at `warning` severity and leaves Whitaker (QG-002) and
  the provers (PT-002) to their rules. Acceptance: an indented, chained install
  raises, an `echo` of the text and `cargo install --path .` raise nothing, and
  re-anchoring the sensor at column zero or dropping quote masking fails the
  Rego suite. TA-002 and TA-003 remain open in the item below.
- [x] 4.3.27. Ship TA-004 in `tool-acquisition` (DF12-124): a step that installs
  `cargo-binstall` by `cargo-bins/cargo-binstall`, `taiki-e/install-action`,
  `cargo binstall cargo-binstall` or a fetched installer is reported, naming
  `setup-rust` and `install-binstall` as the routes. Acceptance: the shared
  actions raise nothing, and the Rego suite covers each reported route.
- [x] 4.3.28. Ship TA-005 in `tool-acquisition`
  ([#487](https://github.com/leynos/concordat/issues/487)): a workflow or
  composite-action step that installs Mermaid CLI, directly or on demand, is an
  error that names `install-nixie` and `nixie --renderer merman`. Acceptance:
  an install beside `install-nixie` still raises; unrelated Puppeteer tests do
  not; and a justified exception covers its own step and no second one.
- [ ] 4.3.29. Ship the tool-acquisition rule packages (TA-001 to TA-003), per
  [RFC 0001](rfcs/rfc-0001-binary-only-tool-installation-in-ci.md): a
  continuous integration job never builds a tool it merely consumes; a release
  archive is verified by a digest computed from the downloaded bytes and
  compared with the publisher's sidecar before the bytes are executed or
  extracted; and a pin is a commit SHA or an exact version rather than a branch
  or a bare tag. This is a new toolchain-baseline family because acquisition
  mode is language-independent and no existing prefix covers it. Sequenced
  after RT-011 for the same reason as RT-012 to RT-016, and after QG-002 and
  QG-003, whose pinned-release install sensor it generalizes. Acceptance:
  fixtures `cargo-install-consumed-tool`, `indented-chained-cargo-install`,
  `digest-after-execution`, and `uses-branch-ref` each raise the intended
  finding, while `install-tool-pinned-archive`, `echo-mentions-cargo-install`,
  `digest-before-execution`, and `uses-sha-ref`, which pins a full forty-hex
  SHA, raise nothing; re-anchoring the sensor at column zero stops
  `indented-chained-cargo-install` raising, replacing command-word tokenization
  with a substring match makes `echo-mentions-cargo-install` raise, and
  removing the digest-ordering predicate stops `digest-after-execution`
  raising. TA-001 and TA-002 have no automatic actuator and open a tracking
  issue naming the `install-tool` manifest entry to add, because the entry
  needs a fact about published archives that the sensor cannot obtain; TA-003
  repins from canon data comment-preservingly. The TA-003 pin-form predicate
  and the TA-002 digest-ordering predicate carry Hypothesis property tests for
  the invariants in Section 6 of RFC 0001: acceptance is total, a full
  forty-hex SHA always passes while every proper prefix of it always fails, and
  the ordering verdict is invariant under unrelated intervening steps.
