"""Unit tests for the `policy-input/test-parallelism` envelope and its dispatch.

The Rego suite proves what the policy makes of each envelope; these tests prove
what the builder records: how one command is classified, how Make variables and
includes are resolved, what a workflow's environment adds, and what the
configuration files change.
"""

from __future__ import annotations

import typing as typ

import pytest

from concordat.errors import OperationalRuleError
from concordat.rules import packages
from concordat.rules.interrogate_invocation import lex_segments
from concordat.rules.test_parallelism_commands import Config, Where, uses_in
from concordat.rules.test_parallelism_envelope import (
    ENVELOPE_KIND,
    build_test_parallelism_envelope,
)

if typ.TYPE_CHECKING:
    import pathlib

    from concordat.rules.test_parallelism_commands import Use

SERIAL_CONFIG = Config(pytest_parallel=False, pylint_jobs=False)


def _states(
    command: str, config: Config = SERIAL_CONFIG, addopts: str = ""
) -> list[tuple[str, str]]:
    """Return `(kind, state)` for each recognised use in *command*."""
    segments = lex_segments(command)
    assert segments is not None, f"the lexer must accept {command!r}"
    uses = uses_in(segments, Where("s", "s"), config, addopts)
    return [(use["kind"], use["state"]) for use in uses]


def _lay_out(checkout: pathlib.Path, files: dict[str, str]) -> None:
    """Write *files* below *checkout*, creating directories."""
    for relative, text in files.items():
        path = checkout / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _uses(checkout: pathlib.Path, files: dict[str, str]) -> list[Use]:
    """Return the uses an envelope records for a checkout holding *files*."""
    _lay_out(checkout, files)
    return build_test_parallelism_envelope(checkout)["uses"]


def _workflow(script: str, env: str = "") -> dict[str, str]:
    """Return a workflow whose one step runs *script*."""
    body = "".join(f"          {line}\n" for line in script.splitlines())
    text = (
        "name: ci\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
        f"{env}    steps:\n      - run: |\n{body}"
    )
    return {".github/workflows/ci.yml": text}


class TestPytest:
    """Whether a pytest command has xdist workers."""

    @pytest.mark.parametrize(
        ("command", "state"),
        [
            ("pytest tests", "serial"),
            ("uv run pytest -q", "serial"),
            ("python -m pytest tests", "serial"),
            ("pytest -n auto", "parallel"),
            ("pytest -n4", "parallel"),
            ("pytest -nauto", "parallel"),
            ("pytest --numprocesses=2", "parallel"),
            ("pytest --numprocesses logical", "parallel"),
            ("pytest -n 0", "serial"),
            ("pytest -n 1", "serial"),
            ("pytest -n auto -p no:xdist", "serial"),
            ("pytest -p no:xdist", "serial"),
            ("pytest --doctest-modules src", "serial"),
            ("uv run --with pytest-xdist pytest -n auto", "parallel"),
            ("PYTEST_ADDOPTS='-n auto' pytest", "parallel"),
            ("pytest $(MYSTERY)", "unresolved"),
            ("pytest -n auto $(MYSTERY)", "parallel"),
        ],
    )
    def test_the_worker_count_decides(self, command: str, state: str) -> None:
        """A positive `-n` is parallel; none, `0`, `1` or no xdist is serial."""
        assert _states(command.replace("$(MYSTERY)", "\x01")) == [("pytest", state)]

    def test_configured_workers_make_a_bare_run_parallel(self) -> None:
        """`addopts = -n auto` in the configuration applies to a bare run."""
        config = Config(pytest_parallel=True, pylint_jobs=False)
        assert _states("pytest tests", config) == [("pytest", "parallel")]
        assert _states("pytest -n 0", config) == [("pytest", "serial")]

    def test_the_step_environment_supplies_addopts(self) -> None:
        """`PYTEST_ADDOPTS` in a workflow's `env` reaches the step's pytest."""
        assert _states("pytest tests", addopts="-n auto") == [("pytest", "parallel")]

    @pytest.mark.parametrize(
        "command",
        [
            "uv pip install pytest",
            "echo pytest",
            "grep pytest pyproject.toml",
            "uv run --with pytest python script.py",
        ],
    )
    def test_naming_pytest_is_not_running_it(self, command: str) -> None:
        """An installation, a lookup or a package option is not an invocation."""
        assert _states(command) == []


