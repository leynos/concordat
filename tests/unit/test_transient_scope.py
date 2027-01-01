"""Exercise scope lifecycle findings against real Make, Bash and workflow inputs."""

from __future__ import annotations

import pathlib
import subprocess

import pytest

from concordat.rules import runner

RULE = "transient-scope-lifecycle"
EXAMPLES = pathlib.Path("platform-standards/canon/lint-rules") / RULE / "examples"


@pytest.mark.parametrize(
    ("command", "verdict"),
    [
        ("systemd-run --user --scope true # --collect", "noncompliant"),
        ("systemd-run --scope echo --collect", "noncompliant"),
        ("systemd-run --scope --collect true", "indeterminate"),
        ("systemd-run --scope -G true", "indeterminate"),
        ("systemd-run --scope -p CollectMode=inactive-or-failed true", "indeterminate"),
        ("systemd-run --scope --collect true | tee out", "noncompliant"),
        ("set -o pipefail; systemd-run --scope -G false | tee out", "indeterminate"),
        ("systemd-run --user --unit=$NAME backup", None),
        ("systemd-run --scope --collect true || true", "noncompliant"),
        ("systemd-run --scope --collect --wait true", "noncompliant"),
        ('systemd-run --scope "$OPTIONS" true', "indeterminate"),
        ("echo 'systemd-run --scope true'", None),
        ("systemd-run --user --unit=backup true", None),
        ("systemctl status backup", None),
        ("# systemd-run --scope false", None),
        ("systemd-run --nice 5 --scope true", "noncompliant"),
        ("env FOO=bar systemd-run --scope true", "noncompliant"),
        ("sudo -u nobody systemd-run --scope true", "noncompliant"),
    ],
)
def test_shell_verdict(
    tmp_path: pathlib.Path, command: str, verdict: str | None
) -> None:
    """Only arguments belonging to an executed launcher count."""
    (tmp_path / "run.sh").write_text(f"#!/bin/bash\n{command}\n", encoding="utf-8")
    result = runner.run_rule(RULE, tmp_path)
    assert [(f.line, f.verdict) for f in result.findings] == (
        [(2, verdict)] if verdict else []
    )


def test_make_and_workflow(tmp_path: pathlib.Path) -> None:
    """Report the recipe line and the workflow run step, with Make expansion."""
    (tmp_path / "Makefile").write_text(
        "FLAGS = --user --scope\ncheck:\n\tsystemd-run $(FLAGS) test\n",
        encoding="utf-8",
    )
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        "on: push\njobs:\n  check:\n    steps:\n"
        "      - run: systemd-run --scope true\n",
        encoding="utf-8",
    )
    result = runner.run_rule(RULE, tmp_path)
    assert {(f.path, f.line, f.verdict) for f in result.findings} == {
        ("Makefile", 3, "noncompliant"),
        (".github/workflows/ci.yml", 5, "noncompliant"),
    }


@pytest.mark.parametrize("name", ["automatic", "deferred"])
def test_verified_wrapper_requires_the_entire_contract(
    tmp_path: pathlib.Path, name: str
) -> None:
    """Removing status propagation or teardown invalidates the approved wrapper."""
    text = (EXAMPLES / f"{name}.sh").read_text(encoding="utf-8")
    script = tmp_path / "run.sh"
    script.write_text(text, encoding="utf-8")
    assert not runner.run_rule(RULE, tmp_path).findings
    script.write_text(
        text.replace("trap cleanup EXIT", "true").replace('exit "$status"', "exit 0"),
        encoding="utf-8",
    )
    assert runner.run_rule(RULE, tmp_path).findings


@pytest.mark.parametrize(
    ("wrapper", "snapshot", "expected"),
    [
        ("automatic", "", 37),
        ("deferred", "LoadState=loaded\nResult=timeout", 0),
        ("deferred", "LoadState=not-found\nResult=success", 1),
        ("deferred", "LoadState=loaded\nResult=success", 1),
        ("deferred", "unavailable", 23),
    ],
)
def test_wrapper_status_and_teardown(
    tmp_path: pathlib.Path, wrapper: str, snapshot: str, expected: int
) -> None:
    """Exercise real shell traps under failed payloads, assertions and probes."""
    for name, body in {
        "systemd-run": "echo diagnostic >&2\nexit 37",
        "systemctl": (
            'echo "$*" >>"$TMPDIR/calls"\n'
            'if [ "$2" = show ]; then\n'
            '  [ "$SNAPSHOT" != unavailable ] || exit 23\n'
            '  echo "$SNAPSHOT"\nfi'
        ),
    }.items():
        tool = tmp_path / name
        tool.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        tool.chmod(0o700)
    env = {
        "PATH": f"{tmp_path}:/usr/bin:/bin",
        "TMPDIR": str(tmp_path),
        "SNAPSHOT": snapshot,
    }
    result = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - Fixed wrapper, isolated test tools.
        ["/bin/bash", EXAMPLES / f"{wrapper}.sh", "false"],
        env=env,
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )
    assert result.returncode == expected, result.stderr
    identity, log = result.stderr.strip().split()
    unit = identity.removeprefix("scope=")
    text = pathlib.Path(log.removeprefix("log=")).read_text(encoding="utf-8")
    assert "diagnostic" in text
    assert f"scope={unit} launcher_status=37" in text
    if wrapper == "deferred":
        assert (tmp_path / "calls").read_text(encoding="utf-8").splitlines() == [
            f"--user show {unit} -p LoadState -p Result",
            f"--user reset-failed {unit}",
        ]


def test_live_timeout_evidence_is_not_collection(tmp_path: pathlib.Path) -> None:
    """Immediate collection would destroy the deferred contract's evidence."""
    text = (EXAMPLES / "deferred.sh").read_text(encoding="utf-8")
    (tmp_path / "bad.sh").write_text(
        text.replace("--scope ", "--scope --collect "), encoding="utf-8"
    )
    assert runner.run_rule(RULE, tmp_path).findings


def test_script_discovery(tmp_path: pathlib.Path) -> None:
    """Inspect GitHub scripts and skip caches, links and unrelated files."""
    for relative in (".github/ci.sh", ".cache/ci.sh", "test.txt", "check.bash"):
        target = tmp_path / relative
        target.parent.mkdir(exist_ok=True)
        target.write_text("systemd-run --scope true", encoding="utf-8")
    (tmp_path / "link.sh").symlink_to(tmp_path / "check.bash")
    result = runner.run_rule(RULE, tmp_path)
    assert {f.path for f in result.findings} == {".github/ci.sh", "check.bash"}


def test_composite_run_steps(tmp_path: pathlib.Path) -> None:
    """Inspect a composite shell step and ignore uses steps and descriptions."""
    folder = tmp_path / ".github/actions/example"
    folder.mkdir(parents=True)
    (folder / "action.yml").write_text(
        "description: systemd-run --scope skip\nruns:\n  using: composite\n"
        "  steps:\n    - uses: actions/checkout@v4\n"
        "    - run: systemd-run --scope check\n      shell: bash\n",
        encoding="utf-8",
    )
    result = runner.run_rule(RULE, tmp_path)
    assert [f.line for f in result.findings] == [6]
