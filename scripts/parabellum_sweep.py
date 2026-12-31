"""Operation Parabellum estate sweep driver.

Clones each Rust repository named in ``docs/parabellum/estate.yaml`` at its
current default-branch head, or at the full forty-character `revision` that
entry pins, audits it with the selected rule package, and
appends one JSON record per repository to the append-only campaign ledger
``docs/parabellum/ledger.jsonl``. The default package is
``rust-makefile-baseline``; ``--package`` selects another installed package,
which is how a survey campaign shares the ledger without disturbing the
baseline. A repository already ledgered at the same commit under the same
package and package version is skipped unless ``--force`` is given, so an
interrupted sweep is resumed by re-running the same command.

Audit-only: the sweep never writes to any estate repository.

Manifest decoding, the ledger schema, and report rendering live in sibling
modules; this one keeps the git boundary, the sweep loop, and the CLI. The
git functions stay here deliberately: `_SweepSession` calls them by bare
name, so the tests' `monkeypatch.setattr(sweep, "resolve_head", ...)` seam
only works while definition and call site share a module.

Usage from the repository root::

    uv run python -m scripts.parabellum_sweep \
        [--only a,b] [--limit N] [--force] [--package PACKAGE]
"""

from __future__ import annotations

import dataclasses
import pathlib
import subprocess
import sys
import tempfile
import typing as typ

from cyclopts import App, Parameter

from concordat.errors import OperationalRuleError
from concordat.rules import RuleRunResult, run_rule

# Re-exported with the redundant-alias form: the test suite reaches these
# through `parabellum_sweep.<name>`, so they must stay module attributes
# even where this module does not call them itself.
from scripts.parabellum_ledger import (
    LEDGER_SCHEMA_VERSION as LEDGER_SCHEMA_VERSION,
)
from scripts.parabellum_ledger import (
    MAKEUTIL_REV as MAKEUTIL_REV,
)
from scripts.parabellum_ledger import (
    RULE_PACKAGE as RULE_PACKAGE,
)
from scripts.parabellum_ledger import (
    FindingRecord as FindingRecord,
)
from scripts.parabellum_ledger import (
    Ledger as Ledger,
)
from scripts.parabellum_ledger import (
    LedgerOptionalFields as LedgerOptionalFields,
)
from scripts.parabellum_ledger import (
    LedgerRecord as LedgerRecord,
)
from scripts.parabellum_ledger import (
    LedgerRequiredFields as LedgerRequiredFields,
)
from scripts.parabellum_ledger import (
    _already_ledgered as _already_ledgered,
)
from scripts.parabellum_ledger import (
    _append_record as _append_record,
)
from scripts.parabellum_ledger import (
    _base_record as _base_record,
)
from scripts.parabellum_ledger import (
    _excluded_record as _excluded_record,
)
from scripts.parabellum_ledger import (
    _finding_record as _finding_record,
)
from scripts.parabellum_ledger import (
    _ledger_record as _ledger_record,
)
from scripts.parabellum_ledger import (
    _load_ledger as _load_ledger,
)
from scripts.parabellum_ledger import (
    _timestamp as _timestamp,
)
from scripts.parabellum_ledger import (
    rule_version as rule_version,
)
from scripts.parabellum_manifest import (
    _OWNER_PATTERN as _OWNER_PATTERN,
)
from scripts.parabellum_manifest import (
    _REPO_NAME_PATTERN as _REPO_NAME_PATTERN,
)
from scripts.parabellum_manifest import (
    Estate as Estate,
)
from scripts.parabellum_manifest import (
    EstateEntry as EstateEntry,
)
from scripts.parabellum_manifest import (
    _manifest_error as _manifest_error,
)
from scripts.parabellum_manifest import (
    _repository_entries as _repository_entries,
)
from scripts.parabellum_manifest import (
    _repository_entry as _repository_entry,
)
from scripts.parabellum_manifest import (
    _validated_identifier as _validated_identifier,
)
from scripts.parabellum_manifest import (
    load_estate as load_estate,
)
from scripts.parabellum_paths import (
    DEFAULT_ESTATE_PATH as DEFAULT_ESTATE_PATH,
)
from scripts.parabellum_paths import (
    DEFAULT_LEDGER_PATH as DEFAULT_LEDGER_PATH,
)
from scripts.parabellum_paths import (
    DEFAULT_REPORT_PATH as DEFAULT_REPORT_PATH,
)
from scripts.parabellum_paths import (
    REPO_ROOT as REPO_ROOT,
)
from scripts.parabellum_report import (
    VERDICT_ORDER as VERDICT_ORDER,
)
from scripts.parabellum_report import (
    _cell as _cell,
)
from scripts.parabellum_report import (
    _finding_summary as _finding_summary,
)
from scripts.parabellum_report import (
    _findings_summary as _findings_summary,
)
from scripts.parabellum_report import (
    _latest_records as _latest_records,
)
from scripts.parabellum_report import (
    render_report as render_report,
)

