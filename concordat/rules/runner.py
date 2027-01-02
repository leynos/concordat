"""Evaluate a canon lint rule package against a local checkout.

The command's own steps, in order: confirm the checkout is a directory,
obtain the policy input through `packages.default_envelope_builder` or an
injected `EnvelopeResolver`, invoke Conftest over it, validate what Conftest
returned, reduce the failures to findings and one verdict, and render them.

The neighbouring modules own the rest. `packages` answers everything about a
rule package that is not its evaluation: where its policy lives, what its
manifest declares, and which envelope kind it is audited over. `envelope`
builds those envelopes from a checkout.

Conftest's output is treated as untrusted. Only exit 0 and 1 describe an
evaluated policy, and a result document of the wrong shape is an operational
failure rather than an empty finding set, because a clean-looking answer from
a run that did not happen is the one result this command must never give.
"""

from __future__ import annotations

import dataclasses
import json
import pathlib
import subprocess
import tempfile
import typing as typ

from concordat import bounded_subprocess
from concordat.errors import OperationalRuleError

from .packages import (
    EnvelopeResolver,
    RuleEnvelope,
    default_envelope_builder,
)
from .packages import rule_package_dir as _rule_package_dir
from .packages import rule_parameters as _rule_parameters

if typ.TYPE_CHECKING:
    import collections.abc as cabc

CONFTEST_TIMEOUT: typ.Final = 60.0
# Conftest reports an evaluated policy with 0 (clean) or 1 (failures); any
# other status means it did not evaluate one, whatever it printed on stdout.
POLICY_EXIT_CODES: typ.Final = frozenset({0, 1})
# Diagnostics are quoted back to the operator, so cap how much of a runaway
# stderr reaches the error message.
_MAX_ERROR_DETAIL: typ.Final = 500
MAX_CAPTURE_BYTES_PER_STREAM: typ.Final = (
    bounded_subprocess.MAX_CAPTURE_BYTES_PER_STREAM
)

VERDICT_COMPLIANT: typ.Final = "compliant"
VERDICT_NONCOMPLIANT: typ.Final = "noncompliant"
VERDICT_INDETERMINATE: typ.Final = "indeterminate"

# The only advisory severity. Every other label — including a misspelt one, a
# future level, or an absent value defaulted to `error` — blocks, so a policy
# cannot weaken a gate by inventing a spelling.
WARNING_SEVERITY: typ.Final = "warning"


class _ConftestMetadata(typ.TypedDict, total=False):
    """The finding metadata a policy rule attaches to a Conftest failure."""

    rule_id: str
    severity: str
    verdict: str
    path: str
    line: int


class _ConftestFailure(typ.TypedDict, total=False):
    """One failing assertion in a Conftest result document."""

    metadata: _ConftestMetadata
    msg: str


class _ConftestResult(typ.TypedDict, total=False):
    """One Conftest result document (one per evaluated input file)."""

    filename: str
    failures: list[_ConftestFailure]


@dataclasses.dataclass(frozen=True, slots=True)
class Finding:
    """One structured policy finding.

    Attributes
    ----------
    rule_id:
        Identifier of the policy rule that produced the finding.
    severity:
        Severity label reported by the policy (for example ``"error"``).
    verdict:
        The finding's verdict: ``compliant``, ``noncompliant``, or
        ``indeterminate``.
    path:
        Repository-relative path the finding refers to.
    line:
        One-based line number, or ``0`` when the finding is not line-specific.
    message:
        Human-readable description of the finding.

    """

    rule_id: str
    severity: str
    verdict: str
    path: str
    line: int
    message: str


