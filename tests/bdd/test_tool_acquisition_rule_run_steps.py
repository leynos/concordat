"""Behavioural tests for `concordat artefact rule run` on tool-acquisition.

These scenarios run the real policy over real workflow documents through
`cli.main`, so they cover the whole boundary an operator meets: a checkout on
disk, the envelope built from it, Conftest's verdict, the process exit status
and the rendered table. The Rego suite proves the clauses; this proves the
command delivers them, and that a warning finding does not fail the run.
"""

from __future__ import annotations

import re
import typing as typ

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from concordat import cli

from .conftest import RunResult

if typ.TYPE_CHECKING:
    import pathlib

scenarios("features/tool_acquisition_rule_run.feature")

RULE_ID: typ.Final = "tool-acquisition"

_WORKFLOW_TEMPLATE: typ.Final = """\
name: CI
on: pull_request
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
{steps}
"""

_ACTION: typ.Final = "leynos/shared-actions/.github/actions/install-nixie"

_INSTALL_NIXIE: typ.Final = f"      - uses: {_ACTION}@{'0' * 40}\n"

_CARGO_INSTALL_MERMAN: typ.Final = """\
      - name: Install Merman CLI
        run: cargo install merman-cli --version 0.7.0 --locked
"""

_CHAINED_NEXTEST: typ.Final = """\
      - name: Install nextest
        run: |
          if ! command -v cargo-nextest; then
            cd /tmp && cargo install --locked cargo-nextest
          fi
"""

_OWN_CRATE: typ.Final = """\
      - name: Install the CLI under test
        run: cargo install --locked --path crates/my-cli
"""

_BINSTALL_MERMAN: typ.Final = """\
      - name: Install Merman CLI
        run: cargo binstall --no-confirm merman-cli@0.7.0
"""

_TAIKI_BINSTALL: typ.Final = """\
      - name: Install cargo-binstall
        uses: taiki-e/install-action@v2
        with:
          tool: cargo-binstall@1.20.1
"""

_MERMAID_CLI: typ.Final = f"""\
{_INSTALL_NIXIE}\
      - name: Install Mermaid CLI
        run: |
          bun install --global @mermaid-js/mermaid-cli@11.9.0
          bun x @puppeteer/browsers install chrome-headless-shell
"""

_MERMAN_ONLY: typ.Final = f"""\
{_INSTALL_NIXIE}\
      - name: Validate diagrams
        run: nixie --renderer merman
      - name: Browser tests
        run: npx puppeteer browsers install chrome && npm test
"""

_CARGO_DYLINT: typ.Final = """\
      - name: Install Dylint
        run: cargo install --locked cargo-dylint
"""

_MAKEFILE: typ.Final = "tables:\n\t@cargo install --locked mdtablefix\n"

_MALFORMED: typ.Final = "name: CI\non: [unterminated\njobs: {\n"


@pytest.fixture
def acquisition_checkout(tmp_path: pathlib.Path) -> pathlib.Path:
    """Provide the checkout directory one scenario audits."""
    return tmp_path / "checkout"


def _write_workflow(checkout: pathlib.Path, text: str) -> None:
    """Write one workflow document into the checkout."""
    workflows = checkout / ".github" / "workflows"
    workflows.mkdir(parents=True, exist_ok=True)
    (workflows / "ci.yml").write_text(text, encoding="utf-8")


def _write_steps(checkout: pathlib.Path, steps: str) -> None:
    """Write a one-job workflow holding *steps*."""
    _write_workflow(checkout, _WORKFLOW_TEMPLATE.format(steps=steps.rstrip("\n")))


@given("a workflow that installs Merman through install-nixie")
def given_install_nixie(acquisition_checkout: pathlib.Path) -> None:
    """Write a workflow that uses the shared prebuilt-install action."""
    _write_steps(acquisition_checkout, _INSTALL_NIXIE)


@given("a workflow that runs cargo install merman-cli")
def given_cargo_install_merman(acquisition_checkout: pathlib.Path) -> None:
    """Write the source build the rule exists to find."""
    _write_steps(acquisition_checkout, _CARGO_INSTALL_MERMAN)


@given("a workflow that chains cargo install cargo-nextest under a conditional")
def given_chained_install(acquisition_checkout: pathlib.Path) -> None:
    """Write an indented install chained after a directory change."""
    _write_steps(acquisition_checkout, _CHAINED_NEXTEST)


@given("a workflow that runs cargo install with a path from the checkout")
def given_own_crate(acquisition_checkout: pathlib.Path) -> None:
    """Write an install of the repository's own crate."""
    _write_steps(acquisition_checkout, _OWN_CRATE)


@given("a Makefile whose recipe runs cargo install mdtablefix")
def given_makefile_recipe(acquisition_checkout: pathlib.Path) -> None:
    """Write a Makefile recipe that compiles mdtablefix."""
    acquisition_checkout.mkdir(parents=True, exist_ok=True)
    (acquisition_checkout / "Makefile").write_text(_MAKEFILE, encoding="utf-8")


@given("a workflow that runs cargo binstall merman-cli")
def given_binstall_merman(acquisition_checkout: pathlib.Path) -> None:
    """Write a hand-rolled prebuilt install of a tool with its own action."""
    _write_steps(acquisition_checkout, _BINSTALL_MERMAN)


@given("a workflow that installs cargo-binstall through taiki-e/install-action")
def given_taiki_binstall(acquisition_checkout: pathlib.Path) -> None:
    """Write a hand-rolled cargo-binstall install through a third-party action."""
    _write_steps(acquisition_checkout, _TAIKI_BINSTALL)


@given("a workflow that installs Mermaid CLI beside install-nixie")
def given_mermaid_cli(acquisition_checkout: pathlib.Path) -> None:
    """Write the redundant browser install the rule blocks."""
    _write_steps(acquisition_checkout, _MERMAID_CLI)


@given("a workflow that validates diagrams with Merman and tests with Puppeteer")
def given_merman_only(acquisition_checkout: pathlib.Path) -> None:
    """Write a browser-free diagram gate beside an unrelated browser test."""
    _write_steps(acquisition_checkout, _MERMAN_ONLY)


@given("a workflow that runs cargo install cargo-dylint")
def given_cargo_dylint(acquisition_checkout: pathlib.Path) -> None:
    """Write a Whitaker tool install, which another rule owns."""
    _write_steps(acquisition_checkout, _CARGO_DYLINT)


@given("a workflow that is not valid YAML")
def given_malformed(acquisition_checkout: pathlib.Path) -> None:
    """Write a workflow the reader cannot decode."""
    _write_workflow(acquisition_checkout, _MALFORMED)


@when("I audit the checkout for tool acquisition")
def when_audit_checkout(
    acquisition_checkout: pathlib.Path,
    cli_invocation: dict[str, RunResult],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Invoke the command and record its output and exit status."""
    try:
        returncode = cli.main(
            ["artefact", "rule", "run", RULE_ID, "--repo", str(acquisition_checkout)],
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
    # `noncompliant` contains `compliant`, so the verdict must match as a whole
    # word or a noncompliant row would satisfy this step.
    assert re.search(r"\bcompliant\b", stdout), stdout
    assert "TA-0" not in stdout, stdout
    assert "EN-001" not in stdout, stdout


@then(parsers.cfparse('the audit output reports "{rule_id}" "{text}"'))
def then_audit_reports(
    cli_invocation: dict[str, RunResult], rule_id: str, text: str
) -> None:
    """Assert the rendered finding names its rule and carries *text*."""
    stdout = cli_invocation["result"].stdout
    assert rule_id in stdout, stdout
    assert text in stdout, stdout
