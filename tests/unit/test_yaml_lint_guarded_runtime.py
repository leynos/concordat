"""Runtime checks for the guarded YAML enumeration shape.

The Rego policy accepts the guarded recipe only with `&&` between the Git
redirection and `xargs`. These tests execute the real shell recipe under
`make`, with fake `git` and linter executables on `PATH`, to show why:

* when Git fails after writing a partial listing, `&&` stops the linter from
  reading that partial list, but `;` lets it run;
* when Git succeeds, the linter's own failure still fails the target;
* a backslash-newline with no blank on either side joins the words, so two
  quoted pathspecs become one glob that matches nothing;
* the shell removes quotes, so `--"help"` reaches the linter as `--help`;
* a `#` at the start of a word begins a comment that swallows the redirection;
* the cleanup trap removes the temporary file on every exit path.

The recipes are the committed fixtures, so a change to what the policy accepts
and a change to what the shell actually does cannot drift apart silently.
"""

from __future__ import annotations

import dataclasses
import os
import pathlib
import shutil
import subprocess
import typing as typ

import pytest

_FIXTURES: typ.Final = (
    pathlib.Path(__file__).resolve().parents[2]
    / "platform-standards/canon/lint-rules/yaml-lint-baseline/fixtures/makefiles"
)
_GUARDED: typ.Final = "guarded.mk"
_SEMICOLON: typ.Final = "guarded-after-failure.mk"
_JOINED: typ.Final = "guarded-joined-pathspec.mk"
_QUOTED_FLAG: typ.Final = "guarded-quoted-flag.mk"
_COMMENTED_REDIRECTION: typ.Final = "guarded-comment-redirection.mk"
_OPERAND: typ.Final = "guarded-xargs-option-operand.mk"
_STRICT_AFTER_SEPARATOR: typ.Final = "guarded-strict-after-separator.mk"
_EXIT_OVERFLOW: typ.Final = "guarded-exit-overflow.mk"
_EXIT_RUN_ON: typ.Final = "guarded-exit-run-on.mk"
_LIST_FILES: typ.Final = "guarded-yamllint-list-files.mk"
_MKTEMP_SUFFIX: typ.Final = "guarded-mktemp-suffix.mk"
_PIPELINE_STDIN: typ.Final = "pipeline-stdin.mk"
_ONESHELL: typ.Final = "oneshell-guarded.mk"

_FAKE_GIT: typ.Final = """#!/bin/sh
# Record the arguments Git receives, so a test can see how the shell split the
# pathspecs, then emit the prepared NUL-delimited listing and report the
# requested status. The redirection has already consumed whatever was written,
# which is exactly the partial-output hazard the guarded recipe exists to
# contain.
printf '%s\\n' "$@" > "${FAKE_GIT_ARGS:?}"
cat "${FAKE_GIT_LISTING_FILE:?}"
exit "${FAKE_GIT_EXIT:-0}"
"""

_DEFAULT_LISTING: typ.Final = b"alpha.yml\0beta.yaml\0"

# What xargs passes when the default listing reaches it.
_LISTED_ARGUMENTS: typ.Final = ["--strict", "--", "alpha.yml", "beta.yaml"]


@dataclasses.dataclass(frozen=True)
class _Statuses:
    """The exit statuses the fake Git and linter report."""

    git: int = 0
    lint: int = 0


@dataclasses.dataclass(frozen=True)
class _RunSetup:
    """Everything a test varies about one run of the fixture recipe.

    Attributes
    ----------
    statuses:
        The exit statuses the fake Git and linter report.
    git_listing:
        The NUL-delimited listing the fake Git writes.
    extra_tools:
        Further executables to install beside the fake tools, for a fixture
        that stands in a differently named command.
    """

    statuses: _Statuses = _Statuses()
    git_listing: bytes = _DEFAULT_LISTING
    extra_tools: typ.Mapping[str, str] = dataclasses.field(
        default_factory=dict,
    )


# The ordinary run: both tools succeed and the default listing is linted.
_PLAIN_RUN: typ.Final = _RunSetup()

_FAKE_LINTER: typ.Final = """#!/bin/sh
# Record the arguments xargs passes, so a test can tell whether the linter ran
# and what the failed Git left it to read.
printf '%s\\n' "$@" > "${FAKE_LINT_ARGS:?}"
exit "${FAKE_LINT_EXIT:-0}"
"""


