"""Specify the uv-gate-baseline policy-input envelope."""

from __future__ import annotations

import hashlib
import pathlib
import typing as typ

import pytest

from concordat.errors import OperationalRuleError
from concordat.rules import packages, runner
from concordat.rules.uv_gate_envelope import (
    ENVELOPE_KIND,
    ENVELOPE_SCHEMA_VERSION,
    build_uv_gate_envelope,
)

RULE_ID: typ.Final = "uv-gate-baseline"
SHA: typ.Final = "0123456789abcdef0123456789abcdef01234567"


def _write(checkout: pathlib.Path, relative: str, text: str) -> pathlib.Path:
    """Write *text* at *relative* under *checkout* and return the path."""
    path = checkout / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_an_empty_checkout_carries_no_facts(tmp_path: pathlib.Path) -> None:
    """Nothing to read is recorded as absence, never as a decoding error."""
    envelope = build_uv_gate_envelope(tmp_path)

    assert envelope["schema_version"] == ENVELOPE_SCHEMA_VERSION
    assert envelope["kind"] == ENVELOPE_KIND
    assert envelope["makefile"] is None
    assert envelope["gate"] is None
    assert envelope["pyproject"] is None
    assert envelope["workflows"] == []
    assert envelope["actions"] == []
    assert envelope["requirements"] == []
    assert envelope["git_sources"] == []
    assert envelope["applicability"] == {
        "root_makefile": False,
        "pyproject": False,
        "uv_lock": False,
        "gate_file": False,
    }


def test_the_helper_is_recorded_as_the_digest_of_its_bytes(
    tmp_path: pathlib.Path,
) -> None:
    """A re-encoded copy differs, so the digest is of the bytes on disk."""
    data = b"# helper\r\nprint('x')\n"
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "uv_gate.py").write_bytes(data)

    envelope = build_uv_gate_envelope(tmp_path)

    assert envelope["gate"] == {
        "path": "scripts/uv_gate.py",
        "sha256": hashlib.sha256(data).hexdigest(),
        "error": None,
    }
    assert envelope["applicability"]["gate_file"] is True


def test_the_lock_is_noted_beside_the_project(tmp_path: pathlib.Path) -> None:
    """pyproject.toml and uv.lock are separate applicability facts."""
    _write(tmp_path, "pyproject.toml", "[project]\nname = 'x'\n")
    _write(tmp_path, "uv.lock", "version = 1\n")

    applicability = build_uv_gate_envelope(tmp_path)["applicability"]

    assert applicability["pyproject"] is True
    assert applicability["uv_lock"] is True


def test_requirements_come_from_every_table_that_declares_them(
    tmp_path: pathlib.Path,
) -> None:
    """Dependencies, extras, groups, build requirements and legacy dev lists."""
    _write(
        tmp_path,
        "pyproject.toml",
        """\
[project]
name = "x"
dependencies = ["a>=1"]
[project.optional-dependencies]
extra = ["b==2"]
[dependency-groups]
dev = ["c", {include-group = "other"}]
[build-system]
requires = ["hatchling"]
[tool.uv]
dev-dependencies = ["d"]
""",
    )

    pairs = [
        (item["origin"], item["spec"])
        for item in build_uv_gate_envelope(tmp_path)["requirements"]
    ]

    assert pairs == [
        ("project.dependencies", "a>=1"),
        ("project.optional-dependencies.extra", "b==2"),
        ("dependency-groups.dev", "c"),
        ("build-system.requires", "hatchling"),
        ("tool.uv.dev-dependencies", "d"),
    ]


def test_git_sources_keep_every_revision_selector(tmp_path: pathlib.Path) -> None:
    """A source may carry rev, tag or branch, and may be a list by marker."""
    _write(
        tmp_path,
        "pyproject.toml",
        f"""\
[tool.uv.sources]
a = {{ git = "https://example.invalid/a.git", rev = "{SHA}" }}
b = [{{ git = "https://example.invalid/b.git", tag = "v1" }}, {{ path = "../b" }}]
c = {{ git = "https://example.invalid/c.git", branch = "main" }}
d = {{ workspace = true }}
""",
    )

    sources = build_uv_gate_envelope(tmp_path)["git_sources"]

    assert sources == [
        {
            "name": "a",
            "git": "https://example.invalid/a.git",
            "rev": SHA,
            "tag": None,
            "branch": None,
        },
        {
            "name": "b",
            "git": "https://example.invalid/b.git",
            "rev": None,
            "tag": "v1",
            "branch": None,
        },
        {
            "name": "c",
            "git": "https://example.invalid/c.git",
            "rev": None,
            "tag": None,
            "branch": "main",
        },
    ]


