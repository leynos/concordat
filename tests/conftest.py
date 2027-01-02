"""Shared pytest fixtures for concordat tests."""

from __future__ import annotations

import collections
import collections.abc as cabc
import dataclasses
import os
import pathlib
import subprocess

import pygit2
import pytest
from hypothesis import HealthCheck, settings

from tests.helpers.github_api import FakeGithubApi, serve

# mutmut runs the suite more than once in one process, so a property written as a
# method meets a second instance and fails ``differing_executors``. Only under
# mutmut, which sets ``MUTANT_UNDER_TEST``, is that check suppressed.
if "MUTANT_UNDER_TEST" in os.environ:
    settings.register_profile(
        "mutmut",
        suppress_health_check=(
            *settings().suppress_health_check,
            HealthCheck.differing_executors,
        ),
    )
    settings.load_profile("mutmut")


@dataclasses.dataclass
class _Expectation:
    """Describe an anticipated subprocess invocation."""

    command: str
    args: tuple[str, ...] | None
    exit_code: int
    stdout: str
    stderr: str


class CmdMoxError(AssertionError):
    """Base class for harness-specific assertion failures."""


class UnexpectedCommandError(CmdMoxError):
    """Raised when a command executes without a matching expectation."""

    def __init__(self, args: tuple[str, ...]) -> None:
        """Capture the unexpected invocation for easier debugging."""
        human_args = " ".join(args) if args else "<empty>"
        super().__init__(f"Unexpected command invocation: {human_args}")


class CommandMismatchError(CmdMoxError):
    """Raised when the invoked binary differs from the expectation."""

    def __init__(self, expected: str, actual: str) -> None:
        """Record the expected and actual commands."""
        super().__init__(f"Expected {expected!r} but received {actual!r}")


class ArgumentMismatchError(CmdMoxError):
    """Raised when subprocess arguments differ from the configured call."""

    def __init__(
        self,
        command: str,
        expected: tuple[str, ...],
        actual: tuple[str, ...],
    ) -> None:
        """Retain the diff for inspection."""
        super().__init__(f"{command!r} expected args {expected} but received {actual}")


class PendingExpectationError(CmdMoxError):
    """Raised when tests finish without consuming every expectation."""

    def __init__(self, expectations: list[_Expectation]) -> None:
        """Surface the unconsumed expectations in the assertion message."""
        super().__init__(f"Unconsumed expectations remain: {expectations}")