@dataclasses.dataclass(frozen=True, slots=True)
class RuleRunResult:
    """Outcome of evaluating one rule package against one checkout.

    Attributes
    ----------
    rule_package:
        Identifier of the evaluated rule package.
    verdict:
        The overall verdict aggregated across every finding.
    findings:
        The structured findings emitted by the policy.

    """

    rule_package: str
    verdict: str
    findings: tuple[Finding, ...]

    @property
    def blocking(self) -> bool:
        """Whether these findings should stop a gate.

        A result blocks unless it is clean or every finding is advisory. The
        verdict deliberately plays no part: an all-warning ``noncompliant``
        result still records noncompliance, it just does not enforce it.

        Returns
        -------
        bool
            ``True`` unless every finding carries the ``warning`` severity.
        """
        return any(finding.severity != WARNING_SEVERITY for finding in self.findings)

    @property
    def exit_code(self) -> int:
        """Process exit code: 0 when the result does not block, else 1.

        Missing evidence still fails closed: an ``indeterminate`` finding
        whose severity is anything but ``warning`` exits ``1``. Operational
        failure is exit ``2`` and never reaches this property.

        Returns
        -------
        int
            ``0`` when compliant or every finding is advisory; otherwise ``1``.
        """
        return 1 if self.blocking else 0


def _policy_namespace(rule_id: str) -> str:
    """Return the Rego package namespace for *rule_id*."""
    return "canon.lint_rules." + rule_id.replace("-", "_")


def _run_conftest(argv: list[str], rule_id: str) -> subprocess.CompletedProcess[str]:
    """Run the fixed Conftest argv, translating spawn and timeout failures."""
    try:
        return bounded_subprocess.run_bounded(
            argv,
            timeout=CONFTEST_TIMEOUT,
            max_bytes_per_stream=MAX_CAPTURE_BYTES_PER_STREAM,
        )
    except FileNotFoundError as error:
        message = "conftest is required but was not found on PATH"
        raise OperationalRuleError(
            message,
            operation="invoke-conftest",
            tool="conftest",
            resource=rule_id,
        ) from error
    except subprocess.TimeoutExpired as error:
        message = f"conftest timed out after {CONFTEST_TIMEOUT}s"
        raise OperationalRuleError(
            message,
            operation="invoke-conftest",
            tool="conftest",
            resource=rule_id,
        ) from error
    except bounded_subprocess.OutputLimitExceededError as error:
        message = f"conftest {error.stream} exceeded {error.limit_bytes} byte limit"
        raise OperationalRuleError(
            message,
            operation="invoke-conftest",
            tool="conftest",
            resource=rule_id,
        ) from error


def _bounded_detail(completed: subprocess.CompletedProcess[str]) -> str:
    """Return Conftest's diagnostic, truncated to a bounded length."""
    # The diagnostic is whatever the tool printed, so it can be arbitrarily
    # long — a stack trace, or a whole result document echoed to stderr. Both
    # failure paths that interpolate it use this, so neither can put unbounded
    # tool output in front of an operator.
    detail = (completed.stderr or completed.stdout or "").strip()
    if len(detail) > _MAX_ERROR_DETAIL:
        return f"{detail[:_MAX_ERROR_DETAIL]}..."
    return detail


def _require_policy_exit_code(
    completed: subprocess.CompletedProcess[str],
    rule_id: str,
) -> None:
    """Reject any Conftest exit status that is not a policy verdict.

    Only 0 (no failures) and 1 (policy failures) describe an evaluated policy.
    A higher status means Conftest could not evaluate it — a malformed policy,
    a bad flag, a missing file — and it may still print well-formed JSON on
    stdout. Decoding that would report an operational failure as a clean run.

    Raises
    ------
    OperationalRuleError
        If Conftest exits without producing a policy verdict.

    """
    if completed.returncode in POLICY_EXIT_CODES:
        return
    detail = _bounded_detail(completed)
    message = (
        f"conftest exited {completed.returncode} without evaluating the policy"
        f"{f': {detail}' if detail else ''}"
    )
    raise OperationalRuleError(
        message,
        operation="invoke-conftest",
        tool="conftest",
        resource=rule_id,
    )