def _write_executable(path: pathlib.Path, text: str) -> None:
    """Write *text* to *path* and make it executable."""
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _prepare_environment(
    tmp_path: pathlib.Path,
    makefile: str,
    setup: _RunSetup = _PLAIN_RUN,
) -> dict[str, str]:
    """Return an environment running *makefile* against fake tools."""
    tools = tmp_path / "tools"
    tools.mkdir()
    _write_executable(tools / "git", _FAKE_GIT)
    listing = tmp_path / "git-listing"
    listing.write_bytes(setup.git_listing)
    linter = tools / "linter"
    _write_executable(linter, _FAKE_LINTER)
    for name, script in setup.extra_tools.items():
        _write_executable(tools / name, script)
    (tmp_path / "Makefile").write_text(
        (_FIXTURES / makefile).read_text(encoding="utf-8"), encoding="utf-8"
    )
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"MAKEFLAGS", "MFLAGS", "MAKELEVEL"}
    }
    environment.update({
        "PATH": f"{tools}{os.pathsep}{environment.get('PATH', '')}",
        "TMPDIR": str(scratch),
        "YAMLLINT": str(linter),
        "FAKE_LINT_ARGS": str(tmp_path / "linter-args"),
        "FAKE_LINT_EXIT": "0",
        "FAKE_GIT_ARGS": str(tmp_path / "git-args"),
        "FAKE_GIT_LISTING_FILE": str(listing),
        "FAKE_GIT_EXIT": "0",
    })
    return environment


def _make_executable() -> str:
    """Return the resolved `make` path, or skip when it is absent."""
    executable = shutil.which("make")
    if executable is None:
        pytest.skip("make is not installed")
    return executable


def _run(
    tmp_path: pathlib.Path,
    makefile: str,
    setup: _RunSetup = _PLAIN_RUN,
) -> subprocess.CompletedProcess[str]:
    """Run the `yamllint` target with the fake tools' exit statuses set."""
    environment = _prepare_environment(tmp_path, makefile, setup)
    environment["FAKE_GIT_EXIT"] = str(setup.statuses.git)
    environment["FAKE_LINT_EXIT"] = str(setup.statuses.lint)
    return subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, resolved Make path, no shell
        [_make_executable(), "--no-print-directory", "yamllint"],
        cwd=tmp_path,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def _linter_arguments(tmp_path: pathlib.Path) -> list[str] | None:
    """Return the arguments the linter received, or None if it never ran."""
    record = tmp_path / "linter-args"
    if not record.exists():
        return None
    return record.read_text(encoding="utf-8").splitlines()


def _git_arguments(tmp_path: pathlib.Path) -> list[str] | None:
    """Return the arguments Git received, or None if it never ran."""
    record = tmp_path / "git-args"
    if not record.exists():
        return None
    return record.read_text(encoding="utf-8").splitlines()


def _assert_scratch_is_clean(tmp_path: pathlib.Path) -> None:
    """Assert the cleanup trap leaves no temporary file behind."""
    assert list((tmp_path / "scratch").iterdir()) == []


def _assert_lints_the_default_listing(
    tmp_path: pathlib.Path, result: subprocess.CompletedProcess[str]
) -> None:
    """Assert the linter read the prepared listing and the trap cleaned up."""
    assert _linter_arguments(tmp_path) == _LISTED_ARGUMENTS, result
    _assert_scratch_is_clean(tmp_path)


_needs_tools = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("make", "xargs", "mktemp")),
    reason="make, xargs and mktemp are needed to run the fixture recipe",
)


@_needs_tools
def test_a_failed_git_listing_stops_the_linter(tmp_path: pathlib.Path) -> None:
    """`&&` keeps a partial enumeration away from the linter."""
    result = _run(tmp_path, _GUARDED, _RunSetup(statuses=_Statuses(git=1)))

    assert result.returncode != 0, result
    assert _linter_arguments(tmp_path) is None, result
    _assert_scratch_is_clean(tmp_path)


@_needs_tools
def test_a_semicolon_runs_the_linter_on_partial_output(
    tmp_path: pathlib.Path,
) -> None:
    """The rejected `;` shape lints a partial listing after Git failed."""
    result = _run(tmp_path, _SEMICOLON, _RunSetup(statuses=_Statuses(git=1)))

    assert result.returncode == 0, result
    _assert_lints_the_default_listing(tmp_path, result)