class TestPylint:
    """Whether a pylint command has jobs."""

    @pytest.mark.parametrize(
        ("command", "state"),
        [
            ("pylint src", "serial"),
            ("pylint -j 0 src", "parallel"),
            ("pylint --jobs=0 src", "parallel"),
            ("pylint -j4 src", "parallel"),
            ("pylint -j 1 src", "serial"),
            ("uv tool run --from pylint==4 pylint src", "serial"),
        ],
    )
    def test_the_jobs_flag_decides(self, command: str, state: str) -> None:
        """`--jobs 0` and a count above one are parallel."""
        assert _states(command) == [("pylint", state)]

    def test_configured_jobs_make_a_bare_run_parallel(self) -> None:
        """`jobs = 0` in the configuration applies to a bare run."""
        config = Config(pytest_parallel=False, pylint_jobs=True)
        assert _states("pylint src", config) == [("pylint", "parallel")]
        assert _states("pylint -j 1 src", config) == [("pylint", "serial")]


class TestSerialLanes:
    """Whether a command pins Rust tests to one thread."""

    @pytest.mark.parametrize(
        "command",
        [
            "cargo test -- --test-threads=1",
            "cargo test -- --test-threads 1",
            "cargo nextest run --test-threads 1",
            "cargo nextest run -j1",
            "cargo nextest run -j 1",
            "NEXTEST_TEST_THREADS=1 cargo nextest run",
            "RUST_TEST_THREADS=1 cargo test",
        ],
    )
    def test_single_thread_spellings_are_serial_lanes(self, command: str) -> None:
        """Each way of asking for one test thread is found."""
        assert ("serial-lane", "serial") in _states(command)

    @pytest.mark.parametrize(
        "command",
        [
            "cargo nextest run",
            "cargo test -- --test-threads=4",
            "cargo build -j 1",
            "NEXTEST_TEST_THREADS=8 cargo nextest run",
        ],
    )
    def test_other_commands_are_not(self, command: str) -> None:
        """More threads, or a build job count, is not a serial lane."""
        assert ("serial-lane", "serial") not in _states(command)


class TestMakefile:
    """Make variables, includes and targets."""

    def test_a_variable_holding_the_workers_resolves(
        self, tmp_path: pathlib.Path
    ) -> None:
        """A `$(PYTEST_XDIST_ARGS)`, as netsuke writes it, makes the run parallel."""
        makefile = (
            "PYTEST_WORKERS ?= auto\n"
            "PYTEST_XDIST_ARGS = -n $(PYTEST_WORKERS) --dist loadfile\n"
            "test:\n\tuv run pytest $(PYTEST_XDIST_ARGS) tests\n"
        )
        (use,) = _uses(tmp_path, {"Makefile": makefile})
        assert (use["kind"], use["state"], use["site"]) == (
            "pytest",
            "parallel",
            "Makefile:test",
        )

    def test_appended_and_defaulted_values_are_folded(
        self, tmp_path: pathlib.Path
    ) -> None:
        """`+=` appends and `?=` keeps an earlier value."""
        makefile = "ARGS ?= -q\nARGS ?= -x\nARGS += -n auto\ntest:\n\tpytest $(ARGS)\n"
        (use,) = _uses(tmp_path, {"Makefile": makefile})
        assert use["state"] == "parallel"

    def test_a_conditional_variable_is_unresolved(self, tmp_path: pathlib.Path) -> None:
        """A variable set under a Make condition has no one value."""
        makefile = "ifdef CI\nARGS = -n auto\nendif\ntest:\n\tpytest $(ARGS)\n"
        (use,) = _uses(tmp_path, {"Makefile": makefile})
        assert use["state"] == "unresolved"

    def test_an_included_file_is_followed(self, tmp_path: pathlib.Path) -> None:
        """Variables and rules of an included file count."""
        files = {
            "Makefile": "include mk/test.mk\nall:\n\tpytest $(ARGS)\n",
            "mk/test.mk": "ARGS = -n auto\ncheck:\n\tpytest\n",
        }
        found = {(use["site"], use["state"]) for use in _uses(tmp_path, files)}
        assert found == {("Makefile:all", "parallel"), ("mk/test.mk:check", "serial")}

    def test_an_unfollowable_include_is_a_problem(self, tmp_path: pathlib.Path) -> None:
        """An include the audit cannot follow is reported, not skipped."""
        _lay_out(tmp_path, {"Makefile": "include $(DIR)/x.mk\n"})
        problems = build_test_parallelism_envelope(tmp_path)["problems"]
        assert any("cannot follow" in problem for problem in problems), problems

    def test_a_missing_optional_include_is_quiet(self, tmp_path: pathlib.Path) -> None:
        """`-include` of a file that does not exist is not a problem."""
        _lay_out(tmp_path, {"Makefile": "-include local.mk\n"})
        assert build_test_parallelism_envelope(tmp_path)["problems"] == []


