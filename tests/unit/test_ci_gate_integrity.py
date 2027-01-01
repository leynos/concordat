"""Unit tests for the facts of the ci-gate-integrity rule."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.ci_gate_integrity_crates import first_doctest
from concordat.rules.ci_gate_integrity_doctests import script_runs_doctests
from concordat.rules.ci_gate_integrity_envelope import (
    build_ci_gate_integrity_envelope,
)
from concordat.rules.ci_gate_integrity_make import masked_recipes
from concordat.rules.ci_gate_integrity_workflows import make_goals
from concordat.rules.makefile_facts import inspect_makefile

if typ.TYPE_CHECKING:
    import pathlib

LIBRARY = "/// ```\n/// assert!(true);\n/// ```\npub fn f() {}\n"


def _write(checkout: pathlib.Path, files: dict[str, str]) -> pathlib.Path:
    """Write a checkout's files and return it."""
    for name, text in files.items():
        path = checkout / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return checkout


def _workflow(job: str) -> str:
    """Return a one-job workflow."""
    return f"on: push\njobs:\n  gate:\n    runs-on: ubuntu-latest\n{job}"


@pytest.mark.parametrize(
    ("job", "reasons"),
    [
        pytest.param(
            "    steps:\n      - run: make test\n        continue-on-error: true\n",
            1,
            id="tolerated-step",
        ),
        pytest.param(
            "    continue-on-error: true\n    steps:\n      - run: make lint\n",
            0,
            id="tolerated-job",
        ),
        pytest.param(
            "    steps:\n      - run: make typecheck\n        if: false\n",
            1,
            id="constant-false",
        ),
        pytest.param(
            "    steps:\n      - run: make test\n        if: always()\n",
            0,
            id="always",
        ),
        pytest.param(
            "    steps:\n      - run: make test\n        if: github.ref == 'x'\n",
            0,
            id="event-condition",
        ),
        pytest.param(
            "    steps:\n      - run: make docs\n        continue-on-error: true\n",
            0,
            id="not-a-gate",
        ),
    ],
)
def test_soft_gate_steps(tmp_path: pathlib.Path, job: str, reasons: int) -> None:
    """Only a gate step that cannot fail the run is reported."""
    checkout = _write(tmp_path, {".github/workflows/ci.yml": _workflow(job)})

    envelope = build_ci_gate_integrity_envelope(checkout)

    assert len(envelope["soft_steps"]) == reasons, envelope["soft_steps"]


def test_external_references_need_a_full_commit(tmp_path: pathlib.Path) -> None:
    """Tags are reported; full commits, local paths and images are not."""
    steps = "".join(
        f"      - uses: {uses}\n"
        for uses in (
            "actions/checkout@v4",
            f"actions/cache@{'a' * 40}",
            "./.github/actions/setup",
            "docker://alpine:3",
        )
    )
    checkout = _write(
        tmp_path,
        {".github/workflows/ci.yml": _workflow(f"    steps:\n{steps}")},
    )

    envelope = build_ci_gate_integrity_envelope(checkout)

    assert [entry["uses"] for entry in envelope["unpinned"]] == [
        "actions/checkout@v4"
    ], envelope["unpinned"]


@pytest.mark.parametrize(
    ("recipe", "masked"),
    [
        pytest.param("\truff check || true\n", True, id="or-true"),
        pytest.param("\t-cargo clippy\n", True, id="dash"),
        pytest.param("\tcargo doc; cargo clippy\n", True, id="semicolon"),
        pytest.param("\trm -f x || true\n", False, id="clean-up"),
        pytest.param(
            "\t@if command -v ty; then ty check; else echo no; fi\n",
            False,
            id="compound",
        ),
        pytest.param(
            "\truff check -j $(shell n=1; echo $$n)\n", False, id="substitution"
        ),
        pytest.param("\truff check && ty check\n", False, id="chained"),
        pytest.param("\techo ruff || true\n", False, id="tool-as-argument"),
        pytest.param("\truff --version || true\n", False, id="version-probe"),
        pytest.param("\tpython3 -c 'pass' ruff || true\n", False, id="python-string"),
        pytest.param("\trm -f build/ruff || true\n", False, id="tool-as-path"),
        pytest.param(
            "\tpython3 gate.py run -- ruff check || true\n", True, id="launched"
        ),
        pytest.param("\t@X=1 cargo test || true\n", True, id="after-assignment"),
    ],
)
def test_masked_gate_recipes(
    tmp_path: pathlib.Path, recipe: str, *, masked: bool
) -> None:
    """A recipe is reported when a gate tool's status is lost."""
    makefile = _write(tmp_path, {"Makefile": f"lint:\n{recipe}"}) / "Makefile"

    found = masked_recipes(makefile, inspect=inspect_makefile)

    assert bool(found["masked"]) is masked, found