def _invoke_conftest(
    rule_id: str,
    envelope: RuleEnvelope,
) -> list[_ConftestResult]:
    """Evaluate *envelope* against *rule_id*'s policy and return the results."""
    return _evaluate_envelopes(rule_id, [envelope])


def _envelope_file_names(count: int) -> list[str]:
    """Return the file names *count* envelopes are written under.

    A lone envelope keeps the name `envelope.json` that a single evaluation has
    always used, so what Conftest is asked to read is unchanged for callers
    that evaluate one checkout.

    Returns
    -------
    list[str]
        One distinct file name per envelope, in envelope order.
    """
    if count == 1:
        return ["envelope.json"]
    return [f"envelope-{index}.json" for index in range(count)]


def _write_conftest_inputs(
    scratch: pathlib.Path,
    envelopes: cabc.Sequence[RuleEnvelope],
    parameters: cabc.Mapping[str, object],
) -> tuple[list[pathlib.Path], pathlib.Path]:
    """Write the envelopes and the rule parameters under *scratch*.

    Returns
    -------
    tuple[list[pathlib.Path], pathlib.Path]
        The envelope paths in envelope order, and the parameters data file.
    """
    envelope_paths = [scratch / name for name in _envelope_file_names(len(envelopes))]
    for path, envelope in zip(envelope_paths, envelopes, strict=True):
        path.write_text(json.dumps(envelope), encoding="utf-8")
    data_path = scratch / "parameters.json"
    data_path.write_text(json.dumps({"parameters": parameters}), encoding="utf-8")
    return envelope_paths, data_path


def _conftest_argv(
    rule_id: str,
    policy_dir: pathlib.Path,
    data_paths: cabc.Sequence[pathlib.Path],
    envelope_paths: cabc.Sequence[pathlib.Path],
) -> list[str]:
    """Return the Conftest command line that evaluates *envelope_paths*.

    *data_paths* are the parameters file, then the package's own reference data
    (its `data/*.json`), so a policy can read both as `data.<key>`.

    Returns
    -------
    list[str]
        The Conftest argument vector.
    """
    return [
        "conftest",
        "test",
        "--policy",
        str(policy_dir),
        *(arg for path in data_paths for arg in ("--data", str(path))),
        "--namespace",
        _policy_namespace(rule_id),
        "--output",
        "json",
        *map(str, envelope_paths),
    ]


def _evaluate_envelopes(
    rule_id: str,
    envelopes: cabc.Sequence[RuleEnvelope],
) -> list[_ConftestResult]:
    """Run one Conftest process over *envelopes* and return its results.

    Returns
    -------
    list[_ConftestResult]
        Every validated result Conftest emitted, one per evaluated file.
    """
    rule_dir = _rule_package_dir(rule_id)
    parameters = _rule_parameters(rule_dir)
    with tempfile.TemporaryDirectory(prefix="concordat-rule-") as scratch:
        envelope_paths, data_path = _write_conftest_inputs(
            pathlib.Path(scratch), envelopes, parameters
        )
        argv = _conftest_argv(
            rule_id,
            rule_dir / "policy",
            [data_path, *sorted((rule_dir / "data").glob("*.json"))],
            envelope_paths,
        )
        completed = _run_conftest(argv, rule_id)
    return _decode_results(completed, rule_id)