class TestWorkflows:
    """Workflow steps and their environment."""

    def test_a_serial_step_is_recorded_with_its_job(
        self, tmp_path: pathlib.Path
    ) -> None:
        """The site of a workflow command is its path and job."""
        (use,) = _uses(tmp_path, _workflow("pytest tests"))
        assert (use["site"], use["state"]) == (
            ".github/workflows/ci.yml:test",
            "serial",
        )

    def test_job_environment_pins_threads(self, tmp_path: pathlib.Path) -> None:
        """`NEXTEST_TEST_THREADS: 1` in `env` is a serial lane."""
        files = _workflow(
            "cargo nextest run", "    env:\n      NEXTEST_TEST_THREADS: 1\n"
        )
        found = {(use["kind"], use["detail"]) for use in _uses(tmp_path, files)}
        assert ("serial-lane", "NEXTEST_TEST_THREADS=1") in found

    def test_job_environment_supplies_addopts(self, tmp_path: pathlib.Path) -> None:
        """`PYTEST_ADDOPTS` in the job's `env` makes its pytest parallel."""
        files = _workflow("pytest tests", '    env:\n      PYTEST_ADDOPTS: "-n auto"\n')
        (use,) = _uses(tmp_path, files)
        assert use["state"] == "parallel"

    def test_a_matrix_value_is_filled_in(self, tmp_path: pathlib.Path) -> None:
        """A matrix-driven worker count is read for each combination."""
        text = (
            "name: ci\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
            "    strategy:\n      matrix:\n        workers: [auto, '0']\n"
            "    steps:\n      - run: pytest -n ${{ matrix.workers }}\n"
        )
        found = {
            use["state"] for use in _uses(tmp_path, {".github/workflows/ci.yml": text})
        }
        assert found == {"parallel", "serial"}


