"""Policy, configuration and exemptions for the nextest rule."""

from __future__ import annotations

import typing as typ

import pygit2
import pytest

from concordat.rules import (
    packages,
    runner,
)
from concordat.rules.nested_cargo_nextest_envelope import (
    build_nested_cargo_nextest_envelope,
)
from tests.unit.nested_cargo_nextest_support import (
    BUILD_TEST,
    CLEAN,
    METADATA_TEST,
    NO_GLOBAL,
    NO_GROUP,
    NO_SLOW,
    NOT_NAMED,
    RULE_ID,
    RUSTC_PRINT_TEST,
    RUSTC_SHORT_VERSION_TEST,
    RUSTC_TEST,
    RUSTC_VERBOSE_VERSION_TEST,
    RUSTC_VERSION_TEST,
    RUSTC_VERSION_THEN_COMPILE_TEST,
    Case,
    exemption,
    ids,
    put,
    result_with,
    unbounded_checkout,
)

if typ.TYPE_CHECKING:
    import pathlib

CASES = {
    "bounded": Case(BUILD_TEST, CLEAN, set()),
    "no-configuration": Case(BUILD_TEST, None, {"NC-004"}),
    "no-serial-group": Case(BUILD_TEST, NO_GROUP, {"NC-004"}),
    "no-slow-timeout": Case(BUILD_TEST, NO_SLOW, {"NC-004"}),
    "no-global-timeout": Case(BUILD_TEST, NO_GLOBAL, {"NC-004"}),
    "binary-not-named": Case(BUILD_TEST, NOT_NAMED, {"NC-005"}),
    "test-named-instead-of-binary": Case(
        BUILD_TEST, CLEAN.replace("binary(ui)", "test(compiles)"), set()
    ),
    "direct-rustc-counts": Case(RUSTC_TEST, None, {"NC-004"}),
    "rustc-version-probe-does-not": Case(RUSTC_VERSION_TEST, None, set()),
    "rustc-verbose-version-probe-does-not": Case(
        RUSTC_VERBOSE_VERSION_TEST, None, set()
    ),
    "rustc-short-version-probe-does-not": Case(RUSTC_SHORT_VERSION_TEST, None, set()),
    "rustc-print-query-does-not": Case(RUSTC_PRINT_TEST, None, set()),
    "rustc-print-link-args-compiles": Case(
        RUSTC_TEST.replace(
            '.arg("fixture.rs")', '.args(["fixture.rs", "--print=link-args"])'
        ),
        None,
        {"NC-004"},
    ),
    "rustc-print-native-static-libs-compiles": Case(
        RUSTC_TEST.replace(
            '.arg("fixture.rs")', '.args(["fixture.rs", "--print=native-static-libs"])'
        ),
        None,
        {"NC-004"},
    ),
    "rustc-print-sysroot-split-args-is-a-query": Case(
        RUSTC_TEST.replace('.arg("fixture.rs")', '.args(["--print", "sysroot"])'),
        None,
        set(),
    ),
    "a-version-argument-of-another-command-does-not-excuse-the-compile": Case(
        "use std::process::Command;\n#[test]\nfn direct() {\n"
        '    let mut other = Command::new("echo");\n'
        '    Command::new("rustc").arg("fixture.rs").status().unwrap();\n'
        '    other.arg("--version");\n}\n',
        None,
        {"NC-004"},
    ),
    "a-flag-chosen-by-a-condition-is-not-a-known-probe": Case(
        "use std::process::Command;\n#[test]\nfn chosen() {\n"
        '    Command::new("rustc")\n'
        '        .arg(if false { "--version" } else { "fixture.rs" })\n'
        "        .status()\n        .unwrap();\n}\n",
        None,
        {"NC-004"},
    ),
    "a-probe-flag-after-another-statement-in-a-block-is-not-proof": Case(
        "use std::process::Command;\n#[test]\nfn maybe() {\n"
        '    let mut cmd = Command::new("rustc");\n'
        "    if query_only {\n"
        '        cmd.env("RUST_LOG", "info");\n'
        '        cmd.arg("--print=cfg");\n'
        "    }\n"
        '    cmd.arg("fixture.rs");\n'
        "    cmd.status().unwrap();\n}\n",
        None,
        {"NC-004"},
    ),
    "a-conditionally-added-probe-flag-is-not-proof": Case(
        "use std::process::Command;\n#[test]\nfn maybe() {\n"
        '    let mut cmd = Command::new("rustc");\n'
        '    if query_only { cmd.arg("--print=cfg"); }\n'
        '    cmd.arg("fixture.rs");\n'
        "    cmd.status().unwrap();\n}\n",
        None,
        {"NC-004"},
    ),
    "a-launch-inside-control-flow-ends-the-arguments": Case(
        "use std::process::Command;\n#[test]\nfn guarded() {\n"
        '    let mut cmd = Command::new("rustc");\n'
        '    cmd.arg("fixture.rs");\n'
        "    if true { cmd.status().unwrap(); }\n"
        '    cmd.arg("--version");\n}\n',
        None,
        {"NC-004"},
    ),
    "an-argument-added-after-the-launch-does-not-excuse-the-compile": Case(
        "use std::process::Command;\n#[test]\nfn reuse() {\n"
        '    let mut command = Command::new("rustc");\n'
        '    command.arg("fixture.rs");\n'
        "    command.status().unwrap();\n"
        '    command.arg("--version");\n}\n',
        None,
        {"NC-004"},
    ),
    "a-bound-command-keeps-its-own-version-argument": Case(
        "use std::process::Command;\n#[test]\nfn probe() {\n"
        '    let mut command = Command::new("rustc");\n'
        '    command.arg("--version");\n'
        "    command.status().unwrap();\n}\n",
        None,
        set(),
    ),
    "a-compile-followed-by-a-version-assertion-counts": Case(
        RUSTC_TEST.replace("}\n", '    assert_eq!(actual, "--version");\n}\n'),
        None,
        {"NC-004"},
    ),
    "a-compile-followed-by-a-version-comment-counts": Case(
        RUSTC_TEST.replace(
            "}\n", '    // Unlike "--version", this compiles a fixture.\n}\n'
        ),
        None,
        {"NC-004"},
    ),
    "rustc-version-probe-then-compile-counts": Case(
        RUSTC_VERSION_THEN_COMPILE_TEST, None, {"NC-004"}
    ),
    "cargo-metadata-does-not": Case(METADATA_TEST, None, set()),
    "helper-judged-at-repository-level": Case(
        BUILD_TEST, CLEAN.replace("binary(ui)", "binary(other)"), set(), "src/helper.rs"
    ),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_layouts_draw_the_expected_findings(tmp_path: pathlib.Path, case: Case) -> None:
    """The real policy reports each layout's findings and nothing else."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    source = case.source
    if case.path.startswith("src/"):
        source = "#[cfg(test)]\nmod tests {\n" + source + "}\n"
    put(tmp_path, case.path, source)
    if case.config is not None:
        put(tmp_path, ".config/nextest.toml", case.config)
    assert ids(tmp_path) == case.expected


def test_no_spawner_needs_no_configuration(tmp_path: pathlib.Path) -> None:
    """A repository whose tests start no compiler is compliant."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/plain.rs", "#[test]\nfn adds() { assert_eq!(1 + 1, 2); }\n")
    assert ids(tmp_path) == set()