@pytest.mark.parametrize(
    ("content", "reason"),
    [(b"[project\n", "invalid TOML"), (b"\xff\xfe", "not UTF-8")],
    ids=["invalid TOML", "not UTF-8"],
)
def test_an_undecodable_pyproject_keeps_its_reason(
    tmp_path: pathlib.Path, content: bytes, reason: str
) -> None:
    """A content failure is evidence for an indeterminate verdict, not absence."""
    (tmp_path / "pyproject.toml").write_bytes(content)

    envelope = build_uv_gate_envelope(tmp_path)

    assert envelope["pyproject"] is not None
    assert envelope["pyproject"]["parsed"] is None
    assert reason in str(envelope["pyproject"]["error"])
    assert envelope["requirements"] == []


def test_actions_are_ordered_whatever_order_the_filesystem_lists_them(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Directory listing order is arbitrary, so the envelope sorts it."""
    for name in ("a", "b", "c"):
        _write(tmp_path, f".github/actions/{name}/action.yml", f"name: {name}\n")
    real_iterdir = pathlib.Path.iterdir
    monkeypatch.setattr(
        pathlib.Path,
        "iterdir",
        lambda self: iter(sorted(real_iterdir(self), reverse=True)),
    )

    envelope = build_uv_gate_envelope(tmp_path)

    assert [item["path"] for item in envelope["actions"]] == [
        ".github/actions/a/action.yml",
        ".github/actions/b/action.yml",
        ".github/actions/c/action.yml",
    ]


def test_workflows_and_composite_actions_are_both_decoded(
    tmp_path: pathlib.Path,
) -> None:
    """The cache variables can be set in either, so both are read."""
    _write(tmp_path, ".github/workflows/ci.yml", "name: ci\non: push\njobs: {}\n")
    _write(
        tmp_path, ".github/actions/b/action.yml", "name: b\nruns: {using: composite}\n"
    )
    _write(
        tmp_path, ".github/actions/a/action.yaml", "name: a\nruns: {using: composite}\n"
    )
    _write(tmp_path, ".github/actions/c/README.md", "no action file here\n")

    envelope = build_uv_gate_envelope(tmp_path)

    assert [item["path"] for item in envelope["workflows"]] == [
        ".github/workflows/ci.yml"
    ]
    assert [item["path"] for item in envelope["actions"]] == [
        ".github/actions/a/action.yaml",
        ".github/actions/b/action.yml",
    ]


def test_actions_nested_below_other_directories_are_found(
    tmp_path: pathlib.Path,
) -> None:
    """A composite action may sit at any depth under `.github/actions`."""
    _write(tmp_path, ".github/actions/top/action.yml", "name: top\n")
    _write(tmp_path, ".github/actions/setup/python/action.yml", "name: nested\n")
    _write(tmp_path, ".github/actions/setup/python/deep/action.yaml", "name: deep\n")
    _write(tmp_path, ".github/actions/setup/notes.md", "no manifest\n")

    envelope = build_uv_gate_envelope(tmp_path)

    assert [item["path"] for item in envelope["actions"]] == [
        ".github/actions/setup/python/action.yml",
        ".github/actions/setup/python/deep/action.yaml",
        ".github/actions/top/action.yml",
    ]


def test_an_undecodable_action_keeps_its_error(tmp_path: pathlib.Path) -> None:
    """An action that cannot be decoded is carried, not dropped."""
    _write(tmp_path, ".github/actions/a/action.yml", "runs: [unterminated\n")

    [action] = build_uv_gate_envelope(tmp_path)["actions"]

    assert action["parsed"] is None
    assert action["error"]


def test_a_gate_outside_the_checkout_is_refused(tmp_path: pathlib.Path) -> None:
    """No policy input is read from outside the checkout."""
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    outside = tmp_path / "secret.py"
    outside.write_text("secret\n", encoding="utf-8")
    (checkout / "scripts" / "uv_gate.py").symlink_to(outside)

    with pytest.raises(OperationalRuleError):
        build_uv_gate_envelope(checkout)


def test_the_package_resolves_to_this_envelope(tmp_path: pathlib.Path) -> None:
    """The registry names this builder for the package and for its kind."""
    builder = packages.PACKAGE_ENVELOPE_BUILDERS[RULE_ID]

    assert builder is packages.INPUT_KIND_ENVELOPE_BUILDERS[ENVELOPE_KIND]
    assert builder(tmp_path)["kind"] == ENVELOPE_KIND


@pytest.mark.parametrize(
    ("event", "command", "checked"),
    [
        ("pull_request", "uv lock --check", True),
        ("[push, pull_request]", "uv sync --group dev --locked", True),
        ("{pull_request: {}}", "uv run --locked pytest", True),
        ("pull_request", "python3 scripts/uv_gate.py prepare --group dev", True),
        ("pull_request", "make lint", True),
        ("pull_request", "make unrelated", False),
        ("pull_request", "uv run --no-project --locked pytest", False),
        ("pull_request", "uv sync --locked --project elsewhere", False),
        ("push", "uv lock --check", False),
        ("pull_request", "echo uv sync --locked", False),
        ("pull_request", "uv run pytest --locked", False),
        ("pull_request", "uv sync --frozen", False),
        ("pull_request", "uv lock --check || true", False),
        ("pull_request", "make lint CHANGED_MARKDOWN=", True),
        ("pull_request", "make lint UV_GATE=true", False),
        ("pull_request", "UV_CACHE_DIR=.uv-cache uv sync --locked", True),
        ("pull_request", "UV_FROZEN=1 uv run --locked pytest", False),
    ],
)
def test_pr_lock_freshness(
    tmp_path: pathlib.Path, event: str, command: str, *, checked: bool
) -> None:
    """Credit only a check on the pull-request execution path."""
    _write(tmp_path, "uv.lock", "version = 1\n")
    _write(
        tmp_path,
        "Makefile",
        "UV_GATE = python3 scripts/uv_gate.py\n"
        "lint: build\nbuild:\n\t$(UV_GATE) prepare\n",
    )
    workflow = ".github/workflows/check.yml"
    _write(
        tmp_path,
        workflow,
        f"on: {event}\njobs:\n  lint:\n    steps:\n      - run: {command}\n",
    )
    result = runner.run_rule(RULE_ID, tmp_path)
    findings = [f for f in result.findings if f.rule_id == "UV-008"]
    assert (not findings) is checked
    if not checked:
        assert workflow in findings[0].message


def test_read_only_lock_recipe_is_not_a_lock_rewrite(tmp_path: pathlib.Path) -> None:
    """UV-005 permits the read-only lock check required by UV-008."""
    _write(tmp_path, "uv.lock", "version = 1\n")
    _write(tmp_path, "Makefile", "check:\n\tuv lock --check\n")
    _write(
        tmp_path,
        ".github/workflows/ci.yml",
        "on: pull_request\njobs:\n  check:\n    steps:\n      - run: make check\n",
    )
    result = runner.run_rule(RULE_ID, tmp_path)
    assert not {f.rule_id for f in result.findings} & {"UV-005", "UV-008"}


@pytest.mark.parametrize(
    ("condition", "verdicts"),
    [
        ("matrix.smoke == false", []),
        ("${{ !matrix.smoke }}", []),
        ("github.event_name == 'pull_request' && matrix.smoke", []),
        ("matrix.smoke == 'never'", ["indeterminate"]),
        ("github.event_name == 'push'", ["noncompliant"]),
        ("github.actor != 'dependabot[bot]'", ["indeterminate"]),
        ("matrix.absent == false", ["indeterminate"]),
    ],
)
def test_conditional_lock_check(
    tmp_path: pathlib.Path, condition: str, verdicts: list[str]
) -> None:
    """A step counts when a leg certainly runs it on a pull request."""
    _write(tmp_path, "uv.lock", "version = 1\n")
    _write(tmp_path, "Makefile", "build:\n\tcc -o x x.c\n")
    _write(
        tmp_path,
        ".github/workflows/check.yml",
        "on: pull_request\njobs:\n  lint:\n    strategy:\n      matrix:\n"
        "        include:\n          - smoke: false\n          - smoke: true\n"
        "    steps:\n      - run: uv lock --check\n"
        f'        if: "{condition}"\n',
    )
    result = runner.run_rule(RULE_ID, tmp_path)
    assert [f.verdict for f in result.findings if f.rule_id == "UV-008"] == verdicts


def _lock_findings(
    checkout: pathlib.Path, makefile: str, workflow: str
) -> list[tuple[str, str]]:
    """Return the UV-005 and UV-008 verdicts for a locked checkout."""
    _write(checkout, "uv.lock", "version = 1\n")
    _write(checkout, "Makefile", makefile)
    _write(checkout, ".github/workflows/check.yml", workflow)
    result = runner.run_rule(RULE_ID, checkout)
    return [
        (f.rule_id, f.verdict)
        for f in result.findings
        if f.rule_id in {"UV-005", "UV-008"}
    ]


_UNCHECKED = [("UV-008", "noncompliant")]
_STEP = "on: pull_request\njobs:\n  lint:\n    steps:\n      - run: {run}\n"


@pytest.mark.parametrize("prefix", ["@", "+"])
def test_a_quiet_read_only_lock_check_is_not_a_rewrite(
    tmp_path: pathlib.Path, prefix: str
) -> None:
    """Make's `@` and `+` do not turn `uv lock --check` into a rewrite."""
    makefile = f"check:\n\t{prefix}uv lock --check\n"
    assert not _lock_findings(tmp_path, makefile, _STEP.format(run="make check"))


@pytest.mark.parametrize("special", [".IGNORE:", ".IGNORE: check"])
def test_a_check_whose_failure_make_ignores_does_not_count(
    tmp_path: pathlib.Path, special: str
) -> None:
    """`.IGNORE` masks the recipe just as a `-` prefix does."""
    makefile = f"{special}\ncheck:\n\tuv lock --check\n"
    workflow = _STEP.format(run="make check")
    assert _lock_findings(tmp_path, makefile, workflow) == _UNCHECKED


def test_an_or_expression_is_not_decided(tmp_path: pathlib.Path) -> None:
    """`false && false || true` is true, so splitting on `&&` would mislead."""
    workflow = _STEP.format(run="uv lock --check") + (
        "        if: false && false || true\n"
    )
    findings = _lock_findings(tmp_path, "build:\n\ttrue\n", workflow)
    assert findings == [("UV-008", "indeterminate")]


def test_a_mixed_type_comparison_is_not_decided(tmp_path: pathlib.Path) -> None:
    """The string "false" is not the Boolean false."""
    workflow = (
        "on: pull_request\njobs:\n  lint:\n    strategy:\n      matrix:\n"
        '        include:\n          - check: "false"\n'
        "    steps:\n      - run: uv lock --check\n"
        "        if: matrix.check == false\n"
    )
    findings = _lock_findings(tmp_path, "build:\n\ttrue\n", workflow)
    assert findings == [("UV-008", "indeterminate")]


@pytest.mark.parametrize(
    ("step_directory", "expected"), [(".", []), ("tools", _UNCHECKED)]
)
def test_the_nearest_working_directory_decides(
    tmp_path: pathlib.Path, step_directory: str, expected: list[tuple[str, str]]
) -> None:
    """A step's directory overrides the job's, which overrides the workflow's."""
    workflow = (
        "on: pull_request\ndefaults:\n  run:\n    working-directory: tools\n"
        "jobs:\n  lint:\n    steps:\n      - run: uv lock --check\n"
        f"        working-directory: {step_directory}\n"
    )
    assert _lock_findings(tmp_path, "build:\n\ttrue\n", workflow) == expected
