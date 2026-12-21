"""Choose which repositories to audit and when to record outcomes."""

from __future__ import annotations

import dataclasses
import typing as typ

from concordat.errors import OperationalRuleError
from scripts.parabellum_ledger import (
    RULE_PACKAGE,
    Ledger,
    LedgerRecord,
    _base_record,
    _excluded_record,
    _finding_record,
)

if typ.TYPE_CHECKING:
    from concordat.rules import RuleRunResult
    from scripts.parabellum_manifest import Estate, EstateEntry


class LedgerRepository(typ.Protocol):
    """Scope resume checks and writes to a single campaign."""

    def contains(self, repository: str, commit: str | None) -> bool:
        """Check a commit, or an exclusion when the commit is absent."""
        ...

    def append(self, record: LedgerRecord) -> None:
        """Persist one outcome before returning."""
        ...


class AuditCheckout(typ.Protocol):
    """Produce the commit and verdict observed inside one checkout."""

    def __call__(
        self, owner: str, name: str, *, package: str
    ) -> tuple[str, RuleRunResult]:
        """Audit the selected package at the checked-out commit."""
        ...


@dataclasses.dataclass(frozen=True, slots=True)
class SweepPorts:
    """Supply head resolution, checkout auditing and durable recording."""

    resolve_head: typ.Callable[[str, str], str]
    audit: AuditCheckout
    ledger: LedgerRepository


@dataclasses.dataclass(frozen=True, slots=True)
class SweepOptions:
    """Filtering and execution controls for an estate sweep."""

    only: frozenset[str] | None = None
    limit: int | None = None
    force: bool = False
    package: str = RULE_PACKAGE


@dataclasses.dataclass(slots=True)
class _SweepSession:
    """Mutable per-invocation state for one estate sweep.

    Holding the loop state on an object keeps ``sweep_estate`` a flat sequence of
    calls: ``process`` decides each entry's fate and reports back only whether
    the sweep should stop, so the branching no longer piles up in the loop.
    """

    owner: str
    ports: SweepPorts
    only: frozenset[str] | None
    limit: int | None
    force: bool
    package: str = RULE_PACKAGE
    # Resolved once by `sweep_estate`, so a mid-run manifest edit cannot stamp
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
        """Publish the outcome before acknowledging it in the return value."""
        self.ports.ledger.append(record)
        self.appended.append(record)

    def _record_exclusion(self, entry: EstateEntry) -> None:
        """Append an exclusion record unless the repository already has one.

        ``process`` only routes excluded entries here, but that guard's
        narrowing of ``entry.excluded`` does not cross the method boundary, so
        the reason is re-checked rather than asserted.
        """
        if entry.excluded is None:
            return
        repository = f"{self.owner}/{entry.name}"
        if self.ports.ledger.contains(repository, None):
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
            head = self.ports.resolve_head(self.owner, entry.name)
        except OperationalRuleError as error:
            record = _base_record(
                repository, package=self.package, version=self.package_version
            )
            record["error_detail"] = str(error)
            self._persist(record)
            return True

        if not self.force and self.ports.ledger.contains(repository, head):
            print(
                f"{repository}: already ledgered at {head[:12]} "
                f"for {self.package} v{self.package_version}, skipping"
            )
            return False

        record = _audit_record(
            self.owner, entry, self.ports.audit, self.package, self.package_version
        )
        self._persist(record)
        print(f"{repository}: {record['verdict']}")
        return True


def _audit_record(
    owner: str,
    entry: EstateEntry,
    audit: AuditCheckout,
    package: str,
    version: str,
) -> LedgerRecord:
    """Audit one estate repository into a ledger record, noting any failure."""
    repository = f"{owner}/{entry.name}"
    record = _base_record(repository, package=package, version=version)
    try:
        sha, result = audit(owner, entry.name, package=package)
    except OperationalRuleError as error:
        record["error_detail"] = str(error)
        return record
    record["commit_sha"] = sha
    record["verdict"] = result.verdict
    record["findings"] = [_finding_record(finding) for finding in result.findings]
    return record


def sweep_estate(
    estate: Estate, options: SweepOptions, package_version: str, ports: SweepPorts
) -> Ledger:
    """Return the outcomes appended while processing a validated estate."""
    session = _SweepSession(
        owner=estate.owner,
        ports=ports,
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