class CmdMox:
    """Record subprocess expectations and replay them via monkeypatch."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Initialise the harness and capture the monkeypatch helper."""
        self._monkeypatch = monkeypatch
        self._expectations: collections.deque[_Expectation] = collections.deque()
        self._active = False

    def mock(self, command: str) -> CmdMoxBuilder:
        """Begin configuring expectations for the provided command."""
        return CmdMoxBuilder(self, command)

    @property
    def is_programmed(self) -> bool:
        """Report whether any expectations have been queued."""
        return bool(self._expectations)

    def enqueue(self, expectation: _Expectation) -> None:
        """Append a new expectation to the replay queue."""
        self._expectations.append(expectation)

    def replay(self) -> None:
        """Patch both subprocess adapters with the harness once per test."""
        if self._active:
            return
        self._active = True
        self._monkeypatch.setattr(subprocess, "run", self._run)
        from concordat import bounded_subprocess

        self._monkeypatch.setattr(bounded_subprocess, "run_bounded", self._run_bounded)

    def _run_bounded(
        self,
        args: cabc.Iterable[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        """Replay a bounded child command through the same expectations."""
        return self._run(args, **kwargs)

    def _run(
        self,
        args: cabc.Iterable[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        """Simulate subprocess.run while asserting the recorded calls."""
        if not self._expectations:
            raise UnexpectedCommandError(tuple(args))
        expectation = self._expectations.popleft()
        args_list = list(args)
        invoked_command = pathlib.Path(args_list[0]).name
        invoked_args = tuple(args_list[1:])

        if invoked_command != expectation.command:
            raise CommandMismatchError(expectation.command, invoked_command)
        if expectation.args is not None and invoked_args != expectation.args:
            raise ArgumentMismatchError(
                expectation.command,
                expectation.args,
                invoked_args,
            )

        if kwargs.get("check") and expectation.exit_code != 0:
            raise subprocess.CalledProcessError(
                expectation.exit_code,
                args_list,
                output=expectation.stdout,
                stderr=expectation.stderr,
            )
        return subprocess.CompletedProcess(
            args_list,
            expectation.exit_code,
            stdout=expectation.stdout,
            stderr=expectation.stderr,
        )

    def verify(self) -> None:
        """Ensure every expectation was consumed by the test."""
        if self._expectations:
            raise PendingExpectationError(list(self._expectations))


class CmdMoxBuilder:
    """Fluent helper for programming CmdMox expectations."""

    def __init__(self, harness: CmdMox, command: str) -> None:
        """Store the harness and command for subsequent configuration."""
        self._harness = harness
        self._command = command
        self._args: tuple[str, ...] | None = None

    def with_args(self, *args: str) -> CmdMoxBuilder:
        """Record the arguments that must accompany the command."""
        self._args = args
        return self

    def returns(self, exit_code: int = 0, stdout: str = "", stderr: str = "") -> CmdMox:
        """Register the mocked process result and return the harness."""
        self._harness.enqueue(
            _Expectation(
                self._command,
                self._args,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
            )
        )
        return self._harness


@pytest.fixture(autouse=True)
def _isolated_xdg_bases(
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Redirect the XDG base directories away from the real home.

    Every test gets throwaway config/cache/state roots so nothing can read
    or write the operator's actual ``~/.config/concordat`` (or cache/state)
    by accident. Tests that need specific locations still override these.
    """
    base = tmp_path_factory.mktemp("xdg")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(base / "cache"))
    monkeypatch.setenv("XDG_STATE_HOME", str(base / "state"))


@pytest.fixture(autouse=True)
def _isolated_pin_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Keep every test's action-pin cache out of the host's cache directory.

    A run that resolves pins writes definite answers to disk, so an unpatched
    default would leak them between tests and into the developer's real cache,
    hiding a lookup a later test expects to see.
    """
    from concordat.rules import pin_cache

    directory = tmp_path_factory.mktemp("pin-cache")
    monkeypatch.setattr(pin_cache, "default_directory", lambda _environ: directory)


@pytest.fixture
def fake_github_api(monkeypatch: pytest.MonkeyPatch) -> cabc.Iterator[FakeGithubApi]:
    """Serve a GitHub REST API double on a loopback port.

    `GITHUB_TOKEN` is cleared so no real token is sent to the double.

    Yields
    ------
    FakeGithubApi
        The running double, answering from its initially empty routes.
    """
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    yield from serve(FakeGithubApi())


@pytest.fixture
def cmd_mox(monkeypatch: pytest.MonkeyPatch) -> CmdMox:
    """Expose the command mocking harness to tests."""
    return CmdMox(monkeypatch)


@dataclasses.dataclass(slots=True)
class GitRepo:
    """Expose repository handle and path for tests."""

    repository: pygit2.Repository
    path: pathlib.Path

    def read_text(self, relative_path: str) -> str:
        """Read a file relative to the repository root."""
        return (self.path / relative_path).read_text(encoding="utf-8")


@pytest.fixture
def git_repo(tmp_path: pathlib.Path) -> GitRepo:
    """Initialise a git repository with an initial commit for testing."""
    repo_path = pathlib.Path(tmp_path, "repo")
    repo_path.mkdir()
    repository = pygit2.init_repository(str(repo_path), initial_head="main")

    config = repository.config
    config["user.name"] = "Test User"
    config["user.email"] = "test@example.com"

    seed_file = repo_path / "README.md"
    seed_file.write_text("seed\n", encoding="utf-8")

    index = repository.index
    index.add("README.md")
    index.write()
    tree_oid = index.write_tree()

    signature = pygit2.Signature("Test User", "test@example.com")
    repository.create_commit(
        "refs/heads/main",
        signature,
        signature,
        "initial commit",
        tree_oid,
        [],
    )

    repository.set_head("refs/heads/main")

    return GitRepo(repository=repository, path=repo_path)


@pytest.fixture(name="rust_sources_are_assumed", autouse=True)
def fixture_rust_sources_are_assumed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let a checkout built from a bare `Cargo.toml` stand for a Rust repository.

    The command boundary reads a checkout with no `.rs` file as not applicable
    to the Rust build rules. Most tests write a manifest and the file under test
    and nothing else, because the Rust source is beside the point; this makes
    them read as Rust. The tests of the boundary itself override this fixture
    by name.
    """
    from concordat.rules import packages

    monkeypatch.setattr(packages, "has_rust_sources", lambda _checkout: True)
