"""Locate a canon lint-rule package, read its manifest, and choose its input.

Three questions about a rule package, none of them about evaluating one: where
its policy lives, what its manifest declares, and which policy-input envelope
it is audited over. `runner` answers the fourth — what Conftest made of that
envelope — and imports this module for the rest.

The envelope choice is the part with teeth. A package reads facts of one shape
and its policy expects that shape; hand it another and the policy does not
degrade, it answers confidently about a document it was never written for.
There is therefore no default, only the two routes below and a refusal.
"""

from __future__ import annotations

import datetime as dt
import functools
import importlib.resources
import pathlib
import re
import types
import typing as typ

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from concordat.errors import OperationalRuleError

from .codescene_coverage_envelope import (
    ENVELOPE_KIND as COVERAGE_ENVELOPE_KIND,
)
from .codescene_coverage_envelope import CoverageEnvelope
from .dependabot_envelope import ENVELOPE_KIND as DEPENDABOT_ENVELOPE_KIND
from .dependabot_envelope import DependabotEnvelope
from .dependency_family_envelope import ENVELOPE_KIND as FAMILY_ENVELOPE_KIND
from .dependency_family_envelope import DependencyFamilyEnvelope
from .dev_build_envelope import ENVELOPE_KIND as DEV_BUILD_ENVELOPE_KIND
from .dev_build_envelope import DevBuildEnvelope, build_dev_build_envelope
from .documentation_envelope import (
    ENVELOPE_KIND as DOCUMENTATION_ENVELOPE_KIND,
)
from .documentation_envelope import (
    DocumentationEnvelope,
    build_documentation_envelope,
)
from .duplication_gate_envelope import (
    ENVELOPE_KIND as DUPLICATION_GATE_ENVELOPE_KIND,
)
from .duplication_gate_envelope import (
    DuplicationGateEnvelope,
    build_duplication_gate_envelope,
)
from .envelope import (
    BUILD_DEFAULTS_ENVELOPE_KIND,
    ENVELOPE_KIND,
    BuildDefaultsEnvelope,
    PolicyEnvelope,
    build_build_defaults_envelope,
    build_envelope,
    log_undecodable_workflow,
)
from .fs_probe import probe_file
from .gate_scope_envelope import ENVELOPE_KIND as GATE_SCOPE_ENVELOPE_KIND
from .gate_scope_envelope import build_gate_scope_envelope
from .lint_coverage_envelope import ENVELOPE_KIND as LINT_COVERAGE_ENVELOPE_KIND
from .lint_coverage_envelope import (
    LintCoverageEnvelope,
    build_lint_coverage_envelope,
)
from .lint_tables_envelope import ENVELOPE_KIND as LINT_TABLES_ENVELOPE_KIND
from .lint_tables_envelope import LintTablesEnvelope, build_lint_tables_envelope
from .makefile_observed import inspect_makefile_observed
from .markdown_envelope import (
    DEFAULT_MARKDOWNLINT_ACTION,
    MarkdownEnvelope,
    build_markdown_envelope,
    with_action_pins,
)
from .markdown_envelope import ENVELOPE_KIND as MARKDOWN_ENVELOPE_KIND
from .nested_cargo_registry import BY_KIND as NESTED_CARGO_BY_KIND
from .nested_cargo_registry import BY_PACKAGE as NESTED_CARGO_BY_PACKAGE
from .nested_cargo_registry import NestedCargoEnvelope
from .parameter_blind_envelopes import (
    coverage_envelope,
    dependabot_envelope,
    dependency_family_envelope,
)
from .pr_run_cancellation_envelope import (
    ENVELOPE_KIND as PR_RUN_CANCELLATION_ENVELOPE_KIND,
)
from .pr_run_cancellation_envelope import (
    build_rule_envelope as _pr_run_cancellation_envelope,
)
from .prover_tooling_envelope import (
    ENVELOPE_KIND as PROVER_TOOLING_ENVELOPE_KIND,
)
from .prover_tooling_envelope import (
    build_prover_tooling_envelope,
)
from .prover_tooling_types import ProverToolingEnvelope
from .rust_gating import has_governed_surface
from .rust_sources import has_rust_sources
from .spelling_envelope import (
    DEFAULT_VENDORED_PATTERNS,
    SpellingEnvelope,
    build_spelling_envelope,
)
from .spelling_envelope import ENVELOPE_KIND as SPELLING_ENVELOPE_KIND
from .test_environment_envelope import (
    ENVELOPE_KIND as TEST_ENVIRONMENT_ENVELOPE_KIND,
)
from .test_environment_envelope import (
    TestEnvironmentEnvelope,
    build_test_environment_envelope,
)
from .test_parallelism_envelope import ENVELOPE_KIND as TEST_PARALLELISM_ENVELOPE_KIND
from .test_parallelism_envelope import (
    ParallelismEnvelope,
    build_test_parallelism_envelope,
)
from .toolchain_policy_envelope import (
    ENVELOPE_KIND as TOOLCHAIN_POLICY_ENVELOPE_KIND,
)
from .toolchain_policy_envelope import (
    ToolchainPolicyEnvelope,
    build_toolchain_policy_envelope,
)
from .uv_gate_envelope import (
    ENVELOPE_KIND as UV_GATE_ENVELOPE_KIND,
)
from .uv_gate_envelope import (
    build_uv_gate_envelope,
)
from .whitaker_exclusions_envelope import (
    ENVELOPE_KIND as WHITAKER_EXCLUSIONS_ENVELOPE_KIND,
)
from .whitaker_exclusions_envelope import (
    WhitakerExclusionsEnvelope,
    build_whitaker_exclusions_envelope,
)
from .whitaker_provisioning_envelope import (
    ENVELOPE_KIND as PROVISIONING_ENVELOPE_KIND,
)
from .whitaker_provisioning_envelope import (
    ProvisioningEnvelope,
    build_whitaker_provisioning_envelope,
)
from .yaml_lint_envelope import ENVELOPE_KIND as YAML_LINT_ENVELOPE_KIND
from .yaml_lint_envelope import YamlLintEnvelope, build_yaml_lint_envelope

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .action_pins import PinResolver
    from .gate_scope_envelope import GateScopeEnvelope
    from .pr_run_cancellation_envelope import PrRunCancellationEnvelope