class TestFiles:
    """Configuration and source files."""

    def test_pyproject_addopts_make_a_bare_pytest_parallel(
        self, tmp_path: pathlib.Path
    ) -> None:
        """`addopts` in `[tool.pytest.ini_options]` applies."""
        files = {
            "pyproject.toml": '[tool.pytest.ini_options]\naddopts = "-q -n auto"\n',
            "Makefile": "test:\n\tpytest\n",
        }
        (use,) = _uses(tmp_path, files)
        assert use["state"] == "parallel"

    def test_pylintrc_jobs_make_a_bare_pylint_parallel(
        self, tmp_path: pathlib.Path
    ) -> None:
        """`jobs=0` in `.pylintrc` applies."""
        files = {".pylintrc": "[MAIN]\njobs=0\n", "Makefile": "lint:\n\tpylint src\n"}
        (use,) = _uses(tmp_path, files)
        assert use["state"] == "parallel"

    def test_nextest_serial_groups_and_profiles_are_lanes(
        self, tmp_path: pathlib.Path
    ) -> None:
        """A `max-threads = 1` group and a `test-threads = 1` profile are serial."""
        text = (
            "[test-groups.pg]\nmax-threads = 1\n[test-groups.wide]\nmax-threads = 4\n"
            "[profile.ci]\ntest-threads = 1\n"
        )
        found = {use["site"] for use in _uses(tmp_path, {".config/nextest.toml": text})}
        assert found == {".config/nextest.toml:pg", ".config/nextest.toml:profile.ci"}

    def test_serial_attributes_are_counted_with_their_reasons(
        self, tmp_path: pathlib.Path
    ) -> None:
        """Unkeyed and keyed attributes are told apart, and a comment is a reason."""
        source = (
            "#[serial]\nfn a() {}\n"
            "// stays serial because it changes the process working directory\n"
            "#[serial(cwd)]\nfn b() {}\n\n\n\n"
            "#[serial(env)]\nfn c() {}\n"
            "// #[serial] in a comment is not an attribute\n"
        )
        _lay_out(tmp_path, {"src/lib.rs": source})
        (file,) = build_test_parallelism_envelope(tmp_path)["serial_files"]
        assert file["path"] == "src/lib.rs"
        assert file["unkeyed"] == 1
        assert [(entry["key"], entry["has_reason"]) for entry in file["keyed"]] == [
            ("cwd", True),
            ("env", False),
        ]

    def test_target_and_hidden_trees_are_not_scanned(
        self, tmp_path: pathlib.Path
    ) -> None:
        """Build output is not source."""
        _lay_out(tmp_path, {"target/x.rs": "#[serial]\nfn a() {}\n"})
        assert build_test_parallelism_envelope(tmp_path)["serial_files"] == []