@_needs_tools
def test_a_failing_linter_fails_the_guarded_target(tmp_path: pathlib.Path) -> None:
    """The linter's status reaches Make through `xargs` and `&&`."""
    result = _run(tmp_path, _GUARDED, _RunSetup(statuses=_Statuses(lint=1)))

    assert result.returncode != 0, result
    _assert_lints_the_default_listing(tmp_path, result)


@_needs_tools
def test_a_clean_enumeration_and_lint_succeeds(tmp_path: pathlib.Path) -> None:
    """The guarded recipe passes when Git and the linter both pass."""
    result = _run(tmp_path, _GUARDED)

    assert result.returncode == 0, result
    _assert_lints_the_default_listing(tmp_path, result)


@_needs_tools
def test_a_joined_continuation_lints_nothing(tmp_path: pathlib.Path) -> None:
    """A backslash-newline with no blank joins the pathspecs into one word.

    The shell removes the pair, so `'*.yml'` and `'*.yaml'` become the single
    pathspec `*.yml*.yaml`. Git matches no ordinary YAML file, and `xargs -r`
    exits zero without running the linter.
    """
    result = _run(tmp_path, _JOINED, _RunSetup(git_listing=b""))

    assert result.returncode == 0, result
    assert _git_arguments(tmp_path) == ["ls-files", "-z", "*.yml*.yaml"], result
    assert _linter_arguments(tmp_path) is None, result
    _assert_scratch_is_clean(tmp_path)


@_needs_tools
def test_a_quoted_flag_reaches_the_linter_unquoted(
    tmp_path: pathlib.Path,
) -> None:
    """The shell removes quotes, so `--"help"` becomes the informational flag."""
    result = _run(tmp_path, _QUOTED_FLAG)

    assert result.returncode == 0, result
    assert "--help" in (_linter_arguments(tmp_path) or []), result
    _assert_scratch_is_clean(tmp_path)


@_needs_tools
def test_a_comment_swallows_the_redirection(tmp_path: pathlib.Path) -> None:
    """`#` starts a comment, so xargs reads empty stdin and runs nothing."""
    result = _run(tmp_path, _COMMENTED_REDIRECTION)

    assert result.returncode == 0, result
    assert _linter_arguments(tmp_path) is None, result
    _assert_scratch_is_clean(tmp_path)


@_needs_tools
def test_an_option_operand_stops_the_null_delimiter_applying(
    tmp_path: pathlib.Path,
) -> None:
    """`xargs -P -0` reads `-0` as the parallelism count, not as `--null`.

    xargs then splits the NUL-delimited listing on blanks, warns, and passes
    only the first name to the linter.
    """
    result = _run(tmp_path, _OPERAND)

    assert result.returncode == 0, result
    assert _linter_arguments(tmp_path) == [
        "--strict",
        "--",
        "alpha.yml",
    ], result
    assert "NUL character" in result.stderr, result
    _assert_scratch_is_clean(tmp_path)


@_needs_tools
def test_strict_after_the_separator_is_a_file_name(tmp_path: pathlib.Path) -> None:
    """`yamllint -- --strict` names a file called `--strict`."""
    result = _run(tmp_path, _STRICT_AFTER_SEPARATOR)

    assert result.returncode == 0, result
    arguments = _linter_arguments(tmp_path) or []
    assert "--" in arguments, result
    separator = arguments.index("--")
    assert "--strict" in arguments[separator + 1 :], result
    assert "--strict" not in arguments[:separator], result
    _assert_scratch_is_clean(tmp_path)


@_needs_tools
def test_exit_256_succeeds_when_mktemp_fails(tmp_path: pathlib.Path) -> None:
    """A shell keeps the low eight bits, so `exit 256` is success.

    With `mktemp` pointed at a directory that does not exist, the guarded
    recipe's `|| exit 256` returns zero, so Make runs the rest of the line
    with an empty variable and the target ``still reports success.
    """
    environment = _prepare_environment(tmp_path, _EXIT_OVERFLOW)
    broken = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, no shell
        [_make_executable(), "--no-print-directory", "yamllint"],
        cwd=tmp_path,
        env={**environment, "TMPDIR": str(tmp_path / "missing")},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert broken.returncode == 0, broken
    assert _linter_arguments(tmp_path) is None, broken