type RuleEnvelope = (
    PolicyEnvelope
    | BuildDefaultsEnvelope
    | DevBuildEnvelope
    | NestedCargoEnvelope
    | MarkdownEnvelope
    | CoverageEnvelope
    | DependabotEnvelope
    | DependencyFamilyEnvelope
    | SpellingEnvelope
    | ProvisioningEnvelope
    | DocumentationEnvelope
    | DuplicationGateEnvelope
    | TestEnvironmentEnvelope
    | ToolchainPolicyEnvelope
    | YamlLintEnvelope
    | ProverToolingEnvelope
    | PrRunCancellationEnvelope
    | GateScopeEnvelope
    | LintTablesEnvelope
    | LintCoverageEnvelope
    | WhitakerExclusionsEnvelope
    | ParallelismEnvelope
)
type EnvelopeResolver = cabc.Callable[[str, pathlib.Path], RuleEnvelope]

_yaml = YAML(typ="safe")


def _resolve_rule_packages_dir() -> pathlib.Path:
    """Return the canon lint-rule tree, whether installed or run from source.

    A wheel ships the policies inside the package at ``concordat/canon/
    lint-rules`` (see the ``concordat.canon`` package-data mapping in
    ``pyproject.toml``), reachable via ``importlib.resources``. A source
    checkout keeps them in the sibling ``platform-standards`` tree, so that
    layout is used as a fallback.

    Returns
    -------
    pathlib.Path
        Directory containing the canon lint-rule packages.
    """
    packaged = importlib.resources.files("concordat") / "canon" / "lint-rules"
    if isinstance(packaged, pathlib.Path) and packaged.is_dir():
        return packaged
    source = (
        pathlib.Path(__file__).resolve().parents[2]
        / "platform-standards"
        / "canon"
        / "lint-rules"
    )
    if source.is_dir():
        return source
    return pathlib.Path(str(packaged))


@functools.lru_cache(maxsize=1)
def _rule_packages_dir() -> pathlib.Path:
    """Return the cached canon lint-rule tree."""
    return _resolve_rule_packages_dir()