class TestUnreadableEvidence:
    """Evidence the audit cannot read is a problem, and ordering follows Make."""

    @pytest.mark.parametrize("command", ["pytest test", "pytest -k list", "pytest add"])
    def test_a_tool_argument_named_like_an_installer_still_runs(
        self, command: str
    ) -> None:
        """Only a word before the tool makes it an installation or lookup."""
        assert _states(command) == [("pytest", "serial")]

    def test_no_xdist_first_after_the_tool_reads_the_right_word(self) -> None:
        """`no:xdist` right after `pytest` is not preceded by the last word."""
        assert _states("pytest no:xdist -p") == [("pytest", "serial")]

    def test_an_empty_command_level_addopts_replaces_the_step_value(self) -> None:
        """`PYTEST_ADDOPTS= pytest` clears the step's `-n auto`."""
        assert _states("PYTEST_ADDOPTS= pytest", addopts="-n auto") == [
            ("pytest", "serial")
        ]

    def test_an_include_comment_is_not_a_file_name(
        self, tmp_path: pathlib.Path
    ) -> None:
        """`include x.mk # note` names only `x.mk`."""
        files = {
            "Makefile": "include x.mk # common settings\ntest:\n\tpytest $(ARGS)\n",
            "x.mk": "ARGS = -n auto\n",
        }
        (use,) = _uses(tmp_path, files)
        assert use["state"] == "parallel"
        assert build_test_parallelism_envelope(tmp_path)["problems"] == []

    def test_variables_fold_in_the_order_make_reads_them(
        self, tmp_path: pathlib.Path
    ) -> None:
        """A parent assignment after the `include` line overrides the include."""
        files = {
            "Makefile": "include d.mk\nARGS = -q\ntest:\n\tpytest $(ARGS)\n",
            "d.mk": "ARGS = -n auto\n",
        }
        (use,) = _uses(tmp_path, files)
        assert use["state"] == "serial"

    def test_an_include_past_the_depth_limit_is_a_problem(
        self, tmp_path: pathlib.Path
    ) -> None:
        """A sixth-level include is reported rather than dropped."""
        files = {"Makefile": "include m1.mk\n"}
        files.update({f"m{n}.mk": f"include m{n + 1}.mk\n" for n in range(1, 6)})
        files["m6.mk"] = "test:\n\tpytest\n"
        _lay_out(tmp_path, files)
        problems = build_test_parallelism_envelope(tmp_path)["problems"]
        assert any("depth limit" in problem for problem in problems), problems

    def test_an_unlexable_recipe_line_is_a_problem(
        self, tmp_path: pathlib.Path
    ) -> None:
        """A recipe line holding `pytest` with an open quote is recorded."""
        _lay_out(tmp_path, {"Makefile": "test:\n\tpytest -k 'open\n"})
        problems = build_test_parallelism_envelope(tmp_path)["problems"]
        assert any("cannot read the recipe line" in p for p in problems), problems

    def test_an_unlexable_workflow_line_is_a_problem(
        self, tmp_path: pathlib.Path
    ) -> None:
        """A `run` line holding `pytest` with an open quote is recorded."""
        _lay_out(tmp_path, _workflow("pytest -k 'open"))
        problems = build_test_parallelism_envelope(tmp_path)["problems"]
        assert any("cannot read the command line" in p for p in problems), problems

    def test_a_malformed_ini_file_is_a_problem(self, tmp_path: pathlib.Path) -> None:
        """A `pytest.ini` that does not parse is recorded, not read as absent."""
        _lay_out(
            tmp_path,
            {"pytest.ini": "addopts = -n auto\n", "Makefile": "t:\n\tpytest\n"},
        )
        problems = build_test_parallelism_envelope(tmp_path)["problems"]
        assert any(p.startswith("pytest.ini") for p in problems), problems

    @pytest.mark.parametrize(
        ("name", "text"),
        [
            ("pyproject.toml", '[tool.pytest]\naddopts = ["-n", "auto"]\n'),
            ("pytest.toml", '[pytest]\naddopts = ["-n", "auto"]\n'),
            (".pytest.toml", '[pytest]\naddopts = "-n auto"\n'),
        ],
    )
    def test_pytest_native_toml_addopts_apply(
        self, tmp_path: pathlib.Path, name: str, text: str
    ) -> None:
        """Pytest 9's native TOML tables make a bare run parallel."""
        (use,) = _uses(tmp_path, {name: text, "Makefile": "test:\n\tpytest\n"})
        assert use["state"] == "parallel"

    def test_a_nextest_link_outside_the_checkout_is_refused(
        self, tmp_path: pathlib.Path
    ) -> None:
        """A symlinked `.config/nextest.toml` cannot supply serial groups."""
        outside = tmp_path / "outside.toml"
        outside.write_text("[test-groups.pg]\nmax-threads = 1\n", encoding="utf-8")
        checkout = tmp_path / "repo"
        (checkout / ".config").mkdir(parents=True)
        (checkout / ".config" / "nextest.toml").symlink_to(outside)
        with pytest.raises(OperationalRuleError):
            build_test_parallelism_envelope(checkout)


