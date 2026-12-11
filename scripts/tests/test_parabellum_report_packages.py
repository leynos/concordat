"""Unit tests for filtering and counting by rule package in the report."""

from __future__ import annotations

import json
import typing as typ

from scripts import parabellum_sweep as sweep
from scripts.tests.test_parabellum_report import (
    SURVEY_PACKAGE,
    RecordOptions,
    TestReport,
    _finding,
)

if typ.TYPE_CHECKING:
    import pathlib


def _record(repository: str, verdict: str, **options: object) -> sweep.LedgerRecord:
    """Build a ledger record with the given fixture options."""
    arguments = typ.cast("typ.Any", options)
    return TestReport()._record(repository, verdict, RecordOptions(**arguments))


class TestPackageFiltering:
    """The report can be narrowed to one rule package's records."""

    def test_the_filter_applies_before_latest_record_selection(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """Each package keeps its own latest record.

        Selecting the latest record first would let a later survey record hide
        the baseline's earlier verdict for the same repository, and the
        baseline report would silently lose a repository it audited.
        """
        baseline_bad = _record("leynos/alpha", "noncompliant")
        survey_good = _record(
            "leynos/alpha",
            "compliant",
            package=SURVEY_PACKAGE,
            audited_at="2026-07-19T17:00:00Z",
        )
        ledger_path.write_text(
            json.dumps(baseline_bad) + "\n" + json.dumps(survey_good) + "\n",
            encoding="utf-8",
        )

        baseline = sweep.render_report(ledger_path, package=sweep.RULE_PACKAGE)
        survey = sweep.render_report(ledger_path, package=SURVEY_PACKAGE)

        assert TestReport._row_cells(baseline, "leynos/alpha")[1] == "noncompliant", (
            "the baseline report should keep its own latest record"
        )
        assert TestReport._row_cells(survey, "leynos/alpha")[1] == "compliant", (
            "the survey report should keep its own latest record"
        )

    def test_a_mixed_ledger_reports_only_the_selected_package(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """Records from another package do not appear in rows or summary counts."""
        records = [
            _record("leynos/alpha", "noncompliant"),
            _record("leynos/beta", "compliant"),
            _record(
                "leynos/gamma",
                "noncompliant",
                package=SURVEY_PACKAGE,
                findings=[_finding("NC-007")],
            ),
        ]
        ledger_path.write_text(
            "".join(json.dumps(record) + "\n" for record in records),
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path, package=SURVEY_PACKAGE)

        assert "leynos/alpha" not in report, report
        assert "leynos/beta" not in report, report
        assert "leynos/gamma" in report, report
        assert "- noncompliant: 1" in report, report
        assert "QG-001" not in report, (
            f"another package's rule should not be counted: {report}"
        )

    def test_the_default_selection_is_the_campaign_package(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """The checked-in baseline report keeps meaning the baseline campaign.

        Survey records share the ledger, so an unfiltered default would mix
        both campaigns into a file titled after one of them.
        """
        records = [
            _record("leynos/alpha", "compliant"),
            _record(
                "leynos/gamma",
                "noncompliant",
                package=SURVEY_PACKAGE,
                findings=[_finding("NC-007")],
            ),
        ]
        ledger_path.write_text(
            "".join(json.dumps(record) + "\n" for record in records),
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path)

        assert "leynos/alpha" in report, report
        assert "leynos/gamma" not in report, report

    def test_a_survey_report_is_not_titled_a_baseline_report(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """A survey's title names the survey, not the campaign it borrows from.

        The ledger is shared, so a survey report looks identical to the
        baseline unless its heading says otherwise. A reader who is handed one
        has no other way to tell which package produced the figures.
        """
        ledger_path.write_text(
            json.dumps(
                _record(
                    "leynos/gamma",
                    "noncompliant",
                    package=SURVEY_PACKAGE,
                    findings=[_finding("NC-007")],
                )
            )
            + "\n",
            encoding="utf-8",
        )

        survey = sweep.render_report(ledger_path, package=SURVEY_PACKAGE)
        baseline = sweep.render_report(ledger_path, package=sweep.RULE_PACKAGE)

        assert survey.splitlines()[0] == (
            f"# Operation Parabellum `{SURVEY_PACKAGE}` survey report"
        ), survey.splitlines()[0]
        assert baseline.splitlines()[0] == ("# Operation Parabellum baseline report"), (
            baseline.splitlines()[0]
        )

    def test_the_header_names_the_selected_package(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """The header names the package whose records are rendered.

        The version is deliberately not the manifest's: naming the manifest
        would let a record the report does not show supply the header's
        version, and the assertion would pass without reading the ledger.
        """
        ledger_path.write_text(
            json.dumps(
                _record(
                    "leynos/gamma",
                    "compliant",
                    package=SURVEY_PACKAGE,
                    version="9.9.9",
                )
            )
            + "\n",
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path, package=SURVEY_PACKAGE)

        assert f"Rule package: `{SURVEY_PACKAGE}` v9.9.9" in report, report
        assert sweep.RULE_PACKAGE not in report, report

    def test_the_header_names_the_versions_the_records_carry(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """A report spanning two versions names both, not the manifest's.

        The ledger is append-only and a campaign re-runs an updated package
        over part of the estate, so the records the report renders can be
        stamped by two versions at once. Claiming the current manifest
        version would describe versions the report does not show.

        The fixture versions are far from any version this package is likely
        to reach, and the second assertion names the fallback's exact
        spelling. Asserting that the manifest version appears nowhere would
        fail for no reason the day the manifest happened to match a fixture.
        """
        ledger_path.write_text(
            "".join(
                json.dumps(record) + "\n"
                for record in (
                    _record("leynos/alpha", "compliant", version="7.1.0"),
                    _record("leynos/beta", "noncompliant", version="7.2.0"),
                )
            ),
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path)

        assert f"Rule package: `{sweep.RULE_PACKAGE}` v7.1.0, v7.2.0" in report, report
        manifest = sweep.rule_version(sweep.RULE_PACKAGE)
        fallback = f"Rule package: `{sweep.RULE_PACKAGE}` v{manifest};"
        assert fallback not in report, report

    def test_the_header_names_the_makeutil_revisions_the_records_carry(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """The header names the revisions that judged the records it shows.

        The constant records the revision this checkout would stamp on a new
        audit. A ledger written elsewhere — by another worktree, or before a
        submodule update — carries its own, and naming the constant instead
        would credit the findings to a version of `makeutil` that never ran.
        """
        first = _record("leynos/alpha", "compliant")
        second = _record("leynos/beta", "compliant")
        first["makeutil_rev"] = "1" * 40
        second["makeutil_rev"] = "2" * 40
        ledger_path.write_text(
            "".join(json.dumps(record) + "\n" for record in (first, second)),
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path)

        assert "makeutil `111111111111, 222222222222`" in report, report
        assert sweep.MAKEUTIL_REV[:12] not in report, report

    def test_the_header_falls_back_to_the_manifest_without_records(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """An empty ledger has no record to name, so the manifest supplies one."""
        ledger_path.write_text("", encoding="utf-8")

        report = sweep.render_report(ledger_path)

        version = sweep.rule_version(sweep.RULE_PACKAGE)
        assert f"Rule package: `{sweep.RULE_PACKAGE}` v{version}" in report, report

    def test_an_empty_selection_renders_without_a_finding_table(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """A package with no records yet renders a readable empty report.

        The survey's first run happens before any record exists, so the
        renderer must not assume a table has rows.
        """
        ledger_path.write_text(
            json.dumps(_record("leynos/alpha", "compliant")) + "\n",
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path, package=SURVEY_PACKAGE)

        assert "leynos/alpha" not in report, report
        assert "Table 2" not in report, (
            f"an empty table should not be captioned: {report}"
        )
        assert not any(line.startswith("| Rule ") for line in report.splitlines()), (
            report
        )


class TestDistinctRepositoryCounts:
    """Per-rule counts deduplicate repositories and carry severity."""

    @staticmethod
    def _rule_cells(report: str, rule_id: str) -> list[str]:
        """Return the data cells of *rule_id*'s row in the per-rule table."""
        row = next(
            line for line in report.splitlines() if line.startswith(f"| {rule_id} ")
        )
        return [cell.strip() for cell in row.strip().strip("|").split("|")]

    def test_the_caption_precedes_the_per_rule_table(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """The second table is captioned like the first, before its header."""
        ledger_path.write_text(
            json.dumps(
                _record(
                    "leynos/gamma",
                    "noncompliant",
                    package=SURVEY_PACKAGE,
                    findings=[_finding("NC-007")],
                )
            )
            + "\n",
            encoding="utf-8",
        )

        lines = sweep.render_report(ledger_path, package=SURVEY_PACKAGE).splitlines()
        heading = lines.index("## Repositories by rule")
        header = next(i for i, line in enumerate(lines) if line.startswith("| Rule "))

        assert lines[heading + 2].startswith("Table 2:"), lines[heading : header + 1]
        assert header == heading + 4, lines[heading : header + 1]

    def test_one_repository_counts_once_however_many_findings_it_has(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """Distinct-repository counts deduplicate; occurrence counts do not."""
        ledger_path.write_text(
            json.dumps(
                _record(
                    "leynos/gamma",
                    "noncompliant",
                    package=SURVEY_PACKAGE,
                    findings=[
                        _finding("NC-007", message="first spawn"),
                        _finding("NC-007", message="second spawn"),
                    ],
                )
            )
            + "\n",
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path, package=SURVEY_PACKAGE)
        cells = self._rule_cells(report, "NC-007")

        assert cells[2] == "1", f"one repository should count once: {cells}"
        assert "- NC-007: 2" in report, (
            f"both occurrences should still be counted: {report}"
        )

    def test_a_warning_noncompliant_finding_counts_as_would_fail(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """Warning-phase evidence is exactly the promotion decision's input.

        A `warning` noncompliant finding does not block today, but promoting
        the package to `error` is what the survey exists to justify, so the
        repository must be counted as one that would fail.
        """
        ledger_path.write_text(
            json.dumps(
                _record(
                    "leynos/gamma",
                    "noncompliant",
                    package=SURVEY_PACKAGE,
                    findings=[_finding("NC-008", severity="warning")],
                )
            )
            + "\n",
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path, package=SURVEY_PACKAGE)
        cells = self._rule_cells(report, "NC-008")

        assert cells[1] == "warning", f"the severity should be shown: {cells}"
        assert cells[2] == "1", f"the repository is noncompliant: {cells}"
        assert cells[4] == "1", f"it would fail once promoted: {cells}"

    def test_indeterminate_only_evidence_is_counted_separately(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """Unresolved evidence is reported apart from a noncompliance.

        A repository whose only evidence for a rule is indeterminate is not
        the same finding as one that provably violates it; both would block
        after promotion, but only the second is a defect to fix.
        """
        records = [
            _record(
                "leynos/gamma",
                "noncompliant",
                findings=[_finding("NC-007")],
            ),
            _record(
                "leynos/delta",
                "indeterminate",
                findings=[_finding("NC-007", verdict="indeterminate")],
            ),
        ]
        ledger_path.write_text(
            "".join(json.dumps(record) + "\n" for record in records),
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path, package=sweep.RULE_PACKAGE)
        cells = self._rule_cells(report, "NC-007")

        assert cells[2] == "1", f"gamma is noncompliant: {cells}"
        assert cells[3] == "1", f"delta is indeterminate-only: {cells}"
        assert cells[4] == "2", f"both would block after promotion: {cells}"

    def test_a_compliant_finding_is_not_counted(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """Only noncompliant and indeterminate evidence reaches the counts."""
        ledger_path.write_text(
            json.dumps(
                _record(
                    "leynos/alpha",
                    "compliant",
                    findings=[_finding("QG-001", verdict="compliant")],
                )
            )
            + "\n",
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path, package=sweep.RULE_PACKAGE)

        assert not any(line.startswith("| QG-001 ") for line in report.splitlines()), (
            report
        )

    def test_counts_use_each_repositorys_latest_record(
        self,
        ledger_path: pathlib.Path,
    ) -> None:
        """A fixed repository is not still counted from its earlier record."""
        records = [
            _record(
                "leynos/gamma",
                "noncompliant",
                findings=[_finding("NC-007")],
            ),
            _record(
                "leynos/gamma",
                "compliant",
                audited_at="2026-07-19T17:00:00Z",
                findings=[],
            ),
        ]
        ledger_path.write_text(
            "".join(json.dumps(record) + "\n" for record in records),
            encoding="utf-8",
        )

        report = sweep.render_report(ledger_path, package=sweep.RULE_PACKAGE)

        assert not any(line.startswith("| NC-007 ") for line in report.splitlines()), (
            f"the fixed repository should no longer be counted: {report}"
        )