def test_one_shell_without_errexit_loses_earlier_statuses(
    tmp_path: pathlib.Path,
) -> None:
    """`.ONESHELL` keeps only the last status unless the shell has `-e`."""
    body = "lint:\n\tcargo doc\n\tcargo clippy\n"
    lax = _write(tmp_path / "lax", {"Makefile": f".ONESHELL:\n{body}"})
    assert masked_recipes(lax / "Makefile", inspect=inspect_makefile)["masked"]
    for index, flags in enumerate(("-ec", "-eo pipefail -c", "-o errexit -c")):
        strict = _write(
            tmp_path / str(index),
            {"Makefile": f".SHELLFLAGS := {flags}\n.ONESHELL:\n{body}"},
        )
        found = masked_recipes(strict / "Makefile", inspect=inspect_makefile)
        assert not found["masked"], (flags, found)
    sequenced = _write(
        tmp_path / "sequenced",
        {"Makefile": ".SHELLFLAGS := -ec\nlint:\n\truff check; echo done\n"},
    )
    found = masked_recipes(sequenced / "Makefile", inspect=inspect_makefile)
    assert not found["masked"], found


def test_a_partly_read_makefile_is_reported_as_unread(
    tmp_path: pathlib.Path,
) -> None:
    """Included files are not read, so the Makefile is not reported as clean."""
    makefile = _write(tmp_path, {"Makefile": "include extra.mk\n"}) / "Makefile"

    found = masked_recipes(makefile, inspect=inspect_makefile)

    assert found["problems"], found


@pytest.mark.parametrize(
    ("script", "runs"),
    [
        pytest.param("cargo test", True, id="plain"),
        pytest.param("cargo test --doc --workspace", True, id="doc"),
        pytest.param('FLAGS="a (b)" cargo test --features x', True, id="quoted-env"),
        pytest.param("cargo test --all-targets", False, id="all-targets"),
        pytest.param("cargo nextest run", False, id="nextest"),
    ],
)
def test_commands_that_run_doctests(script: str, *, runs: bool) -> None:
    """`cargo test` runs doctests unless a target selector narrows it."""
    assert script_runs_doctests(script) is runs, script


@pytest.mark.parametrize(
    ("script", "runs"),
    [
        pytest.param("# cargo test --doc\ncargo nextest run", False, id="comment"),
        pytest.param("cargo nextest run # then --doc", False, id="trailing"),
        pytest.param('echo "#"; cargo test --doc', True, id="quoted-hash"),
    ],
)
def test_comments_prove_no_doctest_run(script: str, *, runs: bool) -> None:
    """A `--doc` in a comment runs nothing."""
    assert script_runs_doctests(script) is runs, script


def test_ignored_fences_are_not_doctests() -> None:
    """A fence rustdoc does not compile is not a doctest."""
    assert first_doctest("/// ```text\n/// x\n/// ```\n") == 0
    assert first_doctest(LIBRARY) == 1


@pytest.mark.parametrize(
    ("makefile", "reported"),
    [
        pytest.param("test:\n\tcargo nextest run\n", True, id="nextest-only"),
        pytest.param(
            "test:\n\tcargo nextest run\nifeq (1,1)\n\tcargo test --doc\nendif\n",
            False,
            id="conditional-doc-run",
        ),
        pytest.param(None, False, id="no-makefile"),
    ],
)
def test_unrun_doctests(
    tmp_path: pathlib.Path, makefile: str | None, *, reported: bool
) -> None:
    """Doctests are reported only when a Makefile gate is seen not to run them."""
    files = {"Cargo.toml": '[package]\nname = "x"\n', "src/lib.rs": LIBRARY}
    if makefile is not None:
        files["Makefile"] = makefile
    files[".claude/worktrees/w/Cargo.toml"] = files["Cargo.toml"]
    files[".claude/worktrees/w/src/lib.rs"] = LIBRARY

    envelope = build_ci_gate_integrity_envelope(_write(tmp_path, files))
    unread = [p for p in envelope["problems"] if "is not known" in p]
    assert bool(unread) is (makefile is None), envelope["problems"]
    netsuke = _write(
        tmp_path / "netsuke",
        files | {"Netsukefile": "command: cargo test --doc --workspace\n"},
    )

    assert not build_ci_gate_integrity_envelope(netsuke)["unrun_doctests"]
    step = "    steps:\n      - uses: ./cov\n        with: {doctests: 'true'}\n"
    covered = _write(
        tmp_path / "action",
        files | {".github/workflows/ci.yml": _workflow(step)},
    )
    assert not build_ci_gate_integrity_envelope(covered)["unrun_doctests"]

    found = [entry["manifest"] for entry in envelope["unrun_doctests"]]
    assert found == (["Cargo.toml"] if reported else []), found


