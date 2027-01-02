"""Regression tests for bounded subprocess lifetime and output capture."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import typing as typ

import pytest

from concordat import bounded_subprocess

if typ.TYPE_CHECKING:
    import pathlib

    from pytest_mock import MockerFixture


def _process_is_running(pid: int) -> bool:
    """Report whether a POSIX process is alive rather than a reaped zombie."""
    ps_path = shutil.which("ps")
    if ps_path is None:
        pytest.skip("ps is required to verify POSIX process-group cleanup")
    result = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, no shell
        [ps_path, "-o", "stat=", "-p", str(pid)],
        capture_output=True,
        check=False,
        shell=False,
        text=True,
    )
    state = result.stdout.strip()
    return bool(state) and not state.startswith("Z")


@pytest.mark.parametrize("limit", [1, 2, 3, 8])
def test_short_stderr_limits_keep_a_recognizable_truncation_marker(limit: int) -> None:
    """Even a one-byte cap must say that stderr was truncated."""
    result = bounded_subprocess._stderr_bytes(b"x" * limit, limit, overflowed=True)

    assert len(result) <= limit
    assert result.endswith(b"!")


@pytest.mark.parametrize(
    ("setup_complete", "error", "returncode", "expected"),
    [
        (False, RuntimeError(), 0, True),
        (True, KeyboardInterrupt(), 0, True),
        (True, RuntimeError(), None, True),
        (True, RuntimeError(), 0, False),
    ],
)
def test_exception_cleanup_decision(
    *,
    setup_complete: bool,
    error: BaseException,
    returncode: int | None,
    expected: bool,
) -> None:
    """Clean up partial startup, interruption, or an unfinished child."""
    assert (
        bounded_subprocess._needs_process_cleanup(
            error, returncode, setup_complete=setup_complete
        )
        is expected
    )


@pytest.mark.skipif(os.name == "nt", reason="requires POSIX process groups")
@pytest.mark.parametrize(
    ("parent_lingers", "timeout"),
    [(True, 1.0), (False, 0.5)],
    ids=["live-parent", "exited-parent"],
)
def test_timeout_kills_a_descendant_that_keeps_the_pipes_open(
    tmp_path: pathlib.Path,
    *,
    parent_lingers: bool,
    timeout: float,
) -> None:
    """A descendant holding pipes open is stopped even if its parent exits."""
    descendant_pid_path = tmp_path / "descendant.pid"
    descendant_code = "import time; time.sleep(10)"
    code = (
        "import pathlib, subprocess, sys, time; "
        "descendant = subprocess.Popen([sys.executable, '-c', "
        f"{descendant_code!r}]); "
        f"pathlib.Path({str(descendant_pid_path)!r}).write_text(str(descendant.pid))"
    )
    if parent_lingers:
        code += "; time.sleep(10)"
    started = time.monotonic()

    with pytest.raises(subprocess.TimeoutExpired):
        bounded_subprocess.run_bounded(
            [sys.executable, "-c", code],
            timeout=timeout,
        )

    assert time.monotonic() - started < 2.5
    descendant_pid = int(descendant_pid_path.read_text())
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline and _process_is_running(descendant_pid):
        time.sleep(0.01)

    assert not _process_is_running(descendant_pid)


@pytest.mark.skipif(os.name == "nt", reason="requires POSIX process groups")
def test_keyboard_interrupt_kills_a_descendant(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """A caller interrupt does not leave the child process tree running."""
    descendant_pid_path = tmp_path / "interrupt-descendant.pid"
    descendant_code = "import time; time.sleep(2)"
    code = (
        "import pathlib, subprocess, sys, time; "
        "descendant = subprocess.Popen([sys.executable, '-c', "
        f"{descendant_code!r}]); "
        f"pathlib.Path({str(descendant_pid_path)!r}).write_text(str(descendant.pid)); "
        "time.sleep(2)"
    )

    interrupted_at: float | None = None

    def interrupt(_state: object) -> None:
        """Interrupt after the child has started and written its descendant PID."""
        nonlocal interrupted_at
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline and not descendant_pid_path.exists():
            time.sleep(0.01)
        # Bound the cleanup time, not the potentially slow child startup.
        interrupted_at = time.monotonic()
        raise KeyboardInterrupt

    monkeypatch.setattr(bounded_subprocess, "_finish_process", interrupt)
    with pytest.raises(KeyboardInterrupt):
        bounded_subprocess.run_bounded(
            [sys.executable, "-c", code],
            timeout=5,
        )

    assert interrupted_at is not None
    assert time.monotonic() - interrupted_at < 1
    descendant_pid = int(descendant_pid_path.read_text())
    assert not _process_is_running(descendant_pid)


def test_reader_start_failure_terminates_the_child(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
) -> None:
    """A pipe-reader startup error must not wait for the child naturally."""
    original_start = threading.Thread.start
    started_threads = 0

    def fail_second_start(thread: threading.Thread) -> None:
        """Fail the second reader start to exercise child cleanup."""
        nonlocal started_threads
        started_threads += 1
        if started_threads == 2:
            raise RuntimeError
        original_start(thread)

    monkeypatch.setattr(threading.Thread, "start", fail_second_start)
    kill_tree = mocker.spy(bounded_subprocess, "_kill_process_tree")

    with pytest.raises(RuntimeError):
        bounded_subprocess.run_bounded(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            timeout=0.02,
        )

    kill_tree.assert_called_once()
    (child,) = kill_tree.call_args.args
    assert child.returncode not in (None, 0)


@pytest.mark.skipif(os.name == "nt", reason="requires POSIX sessions")
def test_detached_descendant_cannot_delay_timeout(tmp_path: pathlib.Path) -> None:
    """A descendant outside the group cannot postpone delivery of the timeout."""
    stop_path = tmp_path / "stop"
    descendant_code = (
        "import pathlib, time; "
        f"stop = pathlib.Path({str(stop_path)!r}); "
        "deadline = time.monotonic() + 4; "
        "exec('while not stop.exists() and time.monotonic() < deadline:\\n"
        "    time.sleep(0.02)')"
    )
    parent_code = (
        "import subprocess, sys, time; "
        "subprocess.Popen([sys.executable, '-c', "
        f"{descendant_code!r}], start_new_session=True); "
        "time.sleep(5)"
    )
    started = time.monotonic()
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            bounded_subprocess.run_bounded(
                [sys.executable, "-c", parent_code],
                timeout=0.5,
            )
        assert time.monotonic() - started < 2
    finally:
        stop_path.touch()


def test_interrupt_during_state_construction_terminates_child(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
) -> None:
    """Interruption before the wait must still stop and reap the child."""
    start_process = mocker.spy(bounded_subprocess, "_start_process")

    def interrupt(*_args: object) -> typ.NoReturn:
        """Abort after both reader threads start."""
        raise KeyboardInterrupt

    monkeypatch.setattr(bounded_subprocess, "_ProcessState", interrupt)
    started = time.monotonic()
    try:
        with pytest.raises(KeyboardInterrupt):
            bounded_subprocess.run_bounded(
                [sys.executable, "-c", "import time; time.sleep(4)"],
                timeout=5,
            )
        assert time.monotonic() - started < 2
        assert start_process.spy_return.poll() is not None
    finally:
        child = start_process.spy_return
        if child is not None and child.poll() is None:
            child.kill()
            child.wait(timeout=2)