# A rule package is one canonical name: lower-case ASCII words joined by
# single hyphens. Anything else — a separator, a dot segment, punctuation — is
# refused before it can be joined to a path.
_RULE_ID_PATTERN: typ.Final = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _validated_rule_id(rule_id: str) -> str:
    """Return *rule_id* if it is a canonical package name, else raise."""
    if not _RULE_ID_PATTERN.fullmatch(rule_id):
        message = (
            f"invalid rule package {rule_id!r}; expected lower-case words "
            "joined by single hyphens"
        )
        raise OperationalRuleError(
            message,
            operation="load-rule-package",
            resource=rule_id,
        )
    return rule_id


def rule_package_dir(rule_id: str) -> pathlib.Path:
    """Return the rule package directory for *rule_id*, or raise if unknown.

    The identifier is validated before it is joined to a path, and the joined
    path is then confirmed to stay under the packages root. The pattern alone
    already excludes traversal, but the containment check means a future
    loosening of the pattern cannot silently reach outside the root.

    The packages root is resolved here rather than at import, so a missing or
    unreadable rule tree fails when a rule is run rather than when the module
    is imported — importing the CLI should not depend on the policy tree.

    Returns
    -------
    pathlib.Path
        Directory containing the requested rule package.

    Raises
    ------
    OperationalRuleError
        If *rule_id* is invalid or its package directory is unavailable.
    """
    # Validation first: a malformed identifier is a local error, and must not
    # cost the packages-root lookup (which touches the filesystem) to reject.
    validated = _validated_rule_id(rule_id)
    packages_root = _rule_packages_dir()
    rule_dir = packages_root / validated
    root = packages_root.resolve()
    candidate = rule_dir.resolve()
    if not candidate.is_relative_to(root):
        message = f"rule package {rule_id!r} resolves outside {root}"
        raise OperationalRuleError(
            message,
            operation="load-rule-package",
            resource=rule_id,
        )
    if not (rule_dir / "policy").is_dir():
        message = f"unknown rule package {rule_id!r}; expected {rule_dir}/policy"
        raise OperationalRuleError(
            message,
            operation="load-rule-package",
            resource=rule_id,
        )
    return rule_dir


def rule_manifest(rule_dir: pathlib.Path) -> dict[str, object]:
    """Return the rule package's parsed manifest, or an empty mapping.

    Returns
    -------
    dict[str, object]
        The parsed `rule.yaml`, or `{}` when the package ships none. Values
        are narrowed by each caller after its own shape check rather than
        handed out as `Any`, which would let a malformed manifest reach the
        policy as if it were valid.

    Raises
    ------
    OperationalRuleError
        If the rule manifest cannot be read or is not a mapping.
    """
    manifest_path = rule_dir / "rule.yaml"
    # Not `is_file()`. It answers False for a manifest that is absent, for one
    # that is a directory, for a dangling link, and for a path the filesystem
    # refused to describe. Returning `{}` for the last three hands the policy
    # its own baked-in defaults in place of the ones the package declares, and
    # silently loses the `sensor.input` declaration that decides which envelope
    # the package is audited over. That is this change's own subject, one level
    # down. Reported by jm-concordat-176, who fixed it separately on #176.
    probe = probe_file(manifest_path)
    if probe.read_error is not None:
        message = f"cannot read rule manifest {probe.read_error}"
        raise OperationalRuleError(
            message,
            operation="load-rule-manifest",
            resource=manifest_path,
        )
    if not probe.present:
        return {}
    try:
        manifest = _yaml.load(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, YAMLError) as error:
        message = f"cannot read rule manifest {manifest_path}: {error}"
        raise OperationalRuleError(
            message,
            operation="load-rule-manifest",
            resource=manifest_path,
        ) from error
    if not isinstance(manifest, dict):
        message = f"rule manifest {manifest_path} is not a mapping"
        raise OperationalRuleError(
            message,
            operation="load-rule-manifest",
            resource=manifest_path,
        )
    return typ.cast("dict[str, object]", manifest)