def test_a_spawn_outside_test_code_is_not_counted(tmp_path: pathlib.Path) -> None:
    """A build script that runs cargo is not a test."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "build.rs", BUILD_TEST)
    put(tmp_path, "src/lib.rs", BUILD_TEST.replace("#[test]", ""))
    assert ids(tmp_path) == set()


def test_a_python_test_is_left_to_its_own_runner(tmp_path: pathlib.Path) -> None:
    """Pytest bounds a Python test; nextest configuration is not demanded for it."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/test_build.py", 'subprocess.run(["cargo", "build"])\n')
    assert ids(tmp_path) == set()


def test_an_unreadable_configuration_is_indeterminate(tmp_path: pathlib.Path) -> None:
    """A configuration that is not TOML is a fact, never a pass."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", BUILD_TEST)
    put(tmp_path, ".config/nextest.toml", "[profile\nbroken")
    assert runner.run_rule(RULE_ID, tmp_path).verdict == "indeterminate"


def test_the_envelope_records_what_the_configuration_provides(
    tmp_path: pathlib.Path,
) -> None:
    """The facts name the serial groups, the overrides and both timeouts."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", BUILD_TEST)
    put(tmp_path, ".config/nextest.toml", CLEAN)
    envelope = build_nested_cargo_nextest_envelope(tmp_path)
    assert envelope["nextest"] == {
        "state": "present",
        "error": None,
        "serial_groups": ["cargo-spawning"],
        "grouped_override": True,
        "slow_timeout": True,
        "global_timeout": True,
    }
    (spawner,) = envelope["spawners"]
    assert (spawner["path"], spawner["kind"], spawner["binary"]) == (
        "tests/ui.rs",
        "cargo",
        "ui",
    )
    assert spawner["named"] is True


def test_a_slow_timeout_in_an_override_counts(tmp_path: pathlib.Path) -> None:
    """Netsuke sets slow-timeout on overrides, not on the profile."""
    config = NO_SLOW + (
        '[[profile.default.overrides]]\nfilter = "binary(ui)"\n'
        'slow-timeout = { period = "60s", terminate-after = 15 }\n'
    )
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", BUILD_TEST)
    put(tmp_path, ".config/nextest.toml", config)
    assert ids(tmp_path) == set()


def test_a_global_timeout_in_another_profile_counts(tmp_path: pathlib.Path) -> None:
    """Netsuke sets global-timeout in profile.ci only."""
    config = NO_GLOBAL + '[profile.ci]\nglobal-timeout = "16m"\n'
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, "tests/ui.rs", BUILD_TEST)
    put(tmp_path, ".config/nextest.toml", config)
    assert ids(tmp_path) == set()