class TestReviewFixes:
    """Crashes and false findings CodeRabbit found in the readers."""

    def test_an_assignment_only_line_does_not_abort_the_audit(
        self, tmp_path: pathlib.Path
    ) -> None:
        """`X=1` leaves no command words, which must not raise."""
        _lay_out(tmp_path, _workflow("X=1\npytest -n auto"))
        found = build_test_parallelism_envelope(tmp_path)["uses"]
        assert [use["state"] for use in found] == ["parallel"]

    @pytest.mark.parametrize(
        ("command", "addopts", "state"),
        [
            ("pytest -n auto", "-n 1", "parallel"),
            ("pytest -n 1", "-n auto", "serial"),
            ("pytest -n auto -n 1", "", "serial"),
            ("pytest -n 1 -n auto", "", "parallel"),
            ("pytest -n auto -p no:xdist", "", "serial"),
            ("pytest", "-n auto", "parallel"),
        ],
    )
    def test_the_last_worker_count_wins(
        self, command: str, addopts: str, state: str
    ) -> None:
        """A command-line count replaces one from `PYTEST_ADDOPTS`."""
        assert _states(command, addopts=addopts) == [("pytest", state)]

    def test_an_empty_argument_is_not_a_thread_cap(self) -> None:
        """A quoted empty word does not read as `-j1`."""
        assert _states("cargo nextest run ''") == []

    def test_a_command_override_cancels_the_inherited_thread_pin(
        self, tmp_path: pathlib.Path
    ) -> None:
        """`RUST_TEST_THREADS=8 cargo test` replaces the step's value of one."""
        files = _workflow(
            "RUST_TEST_THREADS=8 cargo test",
            env="    env:\n      RUST_TEST_THREADS: '1'\n",
        )
        _lay_out(tmp_path, files)
        uses = build_test_parallelism_envelope(tmp_path)["uses"]
        assert [use for use in uses if use["kind"] == "serial-lane"] == []

    def test_a_string_is_not_a_reason_comment(self, tmp_path: pathlib.Path) -> None:
        """Only a comment can give the "stays serial because" reason."""
        source = 'const M: &str = "stays serial because";\n#[serial(db)]\nfn t() {}\n'
        _lay_out(tmp_path, {"src/lib.rs": source})
        (file,) = build_test_parallelism_envelope(tmp_path)["serial_files"]
        assert file["keyed"][0]["has_reason"] is False

    def test_a_config_link_outside_the_checkout_is_not_read(
        self, tmp_path: pathlib.Path
    ) -> None:
        """A symlinked `pytest.ini` is recorded as a problem, not parsed."""
        outside = tmp_path / "outside.ini"
        outside.write_text("[pytest]\naddopts = -n auto\n", encoding="utf-8")
        checkout = tmp_path / "repo"
        checkout.mkdir()
        (checkout / "pytest.ini").symlink_to(outside)
        envelope = build_test_parallelism_envelope(checkout)
        assert envelope["config"]["pytest_parallel"] is False
        assert any("outside the checkout" in p for p in envelope["problems"])

    def test_a_rust_link_outside_the_checkout_is_not_read(
        self, tmp_path: pathlib.Path
    ) -> None:
        """A symlinked `.rs` file is recorded as a problem, not scanned."""
        outside = tmp_path / "outside.rs"
        outside.write_text("#[serial(x)]\nfn t() {}\n", encoding="utf-8")
        checkout = tmp_path / "repo"
        (checkout / "src").mkdir(parents=True)
        (checkout / "src" / "lib.rs").symlink_to(outside)
        envelope = build_test_parallelism_envelope(checkout)
        assert envelope["serial_files"] == []
        assert any("outside the checkout" in p for p in envelope["problems"])


class TestDispatch:
    """The package resolves its envelope builder."""

    def test_the_package_builds_its_envelope(self, tmp_path: pathlib.Path) -> None:
        """Resolve the envelope through the registry by package id."""
        _lay_out(tmp_path, {"Makefile": "test:\n\tpytest\n"})
        envelope = typ.cast(
            "dict[str, typ.Any]",
            packages.default_envelope_builder("test-parallelism", tmp_path),
        )
        assert envelope["kind"] == ENVELOPE_KIND, envelope
        assert [use["kind"] for use in envelope["uses"]] == ["pytest"], envelope


@pytest.mark.parametrize(
    ("operator", "state"), [(":=", "parallel"), ("::=", "parallel"), ("=", "serial")]
)
def test_worker_assignment_timing(
    tmp_path: pathlib.Path, operator: str, state: str
) -> None:
    """A later reassignment affects only recursively expanded worker flags."""
    source = f"N = auto\nFLAGS {operator} -n $(N)\nN = 0\ntest:\n\tpytest $(FLAGS)\n"
    (use,) = _uses(tmp_path, {"Makefile": source})
    assert use["state"] == state


def test_step_uses_child_config(tmp_path: pathlib.Path) -> None:
    """The child configuration shadows the parallel root configuration."""
    files = _workflow(
        "pytest", "    defaults:\n      run:\n        working-directory: child\n"
    )
    files["pytest.ini"] = "[pytest]\naddopts = -n auto\n"
    files["child/pytest.ini"] = "[pytest]\n"
    (use,) = _uses(tmp_path, files)
    assert use["state"] == "serial"