def rule_parameters(rule_dir: pathlib.Path) -> dict[str, object]:
    """Return the rule manifest's parameter defaults.

    The policies read their tunables from ``data.parameters``; without this
    the manifest's declared defaults would be inert and only the ``default``
    rules baked into the Rego would ever apply.

    A manifest that cannot be read propagates `_rule_manifest`'s operational
    error unchanged; a manifest that declares no defaults yields none.

    Returns
    -------
    dict[str, object]
        Parameter defaults declared by the rule manifest.
    """
    parameters = rule_manifest(rule_dir).get("parameters")
    if not isinstance(parameters, dict):
        return {}
    defaults = typ.cast("dict[str, object]", parameters).get("defaults")
    if not isinstance(defaults, dict):
        return {}
    return dict(typ.cast("dict[str, object]", defaults))


def _makefile_envelope(
    checkout: pathlib.Path,
    _parameters: cabc.Mapping[str, object] | None = None,
) -> PolicyEnvelope:
    """Build the Makefile envelope, ignoring parameters it does not read.

    The signature matches every other builder so the mappings below can hold
    one callable type. `rust-makefile-baseline` reads its tunables through
    `data.parameters` in the policy rather than while the envelope is built,
    so there is nothing here for the second argument to change.

    Returns
    -------
    PolicyEnvelope
        The `policy-input/rust-makefile-baseline` document for *checkout*.
    """
    envelope = build_envelope(checkout, inspect=inspect_makefile_observed)
    if not (has_rust_sources(checkout) and has_governed_surface(checkout, envelope)):
        _mark_no_rust_sources(envelope)
    return envelope


def _mark_no_rust_sources(envelope: PolicyEnvelope | BuildDefaultsEnvelope) -> None:
    """Make a Cargo-only checkout read as not applicable to the Rust build rules.

    A `Cargo.toml` with no `.rs` source has no Rust build to judge. The builders
    stay pure queries about the manifests; this command boundary decides the
    repository is not Rust and empties the surfaces the policies iterate.
    """
    document = typ.cast("dict[str, typ.Any]", envelope)
    document["cargo"]["surfaces"] = []
    document.pop("cargo_manifest_backends", None)
    document["applicability"]["rust_sources"] = False


def _dev_build_envelope(
    checkout: pathlib.Path,
    parameters: cabc.Mapping[str, object] | None = None,
) -> DevBuildEnvelope:
    """Build the development-build envelope, empty for a checkout with no Rust.

    Returns
    -------
    DevBuildEnvelope
        The `policy-input/rust-dev-build-footprint` document for *checkout*.
    """
    envelope = build_dev_build_envelope(checkout, parameters)
    if not has_rust_sources(checkout):
        envelope["surfaces"] = []
    return envelope


def _build_defaults_envelope(
    checkout: pathlib.Path,
    parameters: cabc.Mapping[str, object] | None = None,
) -> BuildDefaultsEnvelope:
    """Build the build-defaults envelope with observation wired in.

    The builder is a pure query; this is the command boundary that injects the
    timed `makeutil` run and the undecodable-workflow log.

    Returns
    -------
    BuildDefaultsEnvelope
        The `policy-input/rust-build-defaults` document for *checkout*.
    """
    envelope = build_build_defaults_envelope(
        checkout,
        parameters,
        inspect=inspect_makefile_observed,
        report_undecodable=log_undecodable_workflow,
    )
    # The builder never reads a clock; BD-006 ages a recorded measurement
    # against the date the audit ran, so this boundary supplies it.
    envelope["evaluated_on"] = today_provider().isoformat()
    if not (has_rust_sources(checkout) and has_governed_surface(checkout, envelope)):
        _mark_no_rust_sources(envelope)
    return envelope


def _markdown_envelope(
    checkout: pathlib.Path,
    _parameters: cabc.Mapping[str, object] | None = None,
) -> MarkdownEnvelope:
    """Build the Markdown envelope, ignoring parameters it does not read.

    `markdown-formatting-baseline` reads its tunables through
    `data.parameters` in the policy, as `rust-makefile-baseline` does, so the
    second argument exists only to give every builder one callable type.

    Returns
    -------
    MarkdownEnvelope
        The `policy-input/markdown-formatting-baseline` document for
        *checkout*.
    """
    return build_markdown_envelope(checkout, inspect=inspect_makefile_observed)


def utc_today() -> dt.date:
    """Return the current UTC date: the audit's only clock read.

    Returns
    -------
    dt.date
        Today's date in UTC.
    """
    return dt.datetime.now(dt.UTC).date()


