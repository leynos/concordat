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
