"""Operation Parabellum estate sweep driver.

Clones each Rust repository named in ``docs/parabellum/estate.yaml`` at its
current default-branch head, audits it with the selected rule package, and
appends one JSON record per repository to the append-only campaign ledger
``docs/parabellum/ledger.jsonl``. The default package is
``rust-makefile-baseline``; ``--package`` selects another installed package,
which is how a survey campaign shares the ledger without disturbing the
baseline. A repository already ledgered at the same commit under the same
package and package version is skipped unless ``--force`` is given, so an
interrupted sweep is resumed by re-running the same command.

Audit-only: the sweep never writes to any estate repository.

Manifest decoding, the ledger schema, and report rendering live in sibling
modules. This entry point binds the Git, checkout and JSONL adapters to
the inventory policy in `parabellum_policy` and exposes the CLI.

Usage from the repository root::

    uv run python -m scripts.parabellum_sweep \
        [--only a,b] [--limit N] [--force] [--package PACKAGE]
"""

from __future__ import annotations

import dataclasses
import pathlib  # ruff: ignore[typing-only-standard-library-import] - Cyclopts reads Path annotations at runtime.
import sys
import typing as typ

from cyclopts import App, Parameter

from concordat.errors import OperationalRuleError
from concordat.rules import RuleRunResult
from scripts.parabellum_checkout import clone_and_audit, resolve_head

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
from scripts.parabellum_policy import SweepOptions, SweepPorts, sweep_estate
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


app = App(name="parabellum-sweep")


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


@dataclasses.dataclass(slots=True)
class _JsonLedger:
    """Bind resume checks to the selected package and version."""

    path: pathlib.Path
    package: str
    version: str
    records: Ledger = dataclasses.field(init=False)

    def __post_init__(self) -> None:
        """Load the resume view once for this campaign."""
        self.records = _load_ledger(self.path)

    def contains(self, repository: str, commit: str | None) -> bool:
        """Check the selected campaign for a prior decision."""
        return _already_ledgered(
            self.records,
            repository,
            commit_sha=commit,
            package=self.package,
            package_version=self.version if commit is not None else None,
        )

    def append(self, record: LedgerRecord) -> None:
        """Append durably before advancing the local resume view."""
        _append_record(self.path, self.records, record)


def run_sweep(
    *,
    estate_path: pathlib.Path = DEFAULT_ESTATE_PATH,
    ledger_path: pathlib.Path = DEFAULT_LEDGER_PATH,
    options: SweepOptions = _DEFAULT_SWEEP_OPTIONS,
    ports: SweepPorts | None = None,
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
    ports:
        Optional transport, checkout runner and campaign ledger.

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
    if ports is None:
        ledger = _JsonLedger(ledger_path, options.package, package_version)
        ports = SweepPorts(resolve_head, clone_and_audit, ledger)
    return sweep_estate(estate, options, package_version, ports)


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
    output.write_text(render_report(ledger, package=package), encoding="utf-8")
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