# The date provider the toolchain-policy resolver reads. It is the one clock the
# audit has; a test replaces it to make the package path deterministic.
today_provider: cabc.Callable[[], dt.date] = utc_today


def _toolchain_policy_envelope(
    checkout: pathlib.Path,
    parameters: cabc.Mapping[str, object] | None = None,
) -> ToolchainPolicyEnvelope:
    """Build the toolchain-policy envelope, dated by `today_provider`.

    The nightly-age clause needs a "today". The builder never reads a clock, so
    this command boundary supplies one. The window and the accepted Dependabot
    intervals are policy decisions and reach Conftest through
    `data.parameters`; the exception parameters reach the builder.

    Returns
    -------
    ToolchainPolicyEnvelope
        The `policy-input/rust-toolchain-policy` document for *checkout*.
    """
    return build_toolchain_policy_envelope(checkout, parameters, today=today_provider())


def _spelling_envelope(
    checkout: pathlib.Path,
    parameters: cabc.Mapping[str, object] | None = None,
) -> SpellingEnvelope:
    """Build the spelling envelope, scanning for the manifest's vendored paths.

    `spelling-config-baseline` names the legacy machinery it looks for as a
    manifest parameter, so the list can grow without a code change; the
    builder falls back to its own defaults when the manifest sets none.

    Returns
    -------
    SpellingEnvelope
        The `policy-input/spelling-config-baseline` document for *checkout*.
    """
    declared = (parameters or {}).get("vendored_paths")
    patterns = (
        tuple(str(pattern) for pattern in declared)
        if isinstance(declared, list)
        else DEFAULT_VENDORED_PATTERNS
    )
    return build_spelling_envelope(
        checkout, patterns, inspect=inspect_makefile_observed
    )


def _provisioning_envelope(
    checkout: pathlib.Path,
    _parameters: cabc.Mapping[str, object] | None = None,
) -> ProvisioningEnvelope:
    """Build the Whitaker provisioning envelope, ignoring the parameters.

    `whitaker-provisioning` reads its producers and exemptions through
    `data.parameters` in the policy; whether a pinned revision is certified is
    recorded afterwards by `certifying`, at the command boundary. The second
    argument exists only to give every builder one callable type.

    Returns
    -------
    ProvisioningEnvelope
        The `policy-input/whitaker-provisioning` document for *checkout*.
    """
    return build_whitaker_provisioning_envelope(checkout)


class _ParameterBlindBuilder[E](typ.Protocol):
    """A registry builder: the checkout, then manifest parameters it ignores."""

    __name__: str

    def __call__(
        self,
        checkout: pathlib.Path,
        _parameters: cabc.Mapping[str, object] | None = None,
        /,
    ) -> E:
        """Build the envelope for *checkout*."""
        ...


def _observed[E](
    build: cabc.Callable[..., E],
) -> _ParameterBlindBuilder[E]:
    """Adapt a builder that reads no manifest parameters to the registry's type.

    The policies behind these packages read their tunables through
    `data.parameters`, so the second argument exists only to give every
    builder one callable type. The builder runs with the observed Makefile
    inspector, looked up at call time so the command boundary's wiring is what
    a test replaces. The result keeps the builder's name and docstring, which
    the registry checks report.

    Returns
    -------
    _ParameterBlindBuilder
        A resolver taking the checkout and the ignored parameters.
    """

    @functools.wraps(build)
    def resolve(
        checkout: pathlib.Path,
        _parameters: cabc.Mapping[str, object] | None = None,
        /,
    ) -> E:
        """Run the wrapped builder with the observed Makefile inspector."""
        return build(checkout, inspect=inspect_makefile_observed)

    return typ.cast("_ParameterBlindBuilder[E]", resolve)


_uv_gate_envelope = _observed(build_uv_gate_envelope)
_documentation_envelope = _observed(build_documentation_envelope)
_yaml_lint_envelope = _observed(build_yaml_lint_envelope)
_prover_tooling_envelope = _observed(build_prover_tooling_envelope)
_gate_scope_envelope = _observed(build_gate_scope_envelope)
_lint_tables_envelope = _observed(build_lint_tables_envelope)
_lint_coverage_envelope = _observed(build_lint_coverage_envelope)
_test_parallelism_envelope = _observed(build_test_parallelism_envelope)


