"""Behavioural tests for `concordat artefact rule run` on DB-005.

These scenarios run the real policy over a real configuration and real local
actions through `cli.main`, so they cover the whole boundary an operator
meets: a checkout on disk, the envelope built from it, Conftest's verdict, the
process exit status and the rendered table. The Rego suite proves the clauses;
this proves the command delivers them.
"""

from __future__ import annotations

import re
import typing as typ

import pygit2
import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from concordat import cli

from .conftest import RunResult

if typ.TYPE_CHECKING:
    import pathlib

scenarios("features/dependabot_update_shape_rule_run.feature")

RULE_ID: typ.Final = "dependabot-update-shape"

_CONFIG: typ.Final = """\
version: 2
updates:
  - package-ecosystem: cargo
    directory: /
    schedule:
      interval: {cargo_interval}
{cargo_day}    groups:
      rstest-bdd:
        patterns: ['rstest-bdd*']
      minor-and-patch:
        patterns: ['*']
{update_types}
  - package-ecosystem: github-actions
    directories:
{directories}
    schedule:
      interval: {actions_interval}
{actions_day}    groups:
      minor-and-patch:
        patterns: ['*']
        update-types: [minor, patch]
"""

_UPDATE_TYPES: typ.Final = "        update-types: [minor, patch]"
_COVERED: typ.Final = "      - /\n      - /.github/actions/*"
_ROOT_ONLY: typ.Final = "      - /"
_MONDAY: typ.Final = "      day: monday\n"


class _Cadence(typ.NamedTuple):
    """An update entry's interval and optional rendered `day` line."""

    interval: str
    day: str = ""


_DAILY: typ.Final = _Cadence("daily")
_WEEKLY_MONDAY: typ.Final = _Cadence("weekly", _MONDAY)


class _Shape(typ.NamedTuple):
    """The cargo and action cadences plus the remaining shape departures."""

    cargo: _Cadence
    actions: _Cadence
    update_types: str
    directories: str


_ESTATE_SHAPE: typ.Final = _Shape(_DAILY, _DAILY, _UPDATE_TYPES, _COVERED)
_WILDCARD_SHAPE: typ.Final = _Shape(_Cadence("weekly"), _DAILY, "", _COVERED)
_UNCOVERED_ACTION_SHAPE: typ.Final = _Shape(_DAILY, _DAILY, _UPDATE_TYPES, _ROOT_ONLY)

# The private registry the rule ships with, and a repository it does not name.
_PRIVATE_REPOSITORY: typ.Final = "leynos/dev-env-rocky"
_OTHER_REPOSITORY: typ.Final = "leynos/another-repository"
_PRIVATE_WILDCARD_STEP: typ.Final = (
    "a checkout registered as the private repository "
    "with a weekly ungrouped-majors wildcard"
)


