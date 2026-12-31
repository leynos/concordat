"""Exercise the rust-consumer-compatibility rule through the operator CLI."""

from __future__ import annotations

import typing as typ

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from concordat import cli

from .conftest import RunResult

if typ.TYPE_CHECKING:
    import pathlib

scenarios("features/rust_consumer_compatibility_rule_run.feature")

TABLE = """[package.metadata.df12.consumer]
canary = "consumer/canary.rs"
no-default-features = true
"""
NEVER = "publish = false"
MSRV = 'rust-version = "1.90"'


def _package(*lines: str, name: str = "one") -> str:
    """Return a package manifest holding *lines* after its name."""
    body = "\n".join(lines)
    return f'[package]\nname = "{name}"\nversion = "0.1.0"\n{body}\n'


def _library(manifest: str, directory: str = "") -> dict[str, str]:
    """Return the files of one library crate."""
    return {f"{directory}Cargo.toml": manifest, f"{directory}src/lib.rs": ""}


def _workspace(**members: str) -> dict[str, str]:
    """Return a virtual workspace with one library per member."""
    files = {"Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n'}
    for name, manifest in members.items():
        files |= _library(manifest, f"crates/{name}/")
    return files


def _excepted(review_by: str, *, issue: str, package: str = "one") -> dict[str, str]:
    """Return an undeclared library with one exception recorded."""
    concordat = (
        "language:\n  rust:\n    consumer:\n      exceptions:\n"
        f"        - package: {package}\n          clause: FC-001\n"
        "          reason: Not decided yet.\n"
        f"          issue: '{issue}'\n          review_by: {review_by}\n"
    )
    return _library(_package(MSRV)) | {".concordat": concordat}


ISSUE = "https://github.com/leynos/example/issues/1"
CHECKOUTS: dict[str, dict[str, str]] = {
    "a compliant single library": _library(_package(MSRV, TABLE)),
    "a compliant workspace": _workspace(
        one=_package(MSRV, TABLE), two=_package(MSRV, TABLE, name="two")
    ),
    "an application only": {
        "Cargo.toml": _package(NEVER),
        "src/main.rs": "fn main() {}\n",
    },
    "internal libraries only": _library(_package(NEVER)),
    "a mixed workspace": _workspace(
        one=_package(MSRV, TABLE), two=_package(NEVER, name="two")
    ),
    "covered by a live exception": _excepted("2999-01-01", issue=ISSUE),
    "a library that does not say": _library(_package(MSRV)),
    "public without rust-version": _library(_package(TABLE)),
    "registry-bound without a table": _library(
        _package(MSRV, 'publish = ["internal"]')
    ),
    "contradictory": _library(_package(NEVER, TABLE)),
    "excluding without a reason": _library(
        _package(
            MSRV,
            TABLE + 'internal-features = [{ name = "x", reason = "" }]',
            "[features]\nx = []",
        )
    ),
    "excepted past its date": _excepted("2020-01-01", issue=ISSUE),
    "excepted without an issue": _excepted("2999-01-01", issue=""),
    "excepted for a missing package": _excepted(
        "2999-01-01", issue=ISSUE, package="other"
    ),
    "holding an unreadable member": _workspace(one="[package\n"),
}


@pytest.fixture
def consumer_checkout(tmp_path: pathlib.Path) -> pathlib.Path:
    """Return the scenario's isolated checkout directory."""
    return tmp_path


@given(parsers.parse('a Rust repository that is "{shape}"'))
def given_repository(consumer_checkout: pathlib.Path, shape: str) -> None:
    """Write the named repository's files."""
    for relative, text in CHECKOUTS[shape].items():
        path = consumer_checkout / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


@when("I audit consumer compatibility")
def when_audit(
    consumer_checkout: pathlib.Path,
    cli_invocation: dict[str, RunResult],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Record the real CLI's table, diagnostics and exit status."""
    try:
        code = cli.main([
            "artefact",
            "rule",
            "run",
            "rust-consumer-compatibility",
            "--repo",
            str(consumer_checkout),
        ])
    except SystemExit as error:
        code = int(error.code or 0)
    captured = capsys.readouterr()
    cli_invocation["result"] = RunResult(
        stdout=captured.out, stderr=captured.err, returncode=code
    )


@then("the consumer audit exits successfully")
def then_status(cli_invocation: dict[str, RunResult]) -> None:
    """Every finding is advisory, so the exit status is zero."""
    result = cli_invocation["result"]
    assert result.returncode == 0, result.stderr or result.stdout


@then(parsers.parse('the consumer audit output contains "{finding}"'))
def then_output(cli_invocation: dict[str, RunResult], finding: str) -> None:
    """Assert the actual rendered verdict or message."""
    output = cli_invocation["result"].stdout
    if finding == "compliant":
        assert f"rust-consumer-compatibility: {finding}" in output.splitlines(), output
    else:
        assert finding in output, output