__all__ = [
    "Estate",
    "EstateEntry",
    "OperationalRuleError",
    "RuleRunResult",
    "SweepOptions",
    "clone_and_audit",
    "load_estate",
    "main",
    "render_report",
    "report_command",
    "resolve_head",
    "run_sweep",
]

GIT_TIMEOUT: typ.Final = 300.0

app = App(name="parabellum-sweep")


@dataclasses.dataclass(frozen=True, slots=True)
class SweepOptions:
    """Filtering and execution controls for an estate sweep."""

    only: frozenset[str] | None = None
    limit: int | None = None
    force: bool = False
    package: str = RULE_PACKAGE


# A frozen singleton so `run_sweep`'s default is a real, shareable value
# rather than a per-call construction in the signature (ruff B008).
_DEFAULT_SWEEP_OPTIONS: typ.Final = SweepOptions()


# `name="*"` flattens the fields onto the command, so the CLI keeps its
# top-level `--only`/`--limit`/`--force`/`--package`/`--estate`/`--ledger`
# flags rather than gaining a nested `--options.` prefix.
# `kw_only` keeps the flags keyword-only, as the previous `*`-marked signature
# made them: without it Cyclopts would also accept them positionally.
@Parameter(name="*")
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SweepCommandOptions:
    """CLI inputs for one Parabellum estate sweep."""

    only: str | None = None
    limit: int | None = None
    force: bool = False
    package: str = RULE_PACKAGE
    estate: pathlib.Path = DEFAULT_ESTATE_PATH
    ledger: pathlib.Path = DEFAULT_LEDGER_PATH


# Every field is optional, so Cyclopts requires the parameter itself to carry a
# default. A frozen singleton supplies one without calling the constructor in
# the signature (ruff B008), matching `_DEFAULT_SWEEP_OPTIONS` above.
_DEFAULT_COMMAND_OPTIONS: typ.Final = SweepCommandOptions()


def _git(
    args: list[str],
    *,
    cwd: pathlib.Path | None = None,
    operation: str,
    resource: str,
) -> str:
    """Run git with fixed arguments and return its standard output.

    Returns
    -------
    str
        The standard output of the git command.

    Raises
    ------
    OperationalRuleError
        If git is not found on PATH, times out, or exits non-zero. The error is
        tagged with the operation and resource.
    """
    try:
        completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, no shell
            ["git", *args],  # ruff: ignore[start-process-with-partial-path] - resolved from PATH
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except FileNotFoundError as error:
        message = "git is required but was not found on PATH"
        raise OperationalRuleError(
            message,
            operation=operation,
            tool="git",
            resource=resource,
        ) from error
    except subprocess.TimeoutExpired as error:
        message = f"git {args[0]} timed out after {GIT_TIMEOUT}s"
        raise OperationalRuleError(
            message,
            operation=operation,
            tool="git",
            resource=resource,
        ) from error
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip()
        message = f"git {args[0]} failed: {detail}"
        raise OperationalRuleError(
            message,
            operation=operation,
            tool="git",
            resource=resource,
        )
    return completed.stdout


def resolve_head(owner: str, name: str, revision: str | None = None) -> str:
    """Return the revision to audit, resolving the head only when unpinned.

    A manifest pin is already the answer; returning it without a remote lookup
    keeps a pilot run reproducible even if the default branch moved since the
    pin was chosen.

    Parameters
    ----------
    owner:
        The GitHub owner.
    name:
        The repository name.
    revision:
        The full commit SHA to audit, or None to resolve the head.

    Returns
    -------
    str
        The revision the audit should check out.

    Raises
    ------
    OperationalRuleError
        If an unpinned head cannot be resolved from the remote.
    """
    if revision is not None:
        return revision
    repository = f"{owner}/{name}"
    output = _git(
        ["ls-remote", f"https://github.com/{owner}/{name}", "HEAD"],
        operation="resolve-git-head",
        resource=repository,
    )
    try:
        return output.split()[0]
    except IndexError as error:
        message = f"could not resolve HEAD for {repository}"
        raise OperationalRuleError(
            message,
            operation="resolve-git-head",
            tool="git",
            resource=repository,
        ) from error