def test_rust_examples_are_not_serial_lanes(tmp_path: pathlib.Path) -> None:
    """Ignore nested block comments and raw strings without losing line numbers."""
    source = (
        '/* /* nested */ #[serial] */\nconst S: &str = r#"#[serial]"#;\n#[serial(db)]\n'
    )
    _lay_out(tmp_path, {"src/lib.rs": source})
    (file,) = build_test_parallelism_envelope(tmp_path)["serial_files"]
    assert file["unkeyed"] == 0
    assert file["keyed"][0]["line"] == 3


@pytest.mark.parametrize(
    ("workers", "state"),
    [
        ("''", "serial"),
        ("0", "serial"),
        ("'1'", "serial"),
        ("'-n 1'", "serial"),
        ("'-n 0'", "serial"),
        ("auto", "parallel"),
        ("4", "parallel"),
        ("'${{ matrix.workers }}'", "unresolved"),
    ],
)
def test_coverage_action_workers(
    tmp_path: pathlib.Path, workers: str, state: str
) -> None:
    """The action input controls xdist independently of local pytest settings."""
    workflow = (
        "on: push\njobs:\n  coverage:\n    steps:\n"
        "      - uses: leynos/shared-actions/.github/actions/generate-coverage@abc\n"
        f"        with:\n          pytest-workers: {workers}\n"
        "      - uses: other/action@abc\n        with:\n          pytest-workers: ''\n"
        "      - uses: leynos/shared-actions/.github/actions/generate-coverage@abc\n"
    )
    found = _uses(tmp_path, {".github/workflows/ci.yml": workflow})
    assert [(use["site"], use["state"]) for use in found] == [
        (".github/workflows/ci.yml:coverage", state)
    ]


def test_static_run_in_a_computed_matrix(tmp_path: pathlib.Path) -> None:
    """An opaque matrix leaves a literal pytest command readable."""
    workflow = _workflow(
        "pytest tests",
        "    strategy:\n      matrix: ${{ fromJSON(needs.plan.outputs.matrix) }}\n",
    )
    found = _uses(tmp_path, workflow)
    assert [use["state"] for use in found] == ["serial"]
    assert not build_test_parallelism_envelope(tmp_path)["problems"]


@pytest.mark.parametrize(
    "command",
    [
        "python -m pytest tests --rootdir=. " + chr(92) + "\n",
        (
            '@export PATH="$$PATH"; command -v cargo-nextest || '
            '{ echo "Install (nextest)"; exit 1; }; pytest'
        ),
        '@set -eu; cleanup() { echo "done (nextest)"; }; file=$$(mktemp); pytest',
    ],
)
def test_serial_command_survives_shell_preamble(
    tmp_path: pathlib.Path, command: str
) -> None:
    """A quoted closing parenthesis or final continuation cannot hide pytest."""
    found = _uses(tmp_path, {"Makefile": f"test:\n\t{command}\n"})
    assert [use["state"] for use in found] == ["serial"]
    assert not build_test_parallelism_envelope(tmp_path)["problems"]


def test_a_child_project_without_pytest_settings_keeps_the_root_ones(
    tmp_path: pathlib.Path,
) -> None:
    """Pytest searches past a `pyproject.toml` that has no pytest table."""
    files = _workflow(
        "pytest", "    defaults:\n      run:\n        working-directory: child\n"
    )
    files["pytest.ini"] = "[pytest]\naddopts = -n auto\n"
    files["child/pyproject.toml"] = '[project]\nname = "child"\n'
    (use,) = _uses(tmp_path, files)
    assert use["state"] == "parallel"


def test_a_later_assignment_replaces_an_unknown_value(
    tmp_path: pathlib.Path,
) -> None:
    """A resolved reassignment makes the name known again."""
    source = "FLAGS := $(UNSET)\nFLAGS := -n auto\ntest:\n\tpytest $(FLAGS)\n"
    (use,) = _uses(tmp_path, {"Makefile": source})
    assert use["state"] == "parallel"