# The mapping is the complete list rather than the exceptions to a default: a
# package that reads facts of one shape and a policy that expects another
# produces a confident verdict about the wrong document, the failure a
# fail-closed audit exists to avoid; an identifier absent here that declares
# no input kind of its own is refused.
#
# The view is read-only. Package selection is a composition decision, not state
# a caller may reach in and change.
PACKAGE_ENVELOPE_BUILDERS: typ.Final = types.MappingProxyType({
    "rust-makefile-baseline": _makefile_envelope,
    "rust-build-defaults": _build_defaults_envelope,
    "rust-dev-build-footprint": _dev_build_envelope,
    **NESTED_CARGO_BY_PACKAGE,
    "main-owned-codescene-coverage": coverage_envelope,
    "pr-run-cancellation": _pr_run_cancellation_envelope,
    "dependabot-update-shape": dependabot_envelope,
    "dependency-family-contracts": dependency_family_envelope,
    "rust-toolchain-policy": _toolchain_policy_envelope,
    "spelling-config-baseline": _spelling_envelope,
    "uv-gate-baseline": _uv_gate_envelope,
    "documentation-presence": _documentation_envelope,
    "whitaker-provisioning": _provisioning_envelope,
    "yaml-lint-baseline": _yaml_lint_envelope,
    "rust-prover-tooling": _prover_tooling_envelope,
    "python-duplication-gate": build_duplication_gate_envelope,
    "rust-test-environment": build_test_environment_envelope,
    "gate-workspace-coverage": _gate_scope_envelope,
    "rust-lint-tables": _lint_tables_envelope,
    "gate-lint-coverage": _lint_coverage_envelope,
    "whitaker-exclusions": build_whitaker_exclusions_envelope,
    "test-parallelism": _test_parallelism_envelope,
})

# The same builders by the envelope kind they produce, so a package whose input
# is a shape another package already builds can declare it in its own
# `rule.yaml` rather than needing an edit here.
INPUT_KIND_ENVELOPE_BUILDERS: typ.Final = types.MappingProxyType({
    ENVELOPE_KIND: _makefile_envelope,
    BUILD_DEFAULTS_ENVELOPE_KIND: _build_defaults_envelope,
    DEV_BUILD_ENVELOPE_KIND: _dev_build_envelope,
    **NESTED_CARGO_BY_KIND,
    MARKDOWN_ENVELOPE_KIND: _markdown_envelope,
    COVERAGE_ENVELOPE_KIND: coverage_envelope,
    PR_RUN_CANCELLATION_ENVELOPE_KIND: _pr_run_cancellation_envelope,
    DEPENDABOT_ENVELOPE_KIND: dependabot_envelope,
    FAMILY_ENVELOPE_KIND: dependency_family_envelope,
    TOOLCHAIN_POLICY_ENVELOPE_KIND: _toolchain_policy_envelope,
    SPELLING_ENVELOPE_KIND: _spelling_envelope,
    UV_GATE_ENVELOPE_KIND: _uv_gate_envelope,
    DOCUMENTATION_ENVELOPE_KIND: _documentation_envelope,
    PROVISIONING_ENVELOPE_KIND: _provisioning_envelope,
    YAML_LINT_ENVELOPE_KIND: _yaml_lint_envelope,
    PROVER_TOOLING_ENVELOPE_KIND: _prover_tooling_envelope,
    DUPLICATION_GATE_ENVELOPE_KIND: build_duplication_gate_envelope,
    TEST_ENVIRONMENT_ENVELOPE_KIND: build_test_environment_envelope,
    GATE_SCOPE_ENVELOPE_KIND: _gate_scope_envelope,
    LINT_TABLES_ENVELOPE_KIND: _lint_tables_envelope,
    LINT_COVERAGE_ENVELOPE_KIND: _lint_coverage_envelope,
    WHITAKER_EXCLUSIONS_ENVELOPE_KIND: build_whitaker_exclusions_envelope,
    TEST_PARALLELISM_ENVELOPE_KIND: _test_parallelism_envelope,
})


