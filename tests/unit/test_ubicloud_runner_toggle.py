"""Exercise the runner toggle through the decoded workflow envelope."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules import runner

if typ.TYPE_CHECKING:
    import pathlib

TOGGLE = "vars.UBICLOUD_RUNNERS == 'off'"
FORK = "github.event.pull_request.head.repo.fork"
BOT = "github.actor == 'dependabot[bot]'"
REMOTE = "ubicloud-standard-2"
PUSH = "github.event_name == 'push'"
MAIN = "github.ref == 'refs/heads/main'"
SKIP = "vars.UBICLOUD_RUNNERS != 'off'"


def _choice(guard: str) -> str:
    """Return a runner choice with the supplied guard."""
    return "${{ " + guard + " && 'ubuntu-latest' || 'ubicloud-standard-2' }}"


@pytest.mark.parametrize(
    ("setting", "expected"),
    [
        ("runs-on: ubuntu-latest", "compliant"),
        (f"runs-on: {REMOTE}", "noncompliant"),
        (f"runs-on: [{REMOTE}, linux]", "noncompliant"),
        (f"runs-on: {_choice(TOGGLE)}", "compliant"),
        (f"runs-on: {_choice(f'({FORK} || {BOT} || {TOGGLE})')}", "compliant"),
        (f"runs-on: {_choice(f'({TOGGLE} || {FORK})')}", "compliant"),
        (
            "runs-on: " + _choice(f"(({TOGGLE} || {PUSH} && {MAIN}) || {FORK})"),
            "compliant",
        ),
        (f"runs-on: {_choice(f'({BOT} && {TOGGLE} || {FORK})')}", "noncompliant"),
        (f"runs-on: {_choice(f'(({TOGGLE} || {FORK}) && {BOT})')}", "noncompliant"),
        (f"runs-on: {_choice(f'!({TOGGLE} || {FORK})')}", "noncompliant"),
        (f"runs-on: {_choice(f'!({TOGGLE})')}", "noncompliant"),
        (f"runs-on: {_choice(f'{FORK} || {TOGGLE}')}", "noncompliant"),
        (
            f"runs-on: {_choice(TOGGLE.replace('==', '!='))}",
            "noncompliant",
        ),
        (f"runs-on: {_choice(TOGGLE.replace('off', 'on'))}", "noncompliant"),
        (
            (
                "runs-on: ${{ " + TOGGLE + " && 'ubicloud-standard-2' "
                "|| 'ubuntu-latest' }}"
            ),
            "noncompliant",
        ),
        (f"runs-on: {_choice(f'({FORK} && {TOGGLE})')}", "noncompliant"),
        (f"runs-on: {_choice(BOT)}", "noncompliant"),
        (
            "uses: ./ci.yml\n    with:\n      runner: ubicloud-standard-4",
            "noncompliant",
        ),
        (f"uses: ./ci.yml\n    with:\n      runner: {_choice(TOGGLE)}", "compliant"),
        (
            "runs-on: ubuntu-latest\n    steps:\n      - run: echo ubicloud-standard-4",
            "compliant",
        ),
        (
            (
                "runs-on: ${{ matrix.runner }}\n"
                "    strategy:\n      matrix:\n        runner: "
                "[ubuntu-latest, ubicloud-standard-2]"
            ),
            "noncompliant",
        ),
        (f"if: {SKIP}\n    runs-on: {REMOTE}", "compliant"),
        (
            f"if: ${{{{ {SKIP} && ({FORK} || {BOT}) }}}}\n    runs-on: {REMOTE}",
            "compliant",
        ),
        (f"if: {SKIP} || {BOT}\n    runs-on: {REMOTE}", "noncompliant"),
        (f"if: ({SKIP} && {BOT}) || {FORK}\n    runs-on: {REMOTE}", "noncompliant"),
        (f"if: ${{{{ !({SKIP}) }}}}\n    runs-on: {REMOTE}", "noncompliant"),
        (
            (
                "runs-on: ${{ matrix['runner'] }}\n"
                f"    strategy:\n      matrix:\n        runner: [{REMOTE}]"
            ),
            "noncompliant",
        ),
        (
            (
                "runs-on: ${{ matrix.config.runner }}\n"
                "    strategy:\n      matrix:\n        config:\n"
                f"          - {{runner: ubuntu-latest, image: {REMOTE}}}"
            ),
            "compliant",
        ),
        (
            (
                "runs-on: ${{ matrix.config.runner }}\n"
                "    strategy:\n      matrix:\n        include:\n"
                f"          - config: {{runner: {REMOTE}}}"
            ),
            "noncompliant",
        ),
        (
            (
                "runs-on: ${{ " + TOGGLE + " && 'ubuntu-latest' || matrix.runner }}\n"
                f"    strategy:\n      matrix:\n        runner: [{REMOTE}]"
            ),
            "compliant",
        ),
        (
            (
                "runs-on: ${{ " + BOT + " && 'ubuntu-latest' || matrix.runner }}\n"
                f"    strategy:\n      matrix:\n        runner: [{REMOTE}]"
            ),
            "noncompliant",
        ),
        ("runs-on: [", "indeterminate"),
    ],
)
def test_runner_toggle(tmp_path: pathlib.Path, setting: str, expected: str) -> None:
    """Check runner choices without searching unrelated workflow strings."""
    path = tmp_path / ".github/workflows/ci.yml"
    path.parent.mkdir(parents=True)
    path.write_text(f"on: push\njobs:\n  check:\n    {setting}\n", encoding="utf-8")
    result = runner.run_rule("ubicloud-runner-toggle", tmp_path)
    assert result.verdict == expected
    if expected != "compliant":
        assert {finding.path for finding in result.findings} == {
            ".github/workflows/ci.yml"
        }