@_needs_tools
def test_an_exit_without_a_separator_runs_no_command(
    tmp_path: pathlib.Path,
) -> None:
    """`exit 1 git ...` is one `exit` call with arguments, not two commands.

    A non-interactive shell refuses the extra arguments, runs no command, and
    continues, so `git` never writes the temporary file, xargs reads nothing,
    and the target still exits zero. The trap that would clean up was also
    never installed, which is why the scratch file is left behind.
    """
    result = _run(tmp_path, _EXIT_RUN_ON)

    assert result.returncode == 0, result
    assert _git_arguments(tmp_path) is None, result
    assert _linter_arguments(tmp_path) is None, result
    assert list((tmp_path / "scratch").iterdir()) != [], result


@_needs_tools
def test_list_files_reaches_yamllint_and_lints_nothing(
    tmp_path: pathlib.Path,
) -> None:
    """`--list-files` is passed through, and yamllint prints names only.

    The real yamllint's `--list-files` exits zero without checking the files,
    which is why the policy refuses it: the runtime check records the argument
    so the fixture and the policy stay tied to the same spelling.
    """
    result = _run(tmp_path, _LIST_FILES)

    assert result.returncode == 0, result
    assert "--list-files" in (_linter_arguments(tmp_path) or []), result
    _assert_scratch_is_clean(tmp_path)


@_needs_tools
def test_a_suffixed_mktemp_helper_discards_the_listing(
    tmp_path: pathlib.Path,
) -> None:
    """`mktemp-helper` is a different executable, and it can point anywhere.

    A helper that prints a path to the null device sends the Git listing there,
    so `xargs -r` reads nothing and the target succeeds without linting. The
    path is a symlink inside the scratch directory, because the recipe's EXIT
    trap runs `rm -f` on it and unlinking the real `/dev/null` would break the
    host.
    """
    link = tmp_path / "scratch" / "null-link"
    helper = f"#!/bin/sh\nln -s /dev/null '{link}'\nprintf '%s\\n' '{link}'\n"
    result = _run(
        tmp_path,
        _MKTEMP_SUFFIX,
        _RunSetup(extra_tools={"mktemp-helper": helper}),
    )

    assert result.returncode == 0, result
    assert _git_arguments(tmp_path) == ["ls-files", "-z", "*.yml", "*.yaml"], result
    assert _linter_arguments(tmp_path) is None, result


@_needs_tools
def test_a_dash_prefixed_tracked_path_needs_the_separator(
    tmp_path: pathlib.Path,
) -> None:
    """A tracked `-v/broken.yml` is an option unless `--` stands before it.

    The real yamllint reads that name as `-v`, prints its version and exits
    zero, so the same listing lints nothing without the separator. The fake
    linter records the arguments, so the test asserts the name reached it
    after `--` rather than as an option.
    """
    listing = b"-v/broken.yml\0plain.yml\0"
    result = _run(tmp_path, _GUARDED, _RunSetup(git_listing=listing))

    assert result.returncode == 0, result
    assert _linter_arguments(tmp_path) == [
        "--strict",
        "--",
        "-v/broken.yml",
        "plain.yml",
    ], result
    _assert_scratch_is_clean(tmp_path)


@_needs_tools
def test_a_stdin_redirection_leaves_xargs_nothing(tmp_path: pathlib.Path) -> None:
    """`</dev/null` is applied to xargs, so `-r` exits zero with nothing linted."""
    result = _run(tmp_path, _PIPELINE_STDIN)

    assert result.returncode == 0, result
    assert _git_arguments(tmp_path) == ["ls-files", "-z", "*.yml", "*.yaml"], result
    assert _linter_arguments(tmp_path) is None, result


@_needs_tools
def test_oneshell_lets_a_later_line_hide_the_failure(
    tmp_path: pathlib.Path,
) -> None:
    """Under `.ONESHELL` the target's status is its last line's.

    With a failing Git, the guarded line would fail the recipe on its own, but
    `.ONESHELL` runs the lines in one shell and the closing `echo done` returns
    zero, so the target succeeds.
    """
    result = _run(tmp_path, _ONESHELL, _RunSetup(statuses=_Statuses(git=1)))

    assert result.returncode == 0, result
    assert _linter_arguments(tmp_path) is None, result
