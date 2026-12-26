"""Behaviour of the NC-010 and NC-015 readers on the two shapes they report."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.rules.nested_cargo_cold_envelope import (
    NestedCargoColdEnvelope,
    build_nested_cargo_cold_envelope,
)

if typ.TYPE_CHECKING:
    import pathlib

PARAMETERS: typ.Final = {
    "preparation_gates": {
        "functions": ["ensure_prepared"],
        "tests": ["nested_fixture_preparation$"],
    }
}
MANIFEST: typ.Final = '[package]\nname = "app"\nversion = "0.1.0"\n'
GATE: typ.Final = "#[test]\nfn nested_fixture_preparation() {}\n"


def _checkout(tmp_path: pathlib.Path, sources: dict[str, str]) -> pathlib.Path:
    """Write a one-crate checkout that declares a preparation test."""
    files = {"Cargo.toml": MANIFEST, "tests/prepare.rs": GATE, **sources}
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def _envelope(
    tmp_path: pathlib.Path,
    sources: dict[str, str],
    parameters: dict[str, typ.Any] = PARAMETERS,
) -> NestedCargoColdEnvelope:
    """Build the rule's envelope over a scratch checkout of ``sources``."""
    return build_nested_cargo_cold_envelope(_checkout(tmp_path, sources), parameters)


DETACHED: typ.Final = """
fn run() {
    let mut command = Command::new(tool());
    command.env_remove("CARGO_TARGET_DIR");
    command.output().unwrap();
}

#[test]
fn falls_back_to_the_workspace_target() {
    run();
}
"""


def test_a_test_that_leaves_the_prepared_folder_is_reported(
    tmp_path: pathlib.Path,
) -> None:
    """A helper that removes the folder and runs a child is followed."""
    detached = _envelope(tmp_path, {"tests/target.rs": DETACHED})["detached"]

    assert [fact["test"] for fact in detached] == [
        "falls_back_to_the_workspace_target"
    ], f"expected the one detached test, got {detached}"


def test_a_test_that_calls_its_gate_is_not_reported(tmp_path: pathlib.Path) -> None:
    """Calling the gate accounts for the folder the child builds into."""
    gated = DETACHED.replace("    run();", "    ensure_prepared();\n    run();")

    detached = _envelope(tmp_path, {"tests/target.rs": gated})["detached"]

    assert detached == [], f"a gated test must not be reported, got {detached}"


def test_a_test_that_only_asks_cargo_metadata_is_not_reported(
    tmp_path: pathlib.Path,
) -> None:
    """`cargo metadata` names the folder without building into it."""
    metadata = DETACHED.replace(
        "command.output()", 'command.arg("metadata");\n    command.output()'
    )

    detached = _envelope(tmp_path, {"tests/target.rs": metadata})["detached"]

    assert detached == [], f"metadata compiles nothing, got {detached}"


LIMIT: typ.Final = "const CHILD_TIMEOUT: Duration = Duration::from_secs(300);\n"
COMPILE: typ.Final = """
#[test]
fn addition_triggers_rebuild() {
    let mut command = Command::new(env!("CARGO"));
    command.args(["test", "--offline"]);
    run_bounded(command, CHILD_TIMEOUT);
}
"""


def test_a_fixed_limit_over_a_compile_is_reported(tmp_path: pathlib.Path) -> None:
    """The limit and the command are matched across one target's modules."""
    bounded = _envelope(
        tmp_path,
        {"tests/rebuild.rs": COMPILE, "tests/rebuild/process.rs": LIMIT},
    )["bounded"]

    assert [(fact["path"], fact["line"]) for fact in bounded] == [
        ("tests/rebuild/process.rs", 1)
    ], f"expected the limit to be reported, got {bounded}"


def test_a_compile_moved_into_preparation_passes(tmp_path: pathlib.Path) -> None:
    """A limit on a preparation module is where a long compile belongs."""
    bounded = _envelope(
        tmp_path,
        {
            "tests/rebuild.rs": "#[test]\nfn observes() {}\n",
            "tests/rebuild/preparation.rs": LIMIT + COMPILE,
        },
    )["bounded"]

    assert bounded == [], f"preparation must not be reported, got {bounded}"


PREPARED: typ.Final = COMPILE.replace(
    "    run_bounded", "    ensure_prepared();\n    run_bounded"
)


def test_a_warmed_compile_is_not_reported(tmp_path: pathlib.Path) -> None:
    """A gated target that forces no rebuild finds its build ready."""
    bounded = _envelope(tmp_path, {"tests/rebuild.rs": LIMIT + PREPARED})["bounded"]

    assert bounded == [], f"a warm compile must not be reported, got {bounded}"


def test_a_forced_rebuild_is_reported_despite_the_gate(
    tmp_path: pathlib.Path,
) -> None:
    """Moving a source time forward compiles again inside the limit."""
    touch = "\nfn touch(f: File) {\n    f.set_modified(later());\n}\n"
    forced = LIMIT + PREPARED + touch

    bounded = _envelope(tmp_path, {"tests/rebuild.rs": forced})["bounded"]

    assert [fact["line"] for fact in bounded] == [1], (
        f"a forced rebuild must be reported, got {bounded}"
    )


