"""Cross-process coordination tests for Parabellum sweeps."""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import subprocess
import sys
import time
import typing as typ

import pytest

if typ.TYPE_CHECKING:
    from pytest_mock import MockerFixture


def _ledger_lines(path: pathlib.Path) -> list[dict[str, typ.Any]]:
    """Read the sweep records from a JSONL ledger."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _kill_and_reap_worker(process: subprocess.Popen[str]) -> None:
    """Terminate an unfinished test worker before its context exits."""
    if process.poll() is None:
        process.kill()
        process.wait(timeout=5)


@contextlib.contextmanager
def _worker_context(
    command: list[str],
    repo_root: pathlib.Path,
    temp_dir: pathlib.Path,
) -> typ.Generator[subprocess.Popen[str]]:
    """Start a worker with an independent temp directory and immediate cleanup."""
    with subprocess.Popen(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed Python argv
        [*command, str(temp_dir / "ready")],
        cwd=repo_root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
        text=True,
        env={
            **os.environ,
            "TMPDIR": str(temp_dir),
            "TEMP": str(temp_dir),
            "TMP": str(temp_dir),
        },
    ) as process:
        try:
            yield process
        finally:
            _kill_and_reap_worker(process)


def _start_worker(
    stack: contextlib.ExitStack,
    command: list[str],
    repo_root: pathlib.Path,
    temp_dir: pathlib.Path,
) -> subprocess.Popen[str]:
    """Register the worker for cleanup immediately, before launching the next."""
    return stack.enter_context(_worker_context(command, repo_root, temp_dir))


def _wait_for_workers(temp_dirs: list[pathlib.Path], timeout: float = 5) -> None:
    """Wait for each worker to signal readiness before releasing the barrier."""
    deadline = time.monotonic() + timeout
    while not all((temp_dir / "ready").exists() for temp_dir in temp_dirs):
        if time.monotonic() >= deadline:
            pytest.fail("sweep workers did not become ready")
        time.sleep(0.01)


def test_wait_for_workers_accepts_ready_workers(tmp_path: pathlib.Path) -> None:
    """An already-ready worker need not wait at the barrier."""
    (tmp_path / "ready").touch()
    _wait_for_workers([tmp_path], timeout=0)


def test_wait_for_workers_rejects_unready_workers(tmp_path: pathlib.Path) -> None:
    """The barrier reports a worker that never signals readiness."""
    with pytest.raises(pytest.fail.Exception, match="did not become ready"):
        _wait_for_workers([tmp_path], timeout=0)


def test_concurrent_sweeps_share_ledger_without_duplicate_audits(
    tmp_path: pathlib.Path,
) -> None:
    """Separate sweep processes recheck the ledger after the first completes."""
    estate_path = tmp_path / "estate.yaml"
    ledger_path = tmp_path / "ledger.jsonl"
    start_path = tmp_path / "start"
    calls_path = tmp_path / "calls.txt"
    estate_path.write_text(
        "schema_version: 1\nowner: leynos\nrepositories:\n  - name: wireframe\n",
        encoding="utf-8",
    )
    worker = """
import pathlib, sys, time
from scripts import parabellum_sweep as sweep

estate_path, ledger_path, start_path, calls_path, ready_path = map(
    pathlib.Path, sys.argv[1:]
)
ready_path.touch()
while not start_path.exists():
    time.sleep(0.005)

def fake_clone_and_audit(owner, name, **_kwargs):
    with calls_path.open("a", encoding="utf-8") as calls_file:
        calls_file.write(f"{owner}/{name}\\n")
    time.sleep(0.2)
    result = sweep.RuleRunResult(
        rule_package=sweep.RULE_PACKAGE,
        verdict="compliant",
        findings=(),
    )
    return "a" * 40, result

sweep.resolve_head = lambda _owner, _name: "a" * 40
sweep.clone_and_audit = fake_clone_and_audit
sweep.run_sweep(estate_path=estate_path, ledger_path=ledger_path)
"""
    repo_root = pathlib.Path(__file__).resolve().parents[2]
    command = [
        sys.executable,
        "-c",
        worker,
        str(estate_path),
        str(ledger_path),
        str(start_path),
        str(calls_path),
    ]
    temp_dirs = [tmp_path / f"worker-{index}" for index in range(2)]
    for temp_dir in temp_dirs:
        temp_dir.mkdir()
    with contextlib.ExitStack() as stack:
        workers = [
            _start_worker(stack, command, repo_root, temp_dir) for temp_dir in temp_dirs
        ]
        _wait_for_workers(temp_dirs)
        start_path.touch()
        output = [process.communicate(timeout=5) for process in workers]

    assert [process.returncode for process in workers] == [0, 0], output
    assert calls_path.read_text(encoding="utf-8").splitlines() == ["leynos/wireframe"]
    assert len(_ledger_lines(ledger_path)) == 1


def test_worker_start_failure_reaps_previous_worker(
    mocker: MockerFixture, tmp_path: pathlib.Path
) -> None:
    """A failed second launch must not leave the first waiting at the barrier."""
    child = mocker.MagicMock(spec=subprocess.Popen)
    child.__enter__.return_value = child
    child.poll.return_value = None
    mocker.patch.object(
        subprocess, "Popen", side_effect=[child, OSError("second launch failed")]
    )
    command = [sys.executable, "-c", "pass"]
    with contextlib.ExitStack() as stack:
        _start_worker(stack, command, tmp_path, tmp_path)
        with pytest.raises(OSError, match="second launch failed"):
            _start_worker(stack, command, tmp_path, tmp_path)
    child.kill.assert_called_once_with()
    child.wait.assert_called_once_with(timeout=5)