def test_a_finding_is_reported_but_does_not_block(tmp_path: pathlib.Path) -> None:
    """The package ships at warning, so the estate can be surveyed first."""
    unbounded_checkout(tmp_path)
    result = runner.run_rule(RULE_ID, tmp_path)
    assert {f.severity for f in result.findings} == {"warning"}
    assert result.verdict == "noncompliant"
    assert result.exit_code == 0
    assert result.blocking is False


def test_the_severity_parameter_restores_blocking(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Promotion is a parameter change, not a policy edit."""
    unbounded_checkout(tmp_path)
    result = result_with(monkeypatch, tmp_path, {"severity": "error", "exemptions": []})
    assert {f.severity for f in result.findings} == {"error"}
    assert result.exit_code == 1


def test_a_complete_exemption_takes_the_spawner_out(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Repository, source, rationale and review trigger suppress both checks."""
    unbounded_checkout(tmp_path)
    result = result_with(monkeypatch, tmp_path, {"exemptions": [exemption()]})
    assert not result.findings


@pytest.mark.parametrize(
    "blank", [{"rationale": " "}, {"review_trigger": ""}], ids=["rationale", "trigger"]
)
def test_an_exemption_without_a_reviewed_record_suppresses_nothing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, blank: dict[str, str]
) -> None:
    """A blank rationale or review trigger is not a record."""
    unbounded_checkout(tmp_path)
    result = result_with(monkeypatch, tmp_path, {"exemptions": [exemption(**blank)]})
    assert {f.rule_id for f in result.findings} == {"NC-004"}


def test_an_exemption_does_not_travel_to_another_repository(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same source under another repository's name is audited."""
    unbounded_checkout(tmp_path)
    result = result_with(
        monkeypatch, tmp_path, {"exemptions": [exemption(repository="leynos/other")]}
    )
    assert {f.rule_id for f in result.findings} == {"NC-004"}


@pytest.mark.parametrize("key", ["severity", "exemptions"])
def test_the_manifest_declares_each_parameter_default(key: str) -> None:
    """A parameter the schema declares must have a default, or it is inert."""
    defaults = packages.rule_parameters(packages.rule_package_dir(RULE_ID))
    assert key in defaults


def _checkout_at(tmp_path: pathlib.Path, name: str, path: str, source: str) -> set[str]:
    """Return the rule ids reported for *path* in *name*'s repository."""
    root = tmp_path / name
    pygit2.init_repository(str(root)).remotes.create(
        "origin", f"https://github.com/leynos/{name}.git"
    )
    put(root, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(root, path, source)
    return ids(root)


@pytest.mark.parametrize(
    "path",
    [
        "tests/kani_cfg_ui_tests.rs",
        "tests/ninja_gen_escape_ui_tests.rs",
        "tests/packaging_smoke_tests.rs",
    ],
)
def test_the_shipped_exemptions_apply_to_netsuke_only(
    tmp_path: pathlib.Path, path: str
) -> None:
    """Netsuke's single-file compile tests are exempt by default, but only at home."""
    assert _checkout_at(tmp_path, "netsuke", path, RUSTC_TEST) == set()
    assert _checkout_at(tmp_path, "other", path, RUSTC_TEST) == {"NC-004"}


def test_the_shared_actions_toy_app_is_exempt_at_home_only(
    tmp_path: pathlib.Path,
) -> None:
    """The fixture crate's own build test is exempt by default, but only there."""
    path = "rust-toy-app/tests/manpage_generation.rs"
    assert _checkout_at(tmp_path, "shared-actions", path, BUILD_TEST) == set()
    assert _checkout_at(tmp_path, "other", path, BUILD_TEST) == {"NC-004"}


MIXED_TEST = (
    "use std::process::Command;\n"
    "pub fn build() {\n"
    '    Command::new("cargo").arg("build").status().unwrap();\n'
    "}\n"
    "#[cfg(test)]\nmod tests {\n    use super::*;\n"
    "    #[test]\n    fn metadata() {\n"
    '        Command::new("cargo").arg("metadata").output().unwrap();\n'
    "    }\n}\n"
)


TWO_COMMANDS_TEST = (
    "use std::process::Command;\n"
    "#[test]\nfn reads() {\n"
    '    Command::new("cargo").args(["metadata"]).output().unwrap();\n'
    '    Command::new("git").args(["build"]).output().unwrap();\n}\n'
)


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("src/lib.rs", MIXED_TEST),
        ("tests/reads.rs", TWO_COMMANDS_TEST),
    ],
    ids=["production-build-beside-test-metadata", "build-argument-of-another-command"],
)
def test_a_compiling_argument_elsewhere_does_not_make_metadata_a_spawner(
    tmp_path: pathlib.Path, path: str, source: str
) -> None:
    """The compiling argument must belong to the same command as the cargo spawn."""
    put(tmp_path, "Cargo.toml", '[package]\nname = "x"\nversion = "0.1.0"\n')
    put(tmp_path, path, source)
    assert ids(tmp_path) == set()
