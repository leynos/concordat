"""Shared fixtures and helpers for the nested-cargo-nextest tests.

The real policy is run against temporary checkouts whose nextest configuration
and Rust sources are chosen by each test module. The corpus fixtures and the
checkout helpers live here so that each test module states only the scenario it
covers.
"""

from __future__ import annotations

import dataclasses
import json
import typing as typ

import pygit2

from concordat.rules import runner

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    import pytest

RULE_ID = "nested-cargo-nextest"


BUILD_TEST = (
    "use std::process::Command;\n"
    "#[test]\nfn compiles() {\n"
    '    Command::new("cargo").args(["build", "--bin", "x"]).status().unwrap();\n'
    "}\n"
)


RUSTC_TEST = (
    "use std::process::Command;\n"
    "#[test]\nfn direct() {\n"
    '    Command::new("rustc").arg("fixture.rs").status().unwrap();\n}\n'
)


RUSTC_VERSION_TEST = RUSTC_TEST.replace('"fixture.rs"', '"--version"')


RUSTC_VERBOSE_VERSION_TEST = RUSTC_TEST.replace('"fixture.rs"', '"-vV"')


RUSTC_SHORT_VERSION_TEST = RUSTC_TEST.replace('.arg("fixture.rs")', '.args(["-V"])')


RUSTC_PRINT_TEST = RUSTC_TEST.replace('"fixture.rs"', '"--print=sysroot"')


RUSTC_VERSION_THEN_COMPILE_TEST = (
    "use std::process::Command;\n"
    "#[test]\nfn probe_then_compile() {\n"
    '    Command::new("rustc").arg("--version").status().unwrap();\n'
    '    Command::new("rustc").arg("fixture.rs").status().unwrap();\n}\n'
)


METADATA_TEST = (
    "use std::process::Command;\n"
    "#[test]\nfn reads() {\n"
    '    Command::new("cargo").args(["metadata"]).output().unwrap();\n}\n'
)


CLEAN = (
    "[test-groups.cargo-spawning]\nmax-threads = 1\n"
    '[profile.default]\nslow-timeout = { period = "60s", terminate-after = 5 }\n'
    'global-timeout = "30m"\n'
    '[[profile.default.overrides]]\nfilter = "binary(ui)"\n'
    'test-group = "cargo-spawning"\n'
)


def put(root: pathlib.Path, relative: str, text: str) -> None:
    """Write one file, creating its directory."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def ids(root: pathlib.Path) -> set[str]:
    """Return the rule ids the real policy reports for a checkout."""
    return {finding.rule_id for finding in runner.run_rule(RULE_ID, root).findings}


def ids_for(root: pathlib.Path, source: str) -> set[str]:
    """Write a minimal checkout holding *source* and return the rule ids.

    Returns
    -------
    set[str]
        The rule ids the real policy reports for the checkout.
    """
    put(root, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(root, "tests/common/mod.rs", source)
    return ids(root)


@dataclasses.dataclass(frozen=True, slots=True)
class Case:
    """One source, one configuration and the findings they must draw."""

    source: str
    config: str | None
    expected: set[str]
    path: str = "tests/ui.rs"


NO_GROUP = CLEAN.replace("max-threads = 1", "max-threads = 4")


NO_SLOW = CLEAN.replace('slow-timeout = { period = "60s", terminate-after = 5 }\n', "")


NO_GLOBAL = CLEAN.replace('global-timeout = "30m"\n', "")


NOT_NAMED = CLEAN.replace("binary(ui)", "binary(other)")


def result_with(
    monkeypatch: pytest.MonkeyPatch,
    root: pathlib.Path,
    parameters: cabc.Mapping[str, object],
) -> runner.RuleRunResult:
    """Run the rule as if its manifest declared *parameters*.

    Returns
    -------
    runner.RuleRunResult
        The result the package reports under *parameters*.
    """
    monkeypatch.setattr(runner, "_rule_parameters", lambda _rule_dir: dict(parameters))
    return runner.run_rule(RULE_ID, root)


def unbounded_checkout(root: pathlib.Path) -> None:
    """Write a repository whose cargo-spawning test has no nextest configuration."""
    pygit2.init_repository(str(root)).remotes.create(
        "origin", "https://github.com/leynos/example.git"
    )
    put(root, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(root, "tests/ui.rs", BUILD_TEST)


def exemption(**overrides: str) -> dict[str, str]:
    """Return a complete exemption for the spawner, with overrides."""
    return {
        "repository": "leynos/example",
        "path": "tests/ui.rs",
        "rationale": "runs a prebuilt compiler fixture bounded by the job",
        "review_trigger": "review when the fixture starts compiling",
    } | overrides


HANDED_ON = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    add_build_request(&mut command);\n}\n"
    "fn add_build_request(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n}\n'
)


HANDED_ON_QUERY = HANDED_ON.replace('"build"', '"metadata"')


def grouped_config(filter_expression: str) -> str:
    r"""Return a bounded configuration whose one grouped override uses a filter.

    The filter is serialised as a TOML basic string, so a backslash in the
    filter (`\)`, which the filter parser reads as data) survives the
    configuration instead of being rejected as an unknown escape. Non-ASCII
    text is written as itself: JSON's surrogate escapes are not valid TOML.

    Returns
    -------
    str
        The configuration text with the filter in place of `binary(ui)`.
    """
    return CLEAN.replace(
        '"binary(ui)"', json.dumps(filter_expression, ensure_ascii=False)
    )


BLOCK_VALUED_LOOP_ITERATOR = (
    "use std::process::Command;\n"
    "fn build_test_binary() {\n"
    '    let mut command = Command::new(env!("CARGO"));\n'
    "    for configure in { [noop as fn(&mut Command)] } {\n"
    "        configure(&mut command);\n"
    "    }\n"
    "}\n"
    "fn configure(command: &mut Command) {\n"
    '    command.arg("build").status().unwrap();\n'
    "}\n"
    "fn noop(_command: &mut Command) {}\n"
)