def _decode_results(
    completed: subprocess.CompletedProcess[str],
    rule_id: str,
) -> list[_ConftestResult]:
    """Return the validated results in a finished Conftest run's output.

    Returns
    -------
    list[_ConftestResult]
        One validated result per evaluated input.

    Raises
    ------
    OperationalRuleError
        If Conftest did not evaluate the policy or printed unusable output.
    """
    # Conftest exits 0 on success and 1 on policy failures; both emit a JSON
    # result document. Anything else (or unparseable output) is operational.
    _require_policy_exit_code(completed, rule_id)
    detail = _bounded_detail(completed)
    try:
        decoded: object = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        message = f"conftest produced no usable output: {detail}"
        raise OperationalRuleError(
            message,
            operation="invoke-conftest",
            tool="conftest",
            resource=rule_id,
        ) from error
    # A result document is an array, one entry per evaluated input. Valid JSON
    # of another shape is still unusable, and the annotation alone would not
    # stop it: it would be returned as-is and fail later, far from the cause.
    if not isinstance(decoded, list):
        message = (
            "conftest produced no usable output: expected a JSON array of "
            f"results, got {type(decoded).__name__}: {detail}"
        )
        raise OperationalRuleError(
            message,
            operation="invoke-conftest",
            tool="conftest",
            resource=rule_id,
        )
    return [
        _validated_result(entry, index, rule_id, detail)
        for index, entry in enumerate(typ.cast("list[object]", decoded))
    ]


def _conftest_shape_error(
    label: str, rule_id: str, detail: str
) -> OperationalRuleError:
    """Return the rejection for a Conftest result of the wrong shape."""
    message = f"conftest produced no usable output: {label}: {detail}"
    return OperationalRuleError(
        message,
        operation="invoke-conftest",
        tool="conftest",
        resource=rule_id,
    )


def _validated_result(
    entry: object, index: int, rule_id: str, detail: str
) -> _ConftestResult:
    """Return one validated Conftest result."""
    # The outer array check says nothing about its elements, and the consumers
    # read them with `.get`. A non-mapping result, a non-list `failures`, or a
    # non-mapping failure or `metadata` therefore surfaced as a bare
    # `AttributeError` or `TypeError` from the finding conversion — untagged,
    # and naming neither the tool nor the rule package.
    if not isinstance(entry, dict):
        label = f"result[{index}] is {type(entry).__name__}, not an object"
        raise _conftest_shape_error(label, rule_id, detail)
    result = typ.cast("dict[str, object]", entry)
    failures = result.get("failures", [])
    if not isinstance(failures, list):
        kind = type(failures).__name__
        label = f"result[{index}].failures is {kind}, not an array"
        raise _conftest_shape_error(label, rule_id, detail)
    for position, failure in enumerate(typ.cast("list[object]", failures)):
        _validate_failure(
            failure, f"result[{index}].failures[{position}]", rule_id, detail
        )
    return typ.cast("_ConftestResult", result)


def _validate_failure(failure: object, label: str, rule_id: str, detail: str) -> None:
    """Reject a failure entry, or its metadata, that is not an object."""
    if not isinstance(failure, dict):
        message = f"{label} is {type(failure).__name__}, not an object"
        raise _conftest_shape_error(message, rule_id, detail)
    metadata = typ.cast("dict[str, object]", failure).get("metadata", {})
    if not isinstance(metadata, dict):
        message = f"{label}.metadata is {type(metadata).__name__}, not an object"
        raise _conftest_shape_error(message, rule_id, detail)
    _validate_metadata_line(
        typ.cast("dict[str, object]", metadata), label, rule_id, detail
    )


def _validate_metadata_line(
    metadata: dict[str, object], label: str, rule_id: str, detail: str
) -> None:
    """Reject a metadata line number that `int()` could not accept."""
    if "line" not in metadata:
        return
    line = metadata["line"]
    # `bool` subclasses `int` and `int()` truncates a float, so neither raises:
    # `true` and `1.5` would both become line 1. They are rejected here rather
    # than silently reported as a line the policy never named.
    if isinstance(line, bool | float):
        message = f"{label}.metadata.line is not a line number: {line!r}"
        raise _conftest_shape_error(message, rule_id, detail)
    # `_finding_from_failure` calls `int()` on this. A null, array, object, or
    # non-numeric string raises there instead — after validation has already
    # passed, and with none of the structured context this boundary adds.
    try:
        int(typ.cast("typ.Any", line))
    except (TypeError, ValueError) as error:
        message = f"{label}.metadata.line is not a line number: {line!r}"
        raise _conftest_shape_error(message, rule_id, detail) from error


