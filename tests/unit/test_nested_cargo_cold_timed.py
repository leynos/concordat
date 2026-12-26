"""Behaviour of the NC-010 and NC-015 readers on the two shapes they report."""

from __future__ import annotations

import typing as typ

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
    tmp_path: pathlib.Path, sources: dict[str, str]
) -> NestedCargoColdEnvelope:
    """Build the rule's envelope over a scratch checkout of ``sources``."""
    return build_nested_cargo_cold_envelope(_checkout(tmp_path, sources), PARAMETERS)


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