def test_a_gate_in_another_target_covers_nothing(tmp_path: pathlib.Path) -> None:
    """Only the target that compiles can declare its compile warm."""
    bounded = _envelope(
        tmp_path,
        {
            "tests/gated.rs": "#[test]\nfn reads() {\n    ensure_prepared();\n}\n",
            "tests/rebuild.rs": LIMIT + COMPILE,
        },
    )["bounded"]

    assert [fact["path"] for fact in bounded] == ["tests/rebuild.rs"], (
        f"an uncovered target must be reported, got {bounded}"
    )


@pytest.mark.parametrize(
    "mention",
    [
        "    // ensure_prepared();\n    run();",
        "    fn ensure_prepared() {}\n    run();",
    ],
    ids=["comment", "definition"],
)
def test_a_gate_that_is_only_mentioned_does_not_gate_a_detached_test(
    tmp_path: pathlib.Path, mention: str
) -> None:
    """Neither a comment nor a definition is a call."""
    source = DETACHED.replace("    run();", mention)

    detached = _envelope(tmp_path, {"tests/target.rs": source})["detached"]

    assert len(detached) == 1, f"an ungated test must be reported, got {detached}"


@pytest.mark.parametrize(
    "mention",
    ["// ensure_prepared();\n", "fn ensure_prepared() {}\n"],
    ids=["comment", "definition"],
)
def test_a_gate_that_is_only_mentioned_warms_nothing(
    tmp_path: pathlib.Path, mention: str
) -> None:
    """A target that never calls its gate is not prepared."""
    source = {"tests/rebuild.rs": LIMIT + mention + COMPILE}

    bounded = _envelope(tmp_path, source)["bounded"]

    assert len(bounded) == 1, f"an unprepared target must be reported, got {bounded}"


@pytest.mark.parametrize(
    "body",
    [
        '// Command::new("cargo").arg("build").status();\n',
        (
            'fn lists() {\n    Command::new("cargo").arg("metadata").status();\n'
            '    Command::new("echo").arg("test").status();\n}\n'
        ),
    ],
    ids=["comment", "another programs argument"],
)
def test_no_compile_evidence_means_no_bounded_fact(
    tmp_path: pathlib.Path, body: str
) -> None:
    """A commented command, or another program's argument, compiles nothing."""
    bounded = _envelope(tmp_path, {"tests/rebuild.rs": LIMIT + body})["bounded"]

    assert bounded == [], f"nothing compiles here, got {bounded}"


@pytest.mark.parametrize(
    "arguments",
    ['&["build"]', '&["nextest", "run"]', '&["clippy", "--all-targets"]'],
)
def test_a_borrowed_argument_array_is_compile_evidence(
    tmp_path: pathlib.Path, arguments: str
) -> None:
    """Borrowing the array changes nothing about what Cargo does."""
    source = LIMIT + COMPILE.replace('["test", "--offline"]', arguments)

    bounded = _envelope(tmp_path, {"tests/rebuild.rs": source})["bounded"]

    assert len(bounded) == 1, f"expected a bounded compile, got {bounded}"


def test_an_ancestor_named_preparation_excludes_nothing(
    tmp_path: pathlib.Path,
) -> None:
    """Only a preparation module below `tests` is left out."""
    crate = "crates/preparation-tools"
    sources = {
        f"{crate}/Cargo.toml": MANIFEST,
        f"{crate}/tests/rebuild.rs": LIMIT + COMPILE,
    }

    bounded = _envelope(tmp_path, sources)["bounded"]

    assert [fact["path"] for fact in bounded] == [f"{crate}/tests/rebuild.rs"], (
        f"the crate's name must not hide its limit, got {bounded}"
    )


@pytest.mark.parametrize(
    ("mention", "reported"),
    [("    fn fn_prepare() {}\n", 1), ("    fn_prepare();\n", 0)],
    ids=["definition", "call"],
)
def test_a_gate_named_like_the_keyword_is_told_from_its_definition(
    tmp_path: pathlib.Path, mention: str, reported: int
) -> None:
    """Only the `fn` keyword marks a definition, not a name that starts so."""
    source = DETACHED.replace("    run();", mention + "    run();")
    gates = PARAMETERS["preparation_gates"] | {"functions": ["fn_prepare"]}

    detached = _envelope(
        tmp_path, {"tests/target.rs": source}, {"preparation_gates": gates}
    )["detached"]

    assert len(detached) == reported, f"expected {reported}, got {detached}"


@pytest.mark.parametrize(
    ("program", "reported"),
    [('"echo"', 0), ('"/bin/sh"', 1), ('"make"', 1), ("tool()", 1)],
)
def test_only_a_program_that_may_build_makes_a_test_detached(
    tmp_path: pathlib.Path, program: str, reported: int
) -> None:
    """A literal program that cannot build compiles nothing anywhere."""
    source = DETACHED.replace("Command::new(tool())", f"Command::new({program})")

    detached = _envelope(tmp_path, {"tests/target.rs": source})["detached"]

    assert len(detached) == reported, f"expected {reported}, got {detached}"