class CloneTarget(typ.NamedTuple):
    """The repository and optional pinned commit a clone asks for."""

    owner: str
    name: str
    repository: str
    revision: str | None


def _checkout_revision(checkout: pathlib.Path, target: CloneTarget) -> None:
    """Create *checkout* at exactly the target revision without its history."""
    checkout.mkdir()
    for args in (
        ["init", "--quiet"],
        [
            "fetch",
            "--depth",
            "1",
            "--quiet",
            f"https://github.com/{target.owner}/{target.name}",
            str(target.revision),
        ],
        ["checkout", "--quiet", "--detach", "FETCH_HEAD"],
    ):
        _git(
            args,
            cwd=checkout,
            operation="checkout-revision",
            resource=target.repository,
        )


def _scratch_checkout(scratch: str, name: str, repository: str) -> pathlib.Path:
    """Return the scratch checkout path, refusing one outside the scratch root."""
    root = pathlib.Path(scratch).resolve()
    checkout = (root / name).resolve()
    # `load_estate` already rejects separators and dot segments, so this cannot
    # trigger today; it is here so a caller reaching `clone_and_audit` directly
    # cannot write outside the scratch root.
    if not checkout.is_relative_to(root):
        message = f"clone destination for {repository} escapes {root}"
        raise OperationalRuleError(
            message,
            operation="clone-repository",
            resource=repository,
        )
    return checkout


def _clone(checkout: pathlib.Path, target: CloneTarget) -> None:
    """Clone the default-branch head or fetch the pinned revision."""
    if target.revision is not None:
        _checkout_revision(checkout, target)
        return
    _git(
        [
            "clone",
            "--depth",
            "1",
            "--quiet",
            f"https://github.com/{target.owner}/{target.name}",
            str(checkout),
        ],
        operation="clone-repository",
        resource=target.repository,
    )


def _checked_sha(checkout: pathlib.Path, target: CloneTarget) -> str:
    """Return the checkout's SHA, refusing one that is not the pinned revision."""
    sha = _git(
        ["rev-parse", "HEAD"],
        cwd=checkout,
        operation="clone-repository",
        resource=target.repository,
    ).strip()
    if target.revision is not None and sha != target.revision:
        message = (
            f"checkout for {target.repository} is at {sha}, "
            f"not the pinned {target.revision}"
        )
        raise OperationalRuleError(
            message,
            operation="checkout-revision",
            resource=target.repository,
        )
    return sha


def clone_and_audit(
    owner: str,
    name: str,
    *,
    package: str = RULE_PACKAGE,
    revision: str | None = None,
) -> tuple[str, RuleRunResult]:
    """Clone or fetch the repository, audit it, and return (sha, result).

    An unpinned entry audits the default-branch head. A pinned entry fetches
    just that commit, so a pilot can name the exact tree it audited even after
    the branch has moved.

    Parameters
    ----------
    owner, name:
        The repository to audit.
    package:
        Rule package to evaluate, defaulting to the campaign package.
    revision:
        The full commit SHA to audit, or None for the default-branch head.

    Returns
    -------
    tuple[str, RuleRunResult]
        The checked-out commit and the package's result for it.

    An invalid identifier, an escaping clone destination, a pinned commit that
    does not match the checkout, or a failing git invocation raises
    `OperationalRuleError` from the step that encountered it.
    """
    repository = f"{owner}/{name}"
    _validated_identifier(owner, _OWNER_PATTERN, "owner", repository)
    _validated_identifier(name, _REPO_NAME_PATTERN, "repository name", repository)
    target = CloneTarget(owner, name, repository, revision)
    with tempfile.TemporaryDirectory(prefix="parabellum-") as scratch:
        checkout = _scratch_checkout(scratch, name, repository)
        _clone(checkout, target)
        sha = _checked_sha(checkout, target)
        return sha, run_rule(package, checkout)