def _declared_input_kind(rule_dir: pathlib.Path) -> str | None:
    """Return the envelope kind the package manifest declares, if any.

    Returns
    -------
    str | None
        The declared `sensor.input` kind, or ``None`` when the manifest
        declares none.
    """
    manifest = rule_manifest(rule_dir)
    sensor = manifest.get("sensor")
    if not isinstance(sensor, dict):
        return None
    declared = typ.cast("dict[str, object]", sensor).get("input")
    return declared if isinstance(declared, str) else None


def _unresolvable_package_message(rule_id: str, declared: str | None) -> str:
    """Return the diagnostic for a package whose envelope cannot be chosen.

    Both forms name the way out, because an error that says only "no" leaves
    the reader to find the mapping and the manifest key themselves.

    Returns
    -------
    str
        The message, naming the package and what would have resolved it.
    """
    registered = ", ".join(sorted(PACKAGE_ENVELOPE_BUILDERS))
    kinds = ", ".join(sorted(INPUT_KIND_ENVELOPE_BUILDERS))
    if declared is None:
        return (
            f"rule package {rule_id!r} declares no sensor.input and is not one "
            f"of the packages with an envelope builder ({registered}); declare "
            f"one of the known input kinds ({kinds}) in its rule.yaml, or "
            "register a builder for it"
        )
    return (
        f"rule package {rule_id!r} declares the unknown input kind "
        f"{declared!r}; the known kinds are {kinds}"
    )


def default_envelope_builder(rule_id: str, checkout: pathlib.Path) -> RuleEnvelope:
    """Return the policy input *rule_id* is evaluated over.

    This is the composition layer's resolver: it decides which builder a
    package takes and supplies the manifest parameters that builder needs.
    `run_rule` calls whatever resolver it is given, so a caller — including a
    test — can substitute one without touching the mappings above.

    A package is matched by identifier first, then by the input kind its
    manifest declares. There is no third case: an envelope of the wrong shape
    is not a degraded audit but a confident answer about facts the policy never
    asked for, so the package is refused instead.

    Returns
    -------
    RuleEnvelope
        The envelope built by the package's own builder.

    Raises
    ------
    OperationalRuleError
        If no builder can be chosen for *rule_id*.
    """
    rule_dir = rule_package_dir(rule_id)
    builder = PACKAGE_ENVELOPE_BUILDERS.get(rule_id)
    declared: str | None = None
    if builder is None:
        declared = _declared_input_kind(rule_dir)
        builder = (
            INPUT_KIND_ENVELOPE_BUILDERS.get(declared) if declared is not None else None
        )
    if builder is None:
        raise OperationalRuleError(
            _unresolvable_package_message(rule_id, declared),
            operation="select-policy-envelope",
            resource=rule_id,
        )
    return builder(checkout, rule_parameters(rule_dir))


def resolving_pins(
    builder: EnvelopeResolver, resolver: PinResolver
) -> EnvelopeResolver:
    """Return *builder* with a Markdown envelope's action pins resolved.

    Building an envelope is a query over the checkout. Asking what a pinned
    SHA names may reach the network, so it is a separate step the rule-run
    command composes explicitly with its own resolver. Other envelope kinds
    pass through unchanged, and a checkout with no pinned action never calls
    *resolver*.

    Returns
    -------
    EnvelopeResolver
        A resolver that builds with *builder*, then records the pins.
    """
    return functools.partial(_build_resolving_pins, builder, resolver)


def _build_resolving_pins(
    builder: EnvelopeResolver,
    resolver: PinResolver,
    rule_id: str,
    checkout: pathlib.Path,
) -> RuleEnvelope:
    """Build *rule_id*'s envelope, resolving pins when it is a Markdown one.

    The action whose pins are resolved is the package's `markdownlint_action`
    parameter, the one PD-006 judges.

    Returns
    -------
    RuleEnvelope
        The built envelope, with `action_pins` recorded for a Markdown one.
    """
    envelope = builder(rule_id, checkout)
    if envelope.get("kind") != MARKDOWN_ENVELOPE_KIND:
        return envelope
    action = rule_parameters(rule_package_dir(rule_id)).get("markdownlint_action")
    return with_action_pins(
        typ.cast("MarkdownEnvelope", envelope),
        resolver,
        action if isinstance(action, str) else DEFAULT_MARKDOWNLINT_ACTION,
    )
