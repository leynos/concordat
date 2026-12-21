"""Build the `policy-input/test-parallelism` envelope.

The estate runs tests and linters in parallel by default: `pytest` under
xdist, Rust tests under nextest with no thread cap, `pylint` with `--jobs`.
This envelope records the facts the policy needs to hold a repository to that:

- every test or lint command in the root Makefile (and the files it includes)
  and in every workflow and composite action, each with a state of `parallel`,
  `serial` or `unresolved` (`test_parallelism_commands`);
- the serial test groups and profiles of `.config/nextest.toml`;
- the `#[serial]` attributes of the Rust sources, with their keys and whether a
  "stays serial because" comment gives the reason;
- the pytest and pylint configuration that can turn parallelism on for every
  run;
- every file or line the audit could not read, which the policy reports as
  indeterminate rather than guessing.

The file readers are `markdown_envelope`'s, so every envelope shares one
containment guard: no policy input is read from outside the checkout.
"""

from __future__ import annotations

import typing as typ

from .makefile_facts import MakefileInspector, inspect_makefile
from .markdown_envelope import (
    OPERATION_PROBE_PATH,
    OPERATION_READ_MAKEFILE,
    Repository,
    is_file,
    load_workflows,
    resolved_root,
    within_checkout,
)
from .nested_cargo import origin_slug
from .test_parallelism_files import (
    NEXTEST_CONFIG,
    SerialFile,
    nextest_uses,
    read_config,
    serial_files,
)
from .test_parallelism_make import Reader, distinct, makefile_uses
from .test_parallelism_workflows import workflow_uses
from .uv_gate_envelope import load_actions

if typ.TYPE_CHECKING:
    import pathlib

    from .test_parallelism_commands import Config, Use

__all__ = [
    "ENVELOPE_KIND",
    "ENVELOPE_SCHEMA_VERSION",
    "ParallelismEnvelope",
    "build_test_parallelism_envelope",
]

OPERATION_READ_NEXTEST: typ.Final = "read-nextest-config"
ENVELOPE_SCHEMA_VERSION: typ.Final = 1
ENVELOPE_KIND: typ.Final = "policy-input/test-parallelism"


class ConfigFact(typ.TypedDict):
    """What the repository's tool configuration says about parallelism."""

    pytest_parallel: bool
    pylint_jobs: bool


class Applicability(typ.TypedDict):
    """Evidence about which inputs the checkout has."""

    root_makefile: bool
    workflow_files: int


class ParallelismEnvelope(typ.TypedDict):
    """The `policy-input/test-parallelism` document."""

    schema_version: int
    kind: str
    repository: Repository
    applicability: Applicability
    config: ConfigFact
    uses: list[Use]
    serial_files: list[SerialFile]
    problems: list[str]


def _config_fact(config: Config) -> ConfigFact:
    """Return *config* as the envelope's plain mapping."""
    return {
        "pytest_parallel": config.pytest_parallel,
        "pylint_jobs": config.pylint_jobs,
    }


def build_test_parallelism_envelope(
    checkout: pathlib.Path,
    *,
    inspect: MakefileInspector = inspect_makefile,
) -> ParallelismEnvelope:
    """Assemble the test-parallelism policy input for one local checkout.

    Parameters
    ----------
    checkout:
        Path to the checkout under audit.
    inspect:
        Reads a Makefile's facts. The default is the pure query; the command
        boundary injects an observing one.

    An `OperationalRuleError` propagates if a Makefile cannot be parsed by
    `makeutil`, or a fact file resolves to a location outside the checkout.

    Returns
    -------
    ParallelismEnvelope
        The policy input document assembled from the checkout.
    """
    root = resolved_root(checkout)
    problems: list[str] = []
    config = read_config(checkout, problems)
    has_makefile = within_checkout(
        root, checkout / "Makefile", OPERATION_READ_MAKEFILE
    ) and (is_file(checkout / "Makefile", OPERATION_PROBE_PATH))
    workflows = [*load_workflows(checkout, root), *load_actions(checkout, root)]
    uses: list[Use] = []
    if has_makefile:
        uses.extend(makefile_uses(Reader(checkout, root, inspect, problems), config))
    uses.extend(workflow_uses(workflows, config, problems))
    if within_checkout(root, checkout / NEXTEST_CONFIG, OPERATION_READ_NEXTEST):
        uses.extend(nextest_uses(checkout, problems))
    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "kind": ENVELOPE_KIND,
        "repository": {"path": str(checkout), "name": origin_slug(checkout)},
        "applicability": {
            "root_makefile": has_makefile,
            "workflow_files": len(workflows),
        },
        "config": _config_fact(config),
        "uses": distinct(uses),
        "serial_files": serial_files(checkout, problems),
        "problems": sorted(set(problems)),
    }