def _audit_record(
    owner: str,
    entry: EstateEntry,
    package: str,
    version: str,
) -> LedgerRecord:
    """Audit one estate repository into a ledger record, noting any failure."""
    repository = f"{owner}/{entry.name}"
    record = _base_record(repository, package=package, version=version)
    try:
        sha, result = clone_and_audit(
            owner,
            entry.name,
            package=package,
            revision=entry.revision,
        )
    except OperationalRuleError as error:
        record["error_detail"] = str(error)
        return record
    record["commit_sha"] = sha
    record["verdict"] = result.verdict
    record["findings"] = [_finding_record(finding) for finding in result.findings]
    return record


@dataclasses.dataclass(slots=True)
class _SweepSession:
    """Mutable per-invocation state for one estate sweep.

    Holding the loop state on an object keeps ``run_sweep`` a flat sequence of
    calls: ``process`` decides each entry's fate and reports back only whether
    the sweep should stop, so the branching no longer piles up in the loop.
    """

    owner: str
    ledger: Ledger
    ledger_path: pathlib.Path
    only: frozenset[str] | None
    limit: int | None
    force: bool
    package: str = RULE_PACKAGE
    # Resolved once by `run_sweep`, so a mid-run manifest edit cannot stamp
    # two different versions on records from the same invocation.
    package_version: str = ""
    appended: Ledger = dataclasses.field(default_factory=list)
    audited: int = 0
    # Repositories this run has already handled, whatever the outcome. The
    # ledger checks answer "was this done before?"; `--force` deliberately
    # overrides them, which would otherwise let a name repeated in one
    # manifest be resolved, cloned, and appended twice in a single run.
    processed: set[str] = dataclasses.field(default_factory=set)

    def process(self, entry: EstateEntry) -> bool:
        """Handle one estate entry, returning whether the sweep should stop."""
        if self.only is not None and entry.name not in self.only:
            return False
        if entry.name in self.processed:
            return False
        self.processed.add(entry.name)
        if entry.excluded is not None:
            self._record_exclusion(entry)
            return False
        return self._process_auditable(entry)

    def _persist(self, record: LedgerRecord) -> None:
        """Append *record* to the ledger file and to both in-memory views."""
        # `_already_ledgered` consults `self.ledger`, which is loaded once
        # before the run, so a record written during the run has to enter it
        # too or the ledger checks cannot see this run's own work.
        _append_record(self.ledger_path, self.appended, record)
        self.ledger.append(record)

    def _record_exclusion(self, entry: EstateEntry) -> None:
        """Append an exclusion record unless the repository already has one.

        ``process`` only routes excluded entries here, but that guard's
        narrowing of ``entry.excluded`` does not cross the method boundary, so
        the reason is re-checked rather than asserted.
        """
        if entry.excluded is None:
            return
        repository = f"{self.owner}/{entry.name}"
        if _already_ledgered(
            self.ledger, repository, commit_sha=None, package=self.package
        ):
            return
        self._persist(
            _excluded_record(
                repository,
                entry.excluded,
                package=self.package,
                version=self.package_version,
            )
        )

    def _process_auditable(self, entry: EstateEntry) -> bool:
        """Audit a non-excluded entry; stop once the audit budget is spent."""
        if self.limit is not None and self.audited >= self.limit:
            return True
        self.audited += self._sweep_auditable_entry(entry)
        return False

    def _sweep_auditable_entry(self, entry: EstateEntry) -> bool:
        """Process one auditable entry and report whether it consumed an audit slot."""
        repository = f"{self.owner}/{entry.name}"
        try:
            head = resolve_head(self.owner, entry.name, entry.revision)
        except OperationalRuleError as error:
            record = _base_record(
                repository, package=self.package, version=self.package_version
            )
            record["error_detail"] = str(error)
            self._persist(record)
            return True

        if not self.force and _already_ledgered(
            self.ledger,
            repository,
            commit_sha=head,
            package=self.package,
            package_version=self.package_version,
        ):
            print(
                f"{repository}: already ledgered at {head[:12]} "
                f"for {self.package} v{self.package_version}, skipping"
            )
            return False

        record = _audit_record(self.owner, entry, self.package, self.package_version)
        self._persist(record)
        print(f"{repository}: {record['verdict']}")
        return True