@pytest.mark.parametrize(
    ("files", "unrun", "unchecked"),
    [
        pytest.param({"Makefile": "test:\n\t@cargo test\n"}, 0, 0, id="prefix"),
        pytest.param({"Makefile": "test:\n\tcargo test --no-run\n"}, 1, 0, id="no-run"),
        pytest.param(
            {
                "Makefile": "test:\n\t./scripts/test.sh\n",
                "scripts/test.sh": "cargo test\n",
            },
            0,
            0,
            id="cargo-script",
        ),
        pytest.param(
            {
                "Makefile": "test:\n\tcargo nextest run\n",
                "src/odd.rs": b"\xff",
            },
            0,
            1,
            id="unreadable-source",
        ),
        pytest.param({"Netsukefile": b"\xff"}, 0, 1, id="unreadable-netsukefile"),
    ],
)
def test_doctests_are_claimed_only_when_everything_was_read(
    tmp_path: pathlib.Path,
    files: dict[str, str | bytes],
    unrun: int,
    unchecked: int,
) -> None:
    """A finding needs every relevant file read, and prefixes are not commands."""
    checkout = _write(
        tmp_path,
        {
            "Cargo.toml": "[package]\nname = 'demo'\n",
            # Sorts after `odd.rs`, so the unreadable source is met first.
            "src/lib.rs": "pub mod z;\n",
            "src/z.rs": "//! ```\n//! demo();\n//! ```\n",
        },
    )
    for name, content in files.items():
        path = checkout / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
    envelope = build_ci_gate_integrity_envelope(checkout)
    assert len(envelope["unrun_doctests"]) == unrun, envelope
    assert len(envelope["problems"]) == unchecked, envelope


@pytest.mark.parametrize(
    "makefile",
    [
        pytest.param(
            "STRICT := -ec\n.SHELLFLAGS := $(STRICT)\nlint:\n\truff check; echo\n",
            id="errexit-by-reference",
        ),
        pytest.param(
            ".ONESHELL:\nlint:\n\truff check\n\t# done\n", id="trailing-comment"
        ),
    ],
)
def test_a_status_that_is_kept_is_not_reported(
    tmp_path: pathlib.Path, makefile: str
) -> None:
    """The flags are expanded, and a comment is not the last command."""
    checkout = _write(tmp_path, {"Makefile": makefile})
    found = masked_recipes(checkout / "Makefile", inspect=inspect_makefile)
    assert not found["masked"], found


@pytest.mark.parametrize(
    ("command", "goals"),
    [
        pytest.param("make test", ["test"], id="goal"),
        pytest.param("make -f test", [], id="another-makefile"),
        pytest.param("make -I test lint", ["lint"], id="option-value"),
        pytest.param("make --include-dir test all", ["all"], id="long-option-value"),
    ],
)
def test_an_option_value_is_not_a_goal(command: str, goals: list[str]) -> None:
    """Only what `make` would build counts as a gate goal."""
    assert make_goals(command) == goals


def test_a_library_outside_the_checkout_is_not_checked(
    tmp_path: pathlib.Path,
) -> None:
    """A `[lib] path` that leaves the checkout is reported, not walked."""
    _write(tmp_path, {"outside/lib.rs": "//! ```\n//! demo();\n//! ```\n"})
    checkout = _write(
        tmp_path / "repo",
        {
            "Cargo.toml": (
                "[package]\nname = 'demo'\n[lib]\npath = '../outside/lib.rs'\n"
            ),
            "Makefile": "test:\n\tcargo nextest run\n",
        },
    )
    envelope = build_ci_gate_integrity_envelope(checkout)
    assert not envelope["unrun_doctests"], envelope
    assert len(envelope["problems"]) == 1, envelope


@pytest.mark.parametrize(
    ("script", "runs"),
    [
        pytest.param("echo --doc", False, id="printed-flag"),
        pytest.param("cargo test --features llvm-cov", True, id="feature-named-so"),
        pytest.param("cargo build --features test", False, id="build"),
        pytest.param("cargo hack test", True, id="wrapper"),
        pytest.param("printf %s $'it\\' #'; cargo test", True, id="ansi-c-quote"),
    ],
)
def test_the_cargo_subcommand_is_what_counts(script: str, *, runs: bool) -> None:
    """Option values, printed text and quoted hashes are not the command."""
    assert script_runs_doctests(script) is runs


def test_a_spaced_ignore_fence_is_not_a_doctest() -> None:
    """Rustdoc allows spaces between a fence's attributes."""
    assert first_doctest("/// ```rust, ignore\n/// x();\n/// ```\n") == 0


def test_an_unread_workflow_leaves_doctests_unchecked(
    tmp_path: pathlib.Path,
) -> None:
    """The unread file might be what runs them."""
    checkout = _write(
        tmp_path,
        {
            "Cargo.toml": "[package]\nname = 'demo'\n",
            "src/lib.rs": "//! ```\n//! demo();\n//! ```\n",
            "Makefile": "test:\n\tcargo nextest run\n",
            ".github/workflows/ci.yml": "jobs: [unclosed\n",
        },
    )
    envelope = build_ci_gate_integrity_envelope(checkout)
    assert not envelope["unrun_doctests"], envelope
    assert len(envelope["problems"]) == 2, envelope
