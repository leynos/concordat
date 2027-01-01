"""Integration tests for CLI bootstrap: migration, tokens, and plugin cache.

These cover seams that unit tests exercise in isolation but that only agree
end to end: the migration precedes mutations only, a file-backed
token must reach the GitHub client, and the plugin cache must default without
overriding a caller who set one.
"""

from __future__ import annotations

import stat
import typing as typ

import pytest

from concordat import bootstrap, cli, credentials, estate_execution, xdg
from concordat.credentials import InsecureCredentialsError

if typ.TYPE_CHECKING:
    import pathlib


def _invoke_cli(argv: list[str]) -> int:
    """Run the CLI, normalising Cyclopts' `SystemExit` into a return code."""
    try:
        return cli.main(argv)
    except SystemExit as exc:
        return 0 if exc.code is None else int(exc.code)


LEGACY_CONFIG = """\
estate:
  estates:
    prod:
      repo_url: git@github.com:leynos/df12-std-prod.git
      branch: main
      inventory_path: tofu/inventory/repositories.yaml
      github_owner: leynos
  active_estate: prod
"""


@pytest.fixture
def xdg_env(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> pathlib.Path:
    """Redirect every XDG base into the test's temporary directory."""
    for key, name in (
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_CACHE_HOME", "cache"),
        ("XDG_STATE_HOME", "state"),
    ):
        monkeypatch.setenv(key, str(tmp_path / name))
    return tmp_path


class TestStartupMigration:
    """Only mutating commands bootstrap the owner layout."""

    def test_read_legacy_estates_in_place(
        self, xdg_env: pathlib.Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Listing a legacy estate must leave the checkout configuration alone."""
        legacy = xdg.config_root() / "config.yaml"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(LEGACY_CONFIG, encoding="utf-8")

        assert _invoke_cli(["estate", "ls"]) == 0
        assert "prod" in capsys.readouterr().out
        assert legacy.read_text(encoding="utf-8") == LEGACY_CONFIG
        assert not xdg.owner_config_path("leynos").exists()

    def test_planning_a_legacy_estate_finds_the_owner_token(
        self, xdg_env: pathlib.Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A read-only plan reads the estate owner's credentials file."""
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        legacy = xdg.config_root() / "config.yaml"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(LEGACY_CONFIG, encoding="utf-8")
        credentials_file = xdg.owner_credentials_path("leynos")
        credentials_file.parent.mkdir(parents=True, exist_ok=True)
        credentials_file.write_text("GITHUB_TOKEN: ghp_from_file\n", encoding="utf-8")
        credentials_file.chmod(0o600)
        captured: dict[str, str] = {}

        def capture_plan(
            _record: object, options: cli.ExecutionOptions, _io: object
        ) -> tuple[int, pathlib.Path]:
            """Record the token the plan would run with."""
            captured["credential"] = options.github_token
            return 0, xdg_env

        monkeypatch.setattr(cli, "run_plan", capture_plan)

        assert _invoke_cli(["plan"]) == 0
        assert captured == {"credential": "ghp_from_file"}
        assert legacy.read_text(encoding="utf-8") == LEGACY_CONFIG

    def test_selecting_an_estate_migrates(self, xdg_env: pathlib.Path) -> None:
        """A write selects the migrated owner before changing the active estate."""
        legacy = xdg.config_root() / "config.yaml"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(LEGACY_CONFIG, encoding="utf-8")

        assert _invoke_cli(["estate", "use", "prod"]) == 0
        assert xdg.get_active_owner() == "leynos"
        assert xdg.owner_config_path("leynos").is_file()


class TestFileBackedToken:
    """The owner credentials file supplies a token the environment lacks."""

    @staticmethod
    def _write_credentials(owner: str, body: str) -> None:
        """Write *body* to the owner's credentials file with mode 0600."""
        path = xdg.owner_credentials_path(owner)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        path.chmod(0o600)

    def test_file_token_is_used_when_environment_has_none(
        self,
        xdg_env: pathlib.Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A file-backed GITHUB_TOKEN reaches the resolved credentials."""
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        xdg.set_active_owner("leynos")
        self._write_credentials("leynos", "GITHUB_TOKEN: ghp_from_file\n")

        assert credentials.github_token() == "ghp_from_file", (
            "the file-backed token should be resolved when the environment "
            "does not supply one"
        )

    def test_cli_forwards_the_file_token_downstream(
        self,
        xdg_env: pathlib.Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A real CLI command hands the file-backed token to its dependency.

        Resolving the token is not the same as wiring it through. This drives
        `concordat ls` with no `--token` and no environment variable, so the
        only source left is the owner credentials file, and asserts the value
        reaches `list_namespace_repositories`.
        """
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        xdg.set_active_owner("leynos")
        self._write_credentials("leynos", "GITHUB_TOKEN: ghp_from_file\n")

        captured: dict[str, object] = {}

        def capture_repositories(
            namespaces: typ.Sequence[str],
            *,
            token: str | None = None,
        ) -> list[str]:
            """Capture the namespaces and token, then return no repositories."""
            captured["namespaces"] = tuple(namespaces)
            # Keyed as "credential" rather than "token": ruff's
            # hardcoded-password check fires on comparing a literal against a
            # token-named subscript, and the value here is a fixture, not a
            # secret.
            captured["credential"] = token
            return []

        monkeypatch.setattr(cli, "list_namespace_repositories", capture_repositories)

        exit_code = _invoke_cli(["ls", "leynos"])

        assert exit_code == 0, exit_code
        assert captured["credential"] == "ghp_from_file", captured
        assert captured["namespaces"] == ("leynos",), captured

    def test_environment_token_still_wins(
        self,
        xdg_env: pathlib.Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The process environment outranks the credentials file."""
        monkeypatch.setenv("GITHUB_TOKEN", "ghp_from_env")
        xdg.set_active_owner("leynos")
        self._write_credentials("leynos", "GITHUB_TOKEN: ghp_from_file\n")

        assert credentials.github_token() == "ghp_from_env", (
            "an environment token should outrank the file"
        )


class TestPluginCache:
    """The OpenTofu plugin cache defaults without overriding the caller."""

    def test_default_is_set_and_created(
        self,
        xdg_env: pathlib.Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Absent the variable, the XDG cache directory is chosen and created."""
        monkeypatch.delenv("TF_PLUGIN_CACHE_DIR", raising=False)
        expected = xdg.tofu_plugin_cache_dir()
        assert not expected.exists(), "the cache should not exist before the call"

        env = estate_execution._prepare_execution_environment(
            estate_execution.ExecutionOptions(
                github_owner="leynos",
                github_token="token",  # ruff: ignore[hardcoded-password-argument]
            )
        )

        assert env["TF_PLUGIN_CACHE_DIR"] == str(expected), env["TF_PLUGIN_CACHE_DIR"]
        assert expected.is_dir(), f"{expected} should have been created"

    def test_supplied_value_wins_and_creates_nothing(
        self,
        xdg_env: pathlib.Path,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: pathlib.Path,
    ) -> None:
        """A caller-supplied cache directory is honoured verbatim.

        The default must not be created as a side effect, or a caller pointing
        at their own cache would still get a stray XDG directory.
        """
        monkeypatch.delenv("TF_PLUGIN_CACHE_DIR", raising=False)
        supplied = tmp_path / "caller-cache"
        default = xdg.tofu_plugin_cache_dir()

        env = estate_execution._prepare_execution_environment(
            estate_execution.ExecutionOptions(
                github_owner="leynos",
                github_token="token",  # ruff: ignore[hardcoded-password-argument]
                environment={"TF_PLUGIN_CACHE_DIR": str(supplied)},
            )
        )

        assert env["TF_PLUGIN_CACHE_DIR"] == str(supplied), env["TF_PLUGIN_CACHE_DIR"]
        assert not default.exists(), (
            f"the default cache {default} should not be created when the "
            "caller supplied one"
        )


class TestCredentialFileModes:
    """Credential files must be readable only by their owner."""

    @pytest.mark.parametrize(
        "mode",
        [
            pytest.param(stat.S_ISUID, id="setuid"),
            pytest.param(stat.S_ISGID, id="setgid"),
            pytest.param(stat.S_IRGRP, id="group-readable"),
            pytest.param(stat.S_IROTH, id="world-readable"),
        ],
    )
    def test_unsafe_mode_is_refused(
        self,
        xdg_env: pathlib.Path,
        mode: int,
    ) -> None:
        """Any group, world, or set-id bit refuses the file rather than reads it."""
        path = xdg.owner_credentials_path("leynos")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("GITHUB_TOKEN: ghp_secret\n", encoding="utf-8")
        path.chmod(0o600 | mode)

        with pytest.raises(InsecureCredentialsError, match="chmod 600"):
            credentials.load_credentials("leynos")

    def test_owner_only_mode_is_accepted(self, xdg_env: pathlib.Path) -> None:
        """A 0600 file is read normally."""
        path = xdg.owner_credentials_path("leynos")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("GITHUB_TOKEN: ghp_secret\n", encoding="utf-8")
        path.chmod(0o600)

        loaded = credentials.load_credentials("leynos")

        assert loaded == {"GITHUB_TOKEN": "ghp_secret"}, loaded


def test_mutation_bootstrap_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Migration must finish before the handler reads configuration."""
    calls: list[str] = []
    monkeypatch.setattr(
        bootstrap, "migrate_legacy_config", lambda: calls.append("move")
    )

    @bootstrap.mutating_command
    def select(alias: str) -> str:
        """Record the handler's view of the parsed alias."""
        calls.append(alias)
        return alias

    assert select("prod") == "prod"
    assert calls == ["move", "prod"]