def run_sweep(
    *,
    estate_path: pathlib.Path = DEFAULT_ESTATE_PATH,
    ledger_path: pathlib.Path = DEFAULT_LEDGER_PATH,
    options: SweepOptions = _DEFAULT_SWEEP_OPTIONS,
) -> Ledger:
    """Sweep the estate and append new records to the ledger.

    Returns the records appended by this invocation.

    Parameters
    ----------
    estate_path : pathlib.Path
        Path to the estate manifest.
    ledger_path : pathlib.Path
        Path to the append-only campaign ledger.
    options : SweepOptions
        Filters and execution options for the sweep.

    Returns
    -------
    Ledger
        Records appended during this invocation.

    Notes
    -----
    ``options.package`` is resolved, and so validated, before the first clone:
    a mistyped survey selection fails in a second rather than after an estate's
    worth of cloning. An invalid package therefore raises
    :class:`~concordat.errors.OperationalRuleError` from the resolution call
    rather than from this function's own body.
    """
    # Resolving the version first validates the package too: an unknown
    # identifier raises here, before any repository is touched.
    package_version = rule_version(options.package)
    estate = load_estate(estate_path)
    session = _SweepSession(
        owner=estate.owner,
        ledger=_load_ledger(ledger_path),
        ledger_path=ledger_path,
        only=options.only,
        limit=options.limit,
        force=options.force,
        package=options.package,
        package_version=package_version,
    )

    for entry in estate.repositories:
        if session.process(entry):
            break

    return session.appended


@app.command(name="report")
def report_command(
    *,
    ledger: pathlib.Path = DEFAULT_LEDGER_PATH,
    output: pathlib.Path | None = None,
    package: str = RULE_PACKAGE,
) -> int:
    """Regenerate a campaign report from the ledger.

    Parameters
    ----------
    ledger : pathlib.Path
        The ledger to read.
    output : pathlib.Path | None
        Where to write the Markdown report. Only the campaign package may be
        written to the checked-in default, so a survey must name its own path.
    package : str
        Rule package to report on; records written by other packages are
        filtered out before the latest record per repository is chosen.

    Returns
    -------
    int
        Zero after the report is written, non-zero when the write was refused.
    """
    # `output` is resolved here rather than defaulted in the signature because
    # a default argument would bind `DEFAULT_REPORT_PATH` at import time and
    # leave this function unable to tell "the operator named this path" from
    # "the default happens to be this path". A survey landing on the default
    # would replace the checked-in baseline with another package's figures
    # under a heading that still calls them a baseline.
    if output is None:
        if package != RULE_PACKAGE:
            print(
                f"refusing to write {package} to the default report path "
                f"{DEFAULT_REPORT_PATH}; pass --output to name where this "
                f"survey's report goes",
                file=sys.stderr,
            )
            return 2
        output = DEFAULT_REPORT_PATH
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        render_report(
            ledger,
            package=package,
            source=ledger.as_posix(),
            output=output.as_posix(),
        ),
        encoding="utf-8",
    )
    print(f"wrote {output}")
    return 0


@app.default
def sweep_command(options: SweepCommandOptions = _DEFAULT_COMMAND_OPTIONS) -> int:
    """Audit the Rust estate and append results to the campaign ledger.

    ``--only`` takes a comma-separated list of repository names;
    ``--limit`` bounds how many repositories are audited this run;
    ``--package`` selects the rule package, defaulting to the campaign one.

    Parameters
    ----------
    options : SweepCommandOptions
        Parsed command-line options controlling the sweep.

    Returns
    -------
    int
        Zero after the sweep completes successfully.
    """
    only_set = (
        {name.strip() for name in options.only.split(",") if name.strip()}
        if options.only
        else None
    )
    sweep_options = SweepOptions(
        only=frozenset(only_set) if only_set else None,
        limit=options.limit,
        force=options.force,
        package=options.package,
    )
    appended = run_sweep(
        estate_path=options.estate,
        ledger_path=options.ledger,
        options=sweep_options,
    )
    print(f"appended {len(appended)} record(s) to {options.ledger}")
    return 0


def main() -> None:  # pragma: no cover - exercised via CLI
    """Entry point for `python -m scripts.parabellum_sweep`."""
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