def _finding_from_failure(failure: _ConftestFailure) -> Finding:
    """Convert one Conftest failure document into a structured Finding."""
    metadata = failure.get("metadata", {})
    return Finding(
        rule_id=str(metadata.get("rule_id", "UNKNOWN")),
        severity=str(metadata.get("severity", "error")),
        verdict=str(metadata.get("verdict", VERDICT_NONCOMPLIANT)),
        path=str(metadata.get("path", "")),
        line=int(metadata.get("line", 0)),
        message=str(failure.get("msg", "")),
    )


def _findings_from_results(
    results: list[_ConftestResult],
) -> tuple[Finding, ...]:
    """Flatten every Conftest failure across *results* into a tuple of findings."""
    return tuple(
        _finding_from_failure(failure)
        for result in results
        for failure in result.get("failures", [])
    )


def _overall_verdict(findings: tuple[Finding, ...]) -> str:
    """Reduce findings to noncompliant, indeterminate, or compliant."""
    if any(f.verdict == VERDICT_NONCOMPLIANT for f in findings):
        return VERDICT_NONCOMPLIANT
    if findings:
        return VERDICT_INDETERMINATE
    return VERDICT_COMPLIANT


def run_rule(
    rule_id: str,
    checkout: pathlib.Path,
    *,
    envelope_builder: EnvelopeResolver = default_envelope_builder,
) -> RuleRunResult:
    """Evaluate *rule_id* against *checkout* and return the structured result.

    Parameters
    ----------
    rule_id:
        Identifier of the rule package to evaluate.
    checkout:
        Path to the local checkout to audit.
    envelope_builder:
        Resolver that builds the policy input for a package. The default
        resolves the package's own builder; a caller may substitute one.

    Returns
    -------
    RuleRunResult
        The overall verdict and the findings produced by the policy.

    Raises
    ------
    OperationalRuleError
        If the rule package is unknown, *checkout* is not a directory, or
        Conftest cannot be run or produces no usable output.

    """
    _rule_package_dir(rule_id)
    if not checkout.is_dir():
        message = f"checkout path {checkout} is not a directory"
        raise OperationalRuleError(
            message,
            operation="audit-checkout",
            resource=checkout,
        )
    envelope = envelope_builder(rule_id, checkout)
    results = _invoke_conftest(rule_id, envelope)
    findings = _findings_from_results(results)
    return RuleRunResult(
        rule_package=rule_id,
        verdict=_overall_verdict(findings),
        findings=findings,
    )


def render_table(result: RuleRunResult) -> str:
    """Render a result as an aligned plain-text table.

    Parameters
    ----------
    result:
        The rule-run result to render.

    Returns
    -------
    str
        A header line, followed by one aligned row per finding. Each row names
        the severity, so a reader can tell advisory evidence from blocking
        evidence without decoding the JSON document.

    """
    header = f"{result.rule_package}: {result.verdict}"
    if not result.findings:
        return header
    rows = [
        (
            finding.rule_id,
            finding.verdict,
            finding.severity,
            f"{finding.path}:{finding.line}",
            finding.message,
        )
        for finding in result.findings
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(4)]
    lines = [header]
    lines.extend(
        "  ".join((
            row[0].ljust(widths[0]),
            row[1].ljust(widths[1]),
            row[2].ljust(widths[2]),
            row[3].ljust(widths[3]),
            row[4],
        ))
        for row in rows
    )
    return "\n".join(lines)


def render_json(result: RuleRunResult) -> str:
    """Render a result as a stable JSON document.

    Parameters
    ----------
    result:
        The rule-run result to render.

    Returns
    -------
    str
        A pretty-printed JSON object with the package, verdict, and findings.

    """
    return json.dumps(
        {
            "rule_package": result.rule_package,
            "verdict": result.verdict,
            "findings": [dataclasses.asdict(finding) for finding in result.findings],
        },
        indent=2,
    )
