"""Exercise sweep decisions with no checkout, process or on-disk ledger."""

from __future__ import annotations

import dataclasses
import typing as typ

from concordat.errors import OperationalRuleError
from concordat.rules import RuleRunResult
from scripts.parabellum_manifest import Estate, EstateEntry
from scripts.parabellum_policy import SweepOptions, SweepPorts, sweep_estate

if typ.TYPE_CHECKING:
    from scripts.parabellum_ledger import LedgerRecord


@dataclasses.dataclass
class MemoryLedger:
    """Keep records across invocations without touching the filesystem."""

    records: list[LedgerRecord] = dataclasses.field(default_factory=list)

    def contains(self, repository: str, commit: str | None) -> bool:
        """Recognise exclusions separately from audited commits."""
        return any(
            record["repository"] == repository
            and record["commit_sha"] == commit
            and record["verdict"] != "error"
            for record in self.records
        )

    def append(self, record: LedgerRecord) -> None:
        """Record each decision in arrival order."""
        self.records.append(record)


def _head(owner: str, name: str) -> str:
    """Model one inaccessible remote."""
    if name == "missing":
        message = "unavailable"
        raise OperationalRuleError(
            message,
            operation="resolve-git-head",
            tool="git",
            resource=f"{owner}/{name}",
        )
    return "a" * 40


def _audit(owner: str, name: str, *, package: str) -> tuple[str, RuleRunResult]:
    """Report the commit selected by the fake transport."""
    return _head(owner, name), RuleRunResult(
        rule_package=package, verdict="compliant", findings=()
    )


def test_exclusions_resume_and_force() -> None:
    """A forced replay repeats only the audit and respects the slot limit."""
    estate = Estate(
        "org", (EstateEntry("skip", "fork"), EstateEntry("app"), EstateEntry("tool"))
    )
    ledger = MemoryLedger()
    ports = SweepPorts(_head, _audit, ledger)
    for force, expected in [
        (False, ["skip", "app"]),
        (False, ["tool"]),
        (True, ["app"]),
    ]:
        records = sweep_estate(estate, SweepOptions(limit=1, force=force), "1", ports)
        assert [row["repository"] for row in records] == [f"org/{n}" for n in expected]
    assert len(ledger.records) == 4


def test_head_error_spends_the_slot() -> None:
    """An unavailable head produces one durable error and stops the sweep."""
    estate = Estate("org", (EstateEntry("missing"), EstateEntry("later")))
    ledger = MemoryLedger()
    records = sweep_estate(
        estate, SweepOptions(limit=1), "1", SweepPorts(_head, _audit, ledger)
    )
    assert records == ledger.records
    assert [record["verdict"] for record in records] == ["error"]