@pytest.fixture
def dependabot_checkout(tmp_path: pathlib.Path) -> pathlib.Path:
    """Provide the checkout directory one scenario audits."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    return checkout


def _write_checkout(checkout: pathlib.Path, config: str) -> None:
    """Write the configuration and one composite action."""
    github = checkout / ".github"
    action = github / "actions" / "setup"
    action.mkdir(parents=True)
    (action / "action.yml").write_text(
        "runs:\n  using: composite\n  steps: []\n", encoding="utf-8"
    )
    (github / "dependabot.yml").write_text(config, encoding="utf-8")


def _write_shape(checkout: pathlib.Path, shape: _Shape) -> None:
    """Write the configuration for one Dependabot shape."""
    _write_checkout(
        checkout,
        _CONFIG.format(
            cargo_interval=shape.cargo.interval,
            cargo_day=shape.cargo.day,
            actions_interval=shape.actions.interval,
            actions_day=shape.actions.day,
            update_types=shape.update_types,
            directories=shape.directories,
        ),
    )


def _origin(checkout: pathlib.Path, slug: str) -> None:
    """Give the checkout a Git origin naming *slug*.

    This is the nested-Cargo rule suites' helper: the private registry is
    matched on the `owner/name` slug the DB-005 adapter reads from `origin`.
    """
    repository = pygit2.init_repository(str(checkout))
    repository.remotes.create("origin", f"git@github.com:{slug}.git")


def _weekly_checkout(checkout: pathlib.Path, *, slug: str, update_types: str) -> None:
    """Write a weekly checkout whose origin names *slug*.

    Both entries run weekly on Monday, matching the dev-env-rocky shape the
    exception was introduced for.
    """
    _origin(checkout, slug)
    _write_shape(
        checkout,
        _Shape(_WEEKLY_MONDAY, _WEEKLY_MONDAY, update_types, _COVERED),
    )


@given("a checkout with no Dependabot configuration")
def given_no_configuration(dependabot_checkout: pathlib.Path) -> None:
    """Leave the checkout without `.github/dependabot.yml`."""


@given("a checkout whose Dependabot configuration has the estate shape")
def given_estate_shape(dependabot_checkout: pathlib.Path) -> None:
    """Write a configuration that every clause accepts."""
    _write_shape(dependabot_checkout, _ESTATE_SHAPE)


@given("a checkout whose cargo entry runs weekly with an ungrouped-majors wildcard")
def given_weekly_wildcard(dependabot_checkout: pathlib.Path) -> None:
    """Write the pre-sweep shape: weekly, and a wildcard group taking majors."""
    _write_shape(dependabot_checkout, _WILDCARD_SHAPE)


@given("a checkout whose composite action is not in the github-actions directories")
def given_uncovered_action(dependabot_checkout: pathlib.Path) -> None:
    """Write the syrupy-mdast shape: workflows covered, the action not."""
    _write_shape(dependabot_checkout, _UNCOVERED_ACTION_SHAPE)


@given("a checkout whose Dependabot configuration is not YAML")
def given_unreadable_configuration(dependabot_checkout: pathlib.Path) -> None:
    """Write a configuration the envelope cannot decode."""
    _write_checkout(dependabot_checkout, "updates: [\n")


@given("a checkout registered as the private repository with weekly Monday entries")
def given_registered_private_weekly(dependabot_checkout: pathlib.Path) -> None:
    """Write the shipped exception: registered, weekly, and naming Monday."""
    _weekly_checkout(
        dependabot_checkout, slug=_PRIVATE_REPOSITORY, update_types=_UPDATE_TYPES
    )


@given("a checkout whose origin is another repository with a weekly configuration")
def given_unregistered_weekly(dependabot_checkout: pathlib.Path) -> None:
    """Write the same cadence under an identity the registry does not name."""
    _weekly_checkout(
        dependabot_checkout, slug=_OTHER_REPOSITORY, update_types=_UPDATE_TYPES
    )


@given(_PRIVATE_WILDCARD_STEP)
def given_registered_private_wildcard(dependabot_checkout: pathlib.Path) -> None:
    """Write the private cadence with a catch-all that also takes majors."""
    _weekly_checkout(dependabot_checkout, slug=_PRIVATE_REPOSITORY, update_types="")


@when("I audit the checkout for its Dependabot update shape")
def when_audit_checkout(
    dependabot_checkout: pathlib.Path,
    cli_invocation: dict[str, RunResult],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Invoke the command and record its output and exit status."""
    try:
        returncode = cli.main(
            ["artefact", "rule", "run", RULE_ID, "--repo", str(dependabot_checkout)],
        )
    except SystemExit as exc:
        returncode = int(exc.code or 0)
    captured = capsys.readouterr()
    cli_invocation["result"] = RunResult(
        stdout=captured.out,
        stderr=captured.err,
        returncode=returncode,
    )


@then(parsers.cfparse("the audit exit status is {code:d}"))
def then_audit_exit_status(cli_invocation: dict[str, RunResult], code: int) -> None:
    """Assert the recorded exit status."""
    result = cli_invocation["result"]
    assert result.returncode == code, result.stderr or result.stdout


@then("the audit table reports zero findings")
def then_audit_clean(cli_invocation: dict[str, RunResult]) -> None:
    """Assert the table names the compliant verdict and no findings."""
    stdout = cli_invocation["result"].stdout
    assert re.search(r"\bcompliant\b", stdout), stdout
    assert "DB-005" not in stdout, stdout


@then(parsers.cfparse('the audit output reports "{message}"'))
def then_audit_reports(cli_invocation: dict[str, RunResult], message: str) -> None:
    """Assert the rendered finding carries its rule and message."""
    stdout = cli_invocation["result"].stdout
    assert "DB-005" in stdout, stdout
    assert message in stdout, stdout
