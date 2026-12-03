"""Audit why tests spend a real compile, through the real policy and reader.

Each case is a small synthetic checkout. The harness-only case reproduces the
shape of the test leynos/rstest-bdd#989 deleted: a function that writes a
scratch crate into a temporary directory, builds it with `cargo`, and feeds the
result to the repository's own counter and writer.
"""

from __future__ import annotations

import typing as typ

import pygit2
import pytest

from concordat.rules import packages, runner

if typ.TYPE_CHECKING:
    import pathlib

RULE_ID = "nested-cargo-test-builds"
DECLARATIONS = ".concordat-nested-builds.toml"

CARGO_TOML = '[package]\nname = "example"\nversion = "0.1.0"\nedition = "2021"\n'

PLUGIN_TEST = """\
#[test]
fn builds_the_plugin() {
    std::process::Command::new("cargo")
        .arg("build")
        .status()
        .unwrap();
}
"""

HARNESS_TEST = """\
#[test]
fn a_real_build_is_counted() {
    let scratch = tempfile::tempdir().unwrap();
    let manifest = scratch.path().join("Cargo.toml");
    std::fs::write(manifest, "[package]\\nname = \\"c\\"").unwrap();
    let output = std::process::Command::new(env!("CARGO"))
        .arg("build")
        .current_dir(scratch.path())
        .output()
        .unwrap();
    let compiled = nested_cargo::count_compiling(&output.stderr);
    assert!(compiled >= 1);
}
"""

TRYBUILD_TEST = """\
#[test]
fn ui() {
    let t = trybuild::TestCases::new();
    t.compile_fail("tests/ui/*.rs");
}
"""

UNREADABLE_TEST = """\
#[test]
fn runs_a_tool() {
    std::process::Command::new("cargo").arg(subcommand()).status().unwrap();
}
"""

RUSTC_TEST = """\
#[test]
fn compiles_a_snippet() {
    std::process::Command::new("rustc").arg("snippet.rs").status().unwrap();
}
"""

SHELL_TEST = """\
#[test]
fn runs_a_script() {
    std::process::Command::new("sh").args(["-c", "cargo build"]).status().unwrap();
}
"""

ONE_LINE_TEST = """\
pub fn builds() { std::process::Command::new("cargo").arg("build").status().unwrap(); }
"""

COMMENT_ONLY_TEST = """\
#[test]
fn a_test_that_mentions_the_harness() {
    // Cargo.toml would live in a tempdir, and write it, but this only reads one.
    let compiled = nested_cargo::count_compiling(b"");
    std::process::Command::new("cargo").arg("build").status().unwrap();
    assert_eq!(compiled, 0);
}
"""

IMPORT_ONLY_TEST = """\
use cargo_metadata::MetadataCommand;

#[test]
fn reads_the_graph() {
    let _ = MetadataCommand::new().exec().unwrap();
}
"""

RUSTDOC_SHELL_TEST = """\
#[test]
fn documents_through_a_shell() {
    std::process::Command::new("sh")
        .args(["-c", "rustdoc src/lib.rs"])
        .status()
        .unwrap();
}
"""

READ_ONLY_TEST = """\
#[test]
fn reads_a_manifest_and_writes_a_log() {
    let scratch = tempfile::tempdir().unwrap();
    let text = std::fs::read_to_string(scratch.path().join("Cargo.toml")).unwrap();
    std::fs::write(scratch.path().join("log.txt"), text).unwrap();
    std::process::Command::new("cargo").current_dir(scratch.path()).arg("build").status().unwrap();
    let _ = nested_cargo::count_compiling(b"");
}
"""

CONTENT_ONLY_TEST = """\
#[test]
fn logs_a_name_and_builds_another_crate() {
    let scratch = tempfile::tempdir().unwrap();
    std::fs::write(scratch.path().join("log.txt"), "Cargo.toml").unwrap();
    std::process::Command::new("cargo").current_dir("elsewhere").arg("build").status().unwrap();
    let _ = nested_cargo::count_compiling(b"");
}
"""

SUPPORT_USER_ONE = "mod support;\n"

LOCAL_IMPORT_TEST = """\
#[test]
fn only_imports() {
    use cargo_metadata::MetadataCommand;
}
"""

TWO_DIRECTORIES_TEST = """\
#[test]
fn writes_one_crate_and_builds_another() {
    let first = tempfile::tempdir().unwrap();
    let second = tempfile::tempdir().unwrap();
    std::fs::write(first.path().join("Cargo.toml"), "[package]").unwrap();
    std::process::Command::new("cargo").current_dir(second.path()).arg("build").status().unwrap();
    let _ = nested_cargo::count_compiling(b"");
}
"""

GROUPED_IMPORT_TEST = """\
#[test]
fn only_imports() {
    use cargo_metadata::{MetadataCommand};
}
"""

ALIASED_METADATA_TEST = """\
#[test]
fn queries_through_an_alias() {
    use cargo_metadata::MetadataCommand as Metadata;
    Metadata::new().exec().unwrap();
}
"""

OTHER_RUNNER_TEST = """\
#[test]
fn imports_an_alias() {
    use cargo_metadata::MetadataCommand as Runner;
}

#[test]
fn uses_an_unrelated_runner() {
    let _ = Runner::new();
}
"""

PROBE_TEST = """\
#[test]
fn reports_a_version() {
    std::process::Command::new("cargo").arg("--version").status().unwrap();
}
"""

METADATA_TEST = """\
#[test]
fn reads_the_graph() {
    let _ = cargo_metadata::MetadataCommand::new().exec().unwrap();
}
"""

MAKEFILE = """\
test: prepare-nested
\tcargo nextest run

prepare-nested:
\tcargo test --no-run
"""

SETUP_SCRIPT = """\
[scripts.setup.prepare]
command = "make prepare-nested"

[[profile.default.scripts]]
filter = "all()"
setup = "prepare"
"""


def put(root: pathlib.Path, relative: str, text: str) -> None:
    """Write one file, creating its directory."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def checkout(root: pathlib.Path, files: dict[str, str] | None = None) -> pathlib.Path:
    """Create a repository at *root* holding a manifest and the named sources.

    Returns
    -------
    pathlib.Path
        *root*, with `origin` set to a `leynos/example` remote.
    """
    repository = pygit2.init_repository(str(root))
    repository.remotes.create("origin", "https://github.com/leynos/example.git")
    put(root, "Cargo.toml", CARGO_TOML)
    put(root, "src/lib.rs", "")
    for relative, text in (files or {}).items():
        put(root, relative, text)
    return root


def entry(path: str, covered_by: str, subject: str = "product-cli") -> str:
    """Return a declaration body for *path*, with no function."""
    return f'path = "{path}"\nsubject = "{subject}"\ncovered_by = "{covered_by}"'


def declare(root: pathlib.Path, *entries: str) -> None:
    """Write the declaration file from *entries*, one `[[builder]]` body each."""
    put(root, DECLARATIONS, "".join(f"[[builder]]\n{entry}\n" for entry in entries))


def profile(root: pathlib.Path) -> set[tuple[str, str]]:
    """Return the `(rule id, path)` pairs the policy reports for *root*."""
    return {(f.rule_id, f.path) for f in runner.run_rule(RULE_ID, root).findings}


def test_the_package_resolves_to_the_test_builds_envelope(
    tmp_path: pathlib.Path,
) -> None:
    """The builder mapping and the manifest declaration must agree."""
    envelope = packages.default_envelope_builder(RULE_ID, tmp_path)
    assert envelope["kind"] == "policy-input/nested-cargo-test-builds"


def test_an_undeclared_spawn_is_nc011(tmp_path: pathlib.Path) -> None:
    """A real compile with no declaration is reported at its file."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST})
    assert profile(root) == {("NC-011", "tests/cli.rs")}


def test_a_declared_spawn_with_a_resolved_make_warm_up_is_clean(
    tmp_path: pathlib.Path,
) -> None:
    """A declaration by file and function, warmed by a prerequisite of `test`."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST, "Makefile": MAKEFILE})
    declare(
        root,
        'path = "tests/cli.rs"\nfunction = "builds_the_plugin"\n'
        'subject = "product-cli"\ncovered_by = "make:prepare-nested"',
    )
    assert profile(root) == set()


def test_the_enrolment_file_does_not_hide_the_declaration_file(
    tmp_path: pathlib.Path,
) -> None:
    """`.concordat` is a file when enrolled; the declarations sit beside it."""
    root = checkout(
        tmp_path,
        {
            "tests/cli.rs": PLUGIN_TEST,
            "Makefile": MAKEFILE,
            ".concordat": "%YAML 1.2\n---\nenrolled: true\n",
        },
    )
    declare(
        root,
        'path = "tests/cli.rs"\nfunction = "builds_the_plugin"\n'
        'subject = "product-cli"\ncovered_by = "make:prepare-nested"',
    )
    assert profile(root) == set()


def test_a_declaration_without_a_function_covers_the_file(
    tmp_path: pathlib.Path,
) -> None:
    """Omitting the function declares every builder in the file."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST, "Makefile": MAKEFILE})
    declare(
        root,
        'path = "tests/cli.rs"\nsubject = "product-cli"\n'
        'covered_by = "make:prepare-nested"',
    )
    assert profile(root) == set()


def test_a_nextest_setup_script_covers_a_declared_builder(
    tmp_path: pathlib.Path,
) -> None:
    """The `nextest-setup` form resolves when a setup rule selects the binary."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST})
    put(root, ".config/nextest.toml", SETUP_SCRIPT)
    declare(
        root,
        entry("tests/cli.rs", "nextest-setup"),
    )
    assert profile(root) == set()


CAPPED_SETUP = """\
[scripts.setup.warm]
command = "cargo test --test cli"
slow-timeout = { period = "1800s", terminate-after = 1 }

[[profile.default.scripts]]
filter = "binary(=cli)"
setup = "warm"
"""


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        pytest.param(CAPPED_SETUP, {("NC-014", "tests/cli.rs")}, id="terminate-after"),
        pytest.param(
            CAPPED_SETUP.replace(
                'command = "cargo test --test cli"\n'
                'slow-timeout = { period = "1800s", terminate-after = 1 }',
                'command = "timeout 1800 cargo test --test cli"',
            ),
            {("NC-014", "tests/cli.rs")},
            id="a-timeout-command",
        ),
        pytest.param(
            CAPPED_SETUP.replace(
                'command = "cargo test --test cli"\n'
                'slow-timeout = { period = "1800s", terminate-after = 1 }',
                'command = ["sh", "-c", "timeout 1800 cargo test --test cli"]',
            ),
            {("NC-014", "tests/cli.rs")},
            id="a-timeout-inside-a-shell-wrapper",
        ),
        pytest.param(
            CAPPED_SETUP.replace(
                'command = "cargo test --test cli"\n'
                'slow-timeout = { period = "1800s", terminate-after = 1 }',
                'command = { command-line = "env timeout 1800 cargo test" }',
            ),
            {("NC-014", "tests/cli.rs")},
            id="a-timeout-in-the-command-line-table",
        ),
        pytest.param(
            CAPPED_SETUP.replace(
                'slow-timeout = { period = "1800s", terminate-after = 1 }\n', ""
            ).replace("cargo test --test cli", "make prepare-nested-builds"),
            set(),
            id="a-delegating-script-with-no-kill-timer",
        ),
        pytest.param(
            CAPPED_SETUP.replace(
                'command = "cargo test --test cli"\n'
                'slow-timeout = { period = "1800s", terminate-after = 1 }',
                'command = "cargo test --test cli -- --skip timeout 5"',
            ),
            set(),
            id="a-word-timeout-that-is-an-argument",
        ),
        pytest.param(
            CAPPED_SETUP.replace(", terminate-after = 1", ""),
            set(),
            id="a-slow-timeout-that-only-warns",
        ),
    ],
)
def test_a_warm_up_script_under_a_kill_timer_is_nc014(
    tmp_path: pathlib.Path, setup: str, expected: set[tuple[str, str]]
) -> None:
    """A setup script that nextest can kill cannot be the declared warm-up."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST})
    put(root, ".config/nextest.toml", setup)
    declare(root, entry("tests/cli.rs", "nextest-setup"))
    assert profile(root) == expected


def test_nextest_setup_without_a_script_is_nc013(tmp_path: pathlib.Path) -> None:
    """Declaring a setup script that the repository does not have is NC-013."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST})
    declare(
        root,
        entry("tests/cli.rs", "nextest-setup"),
    )
    assert profile(root) == {("NC-013", "tests/cli.rs")}


def test_a_named_preparation_test_resolves(tmp_path: pathlib.Path) -> None:
    """The `test:<name>` form resolves to a function the checkout defines."""
    root = checkout(
        tmp_path,
        {
            "tests/cli.rs": PLUGIN_TEST,
            "tests/prepare.rs": "#[test]\nfn nested_fixture_preparation() {}\n",
        },
    )
    declare(
        root,
        'path = "tests/cli.rs"\nsubject = "product-cli"\n'
        'covered_by = "test:nested_fixture_preparation"',
    )
    assert profile(root) == set()


def test_an_unknown_warm_up_form_is_indeterminate(tmp_path: pathlib.Path) -> None:
    """A warm-up the reader has no form for is EN-001, not a pass or a finding."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST})
    declare(
        root,
        entry("tests/cli.rs", "somehow"),
    )
    assert profile(root) == {("EN-001", "tests/cli.rs")}


def test_a_harness_test_that_builds_a_scratch_crate_is_nc012(
    tmp_path: pathlib.Path,
) -> None:
    """The deleted rstest-bdd test's shape is reported although it is declared."""
    root = checkout(tmp_path, {"tests/report.rs": HARNESS_TEST, "Makefile": MAKEFILE})
    declare(
        root,
        'path = "tests/report.rs"\nsubject = "cargo-behaviour"\n'
        'covered_by = "make:prepare-nested"',
    )
    assert profile(root) == {("NC-012", "tests/report.rs")}


def test_a_declaration_of_a_prohibited_subject_is_nc012(
    tmp_path: pathlib.Path,
) -> None:
    """Declaring the infrastructure as the subject is itself the finding."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST, "Makefile": MAKEFILE})
    declare(
        root,
        'path = "tests/cli.rs"\nsubject = "compile-counter"\n'
        'covered_by = "make:prepare-nested"',
    )
    assert profile(root) == {("NC-012", "tests/cli.rs")}


def test_a_trybuild_suite_is_declared_by_file(tmp_path: pathlib.Path) -> None:
    """A trybuild suite has no function: the declaration names the file."""
    root = checkout(tmp_path, {"tests/ui.rs": TRYBUILD_TEST, "Makefile": MAKEFILE})
    assert profile(root) == {("NC-011", "tests/ui.rs")}
    declare(
        root,
        'path = "tests/ui.rs"\nsubject = "compiler-diagnostics"\n'
        'covered_by = "make:prepare-nested"',
    )
    assert profile(root) == set()


def test_a_metadata_query_in_a_test_file_is_inventoried(
    tmp_path: pathlib.Path,
) -> None:
    """`cargo_metadata::MetadataCommand` takes the package-cache lock too."""
    root = checkout(tmp_path, {"tests/graph.rs": METADATA_TEST})
    assert profile(root) == {("NC-011", "tests/graph.rs")}


def test_an_unreadable_spawn_is_indeterminate(tmp_path: pathlib.Path) -> None:
    """A program the reader cannot see is neither accepted nor accused."""
    root = checkout(tmp_path, {"tests/shell.rs": UNREADABLE_TEST})
    assert profile(root) == {("EN-001", "tests/shell.rs")}


def test_a_version_probe_is_not_inventoried(tmp_path: pathlib.Path) -> None:
    """`cargo --version` compiles nothing, so it needs no declaration."""
    root = checkout(tmp_path, {"tests/probe.rs": PROBE_TEST})
    assert profile(root) == set()


def test_a_stale_declaration_is_nc011(tmp_path: pathlib.Path) -> None:
    """A declaration with no builder behind it is reported at its file."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST})
    declare(
        root,
        entry("tests/gone.rs", "nextest-setup"),
        entry("tests/cli.rs", "nextest-setup"),
    )
    assert ("NC-011", "tests/gone.rs") in profile(root)


def test_a_declaration_file_that_does_not_parse_is_indeterminate(
    tmp_path: pathlib.Path,
) -> None:
    """A broken declaration file never reads as a repository with no builders."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST})
    put(root, DECLARATIONS, "[[builder\n")
    assert ("EN-001", "") in profile(root)


def test_a_repository_without_rust_has_nothing_to_judge(
    tmp_path: pathlib.Path,
) -> None:
    """No manifest and no Rust source means no fact and no finding."""
    repository = pygit2.init_repository(str(tmp_path))
    repository.remotes.create("origin", "https://github.com/leynos/example.git")
    put(tmp_path, "README.md", "hello\n")
    assert profile(tmp_path) == set()


def test_a_direct_rustc_spawn_is_inventoried(tmp_path: pathlib.Path) -> None:
    """`rustc` compiles whether or not the test sets a Cargo target."""
    root = checkout(tmp_path, {"tests/snippet.rs": RUSTC_TEST})
    assert profile(root) == {("NC-011", "tests/snippet.rs")}


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        pytest.param('.args(["-vV"])', set(), id="verbose-version"),
        pytest.param('.arg("--version")', set(), id="version"),
        pytest.param('.arg("-V")', set(), id="short-version"),
        pytest.param('.args(["--print", "host-tuple"])', set(), id="print-host"),
        pytest.param('.arg("--print=cfg")', set(), id="print-equals"),
        pytest.param(
            '.args(["--print", "cfg", "snippet.rs"])',
            {("NC-011", "tests/probe.rs")},
            id="print-with-a-source-file",
        ),
        pytest.param(
            '.args(["--version", "snippet.rs"])',
            {("NC-011", "tests/probe.rs")},
            id="version-with-a-source-file",
        ),
        pytest.param(
            '.arg("--print")', {("NC-011", "tests/probe.rs")}, id="print-without-value"
        ),
        pytest.param(
            '.args(["-vV", flag()])', {("EN-001", "tests/probe.rs")}, id="unreadable"
        ),
    ],
)
def test_a_compiler_version_probe_is_not_a_compile(
    tmp_path: pathlib.Path, arguments: str, expected: set[tuple[str, str]]
) -> None:
    """`rustc -vV` and `--print` read the toolchain; any source file compiles."""
    text = RUSTC_TEST.replace('.arg("snippet.rs")', arguments)
    root = checkout(tmp_path, {"tests/probe.rs": text})
    assert profile(root) == expected


def test_a_shell_that_may_run_cargo_is_indeterminate(tmp_path: pathlib.Path) -> None:
    """`sh -c "cargo build"` hides what it builds, so it is EN-001."""
    root = checkout(tmp_path, {"tests/script.rs": SHELL_TEST})
    assert profile(root) == {("EN-001", "tests/script.rs")}


HANDED_SHELL = """\
#[test]
fn runs_a_script() {{
    let mut cmd = std::process::Command::new({program});
    cmd.args(["-c", {script}]);
    run_bounded(&mut cmd);
}}
"""


@pytest.mark.parametrize(
    ("program", "script", "expected"),
    [
        pytest.param(
            '"sh"',
            '"echo hi; exit 3"',
            set(),
            id="a-literal-script-without-a-compiler",
        ),
        pytest.param(
            '"sh"',
            '"cargo build"',
            {("EN-001", "tests/script.rs")},
            id="a-script-naming-cargo",
        ),
        pytest.param(
            '"sh"',
            '"$1 build"',
            {("EN-001", "tests/script.rs")},
            id="a-script-that-expands",
        ),
        pytest.param(
            '"sh"',
            "\"c''argo build\"",
            {("EN-001", "tests/script.rs")},
            id="a-script-spelling-cargo-through-quotes",
        ),
        pytest.param(
            '"pwsh"',
            '"echo hi;"',
            {("EN-001", "tests/script.rs")},
            id="powershell-takes-later-words-as-command-text",
        ),
        pytest.param(
            '"sh"',
            "script",
            {("EN-001", "tests/script.rs")},
            id="a-script-from-a-variable",
        ),
    ],
)
def test_a_shell_handed_to_a_helper_is_read_by_its_literal_script(
    tmp_path: pathlib.Path,
    program: str,
    script: str,
    expected: set[tuple[str, str]],
) -> None:
    """A POSIX `sh -c` with a literal script naming no compiler is not a spawn."""
    source = HANDED_SHELL.format(program=program, script=script)
    root = checkout(tmp_path, {"tests/script.rs": source})
    assert profile(root) == expected


SCRIPT_FILE_SHELL = """\
#[test]
fn runs_a_script_file() {
    let mut cmd = std::process::Command::new("sh");
    cmd.args(["build.sh", "-c", "echo hi"]);
    run_bounded(&mut cmd);
}
"""


def test_a_script_file_before_the_c_flag_is_not_a_literal_script(
    tmp_path: pathlib.Path,
) -> None:
    """`sh build.sh -c ...` runs the file; the `-c` is the file's argument."""
    root = checkout(tmp_path, {"tests/script.rs": SCRIPT_FILE_SHELL})
    assert profile(root) == {("EN-001", "tests/script.rs")}


def test_a_declaration_does_not_make_an_unreadable_spawn_readable(
    tmp_path: pathlib.Path,
) -> None:
    """A declared builder with an unreadable spawn is still indeterminate."""
    root = checkout(tmp_path, {"tests/script.rs": SHELL_TEST})
    declare(
        root,
        entry("tests/script.rs", "nextest-setup"),
    )
    put(root, ".config/nextest.toml", SETUP_SCRIPT)
    assert ("EN-001", "tests/script.rs") in profile(root)


def test_a_one_line_function_is_named_by_its_spawn(tmp_path: pathlib.Path) -> None:
    """The function is found from the spawn, not from the start of its line."""
    root = checkout(tmp_path, {"tests/support.rs": ONE_LINE_TEST, "Makefile": MAKEFILE})
    declare(
        root,
        'path = "tests/support.rs"\nfunction = "builds"\nsubject = "product-cli"\n'
        'covered_by = "make:prepare-nested"',
    )
    assert profile(root) == set()


def test_a_manifest_name_in_a_comment_is_not_a_scratch_crate(
    tmp_path: pathlib.Path,
) -> None:
    """NC-012 needs a real write of a manifest, not a mention of one."""
    root = checkout(tmp_path, {"tests/mention.rs": COMMENT_ONLY_TEST})
    assert profile(root) == {("NC-011", "tests/mention.rs")}


def test_a_metadata_import_outside_a_function_is_not_a_builder(
    tmp_path: pathlib.Path,
) -> None:
    """Only the function that uses `MetadataCommand` is declared."""
    root = checkout(tmp_path, {"tests/graph.rs": IMPORT_ONLY_TEST})
    declare(
        root,
        'path = "tests/graph.rs"\nfunction = "reads_the_graph"\n'
        'subject = "dependency-graph"\ncovered_by = "nextest-setup"',
    )
    put(root, ".config/nextest.toml", SETUP_SCRIPT)
    assert profile(root) == set()


def test_a_variable_prerequisite_leaves_an_unfound_goal_unreadable(
    tmp_path: pathlib.Path,
) -> None:
    """A prerequisite the reader cannot expand may be the declared goal."""
    opaque = "test: $(PREPARE)\n\tcargo nextest run\n"
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST, "Makefile": opaque})
    declare(
        root,
        entry("tests/cli.rs", "make:warm"),
    )
    assert profile(root) == {("EN-001", "tests/cli.rs")}


def test_a_package_selector_covers_a_test_binary_of_that_package(
    tmp_path: pathlib.Path,
) -> None:
    """The owning package is passed to nextest's `package(..)` selector."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST})
    put(
        root,
        ".config/nextest.toml",
        SETUP_SCRIPT.replace('filter = "all()"', 'filter = "package(=example)"'),
    )
    declare(
        root,
        entry("tests/cli.rs", "nextest-setup"),
    )
    assert profile(root) == set()


def test_a_shell_wrapped_rustdoc_is_indeterminate(tmp_path: pathlib.Path) -> None:
    """`sh -c "rustdoc ..."` hides a compile as `sh -c "rustc ..."` does."""
    root = checkout(tmp_path, {"tests/doc.rs": RUSTDOC_SHELL_TEST})
    assert profile(root) == {("EN-001", "tests/doc.rs")}


def test_a_test_target_name_selects_the_binary_not_the_file_name(
    tmp_path: pathlib.Path,
) -> None:
    """A `[[test]]` table renames the binary, and nextest selects that name."""
    manifest = CARGO_TOML + '\n[[test]]\nname = "current"\npath = "tests/old.rs"\n'
    setup = SETUP_SCRIPT.replace("all()", "binary(=current)")
    root = checkout(tmp_path, {"tests/old.rs": PLUGIN_TEST})
    put(root, "Cargo.toml", manifest)
    put(root, ".config/nextest.toml", setup)
    declare(root, entry("tests/old.rs", "nextest-setup"))
    assert profile(root) == set()
    put(root, ".config/nextest.toml", SETUP_SCRIPT.replace("all()", "binary(=old)"))
    assert profile(root) == {("NC-013", "tests/old.rs")}


def test_a_function_that_reads_a_manifest_is_not_a_scratch_crate(
    tmp_path: pathlib.Path,
) -> None:
    """NC-012 needs the manifest itself written, not an unrelated write."""
    root = checkout(tmp_path, {"tests/read.rs": READ_ONLY_TEST})
    assert profile(root) == {("NC-011", "tests/read.rs")}


def test_a_manifest_name_in_the_content_of_a_write_is_not_a_scratch_crate(
    tmp_path: pathlib.Path,
) -> None:
    """The write's destination must be the manifest, not its text."""
    root = checkout(tmp_path, {"tests/content.rs": CONTENT_ONLY_TEST})
    assert profile(root) == {("NC-011", "tests/content.rs")}


def test_a_shared_support_file_needs_every_owning_binary_covered(
    tmp_path: pathlib.Path,
) -> None:
    """A builder in a module two binaries include is covered only if both are."""
    root = checkout(
        tmp_path,
        {
            "tests/cli.rs": SUPPORT_USER_ONE,
            "tests/other.rs": SUPPORT_USER_ONE,
            "tests/support/mod.rs": PLUGIN_TEST,
        },
    )
    put(root, ".config/nextest.toml", SETUP_SCRIPT.replace("all()", "binary(=cli)"))
    declare(root, entry("tests/support/mod.rs", "nextest-setup"))
    assert ("NC-013", "tests/support/mod.rs") in profile(root)
    put(
        root,
        ".config/nextest.toml",
        SETUP_SCRIPT.replace("all()", "binary(=cli) | binary(=other)"),
    )
    assert profile(root) == set()


def test_a_function_local_metadata_import_is_not_a_builder(
    tmp_path: pathlib.Path,
) -> None:
    """A `use` of `MetadataCommand` inside a function owns no query."""
    root = checkout(tmp_path, {"tests/graph.rs": LOCAL_IMPORT_TEST})
    assert profile(root) == set()


def test_a_compiler_named_by_path_is_inventoried(tmp_path: pathlib.Path) -> None:
    """`/opt/rust/bin/rustc` is still `rustc`."""
    text = RUSTC_TEST.replace('"rustc"', '"/opt/rust/bin/rustc"')
    root = checkout(tmp_path, {"tests/snippet.rs": text})
    assert profile(root) == {("NC-011", "tests/snippet.rs")}


def test_a_manifest_and_a_build_in_different_directories_is_not_a_scratch_crate(
    tmp_path: pathlib.Path,
) -> None:
    """The written manifest and the build must share one temporary root."""
    root = checkout(tmp_path, {"tests/two.rs": TWO_DIRECTORIES_TEST})
    assert profile(root) == {("NC-011", "tests/two.rs")}


def test_a_grouped_metadata_import_is_not_a_builder(tmp_path: pathlib.Path) -> None:
    """`use cargo_metadata::{MetadataCommand};` owns no query either."""
    root = checkout(tmp_path, {"tests/graph.rs": GROUPED_IMPORT_TEST})
    assert profile(root) == set()


WARM = "warmup:\n\ttrue\n"
NONE = set[tuple[str, str]]()
NC013 = {("NC-013", "tests/cli.rs")}
UNREADABLE = {("EN-001", "tests/cli.rs")}
TEST_RUN = "\ttrue\n\nrun:\n\tcargo nextest run\n\n"


def _estate_warm_up(preamble: str, test_run: str) -> str:
    """Return the estate's warm-up shape, with *test_run* as its second build."""
    flags = 'RUSTFLAGS="$${RUSTFLAGS:+$$RUSTFLAGS }$(RUST_FLAGS)"'
    return (
        f"{preamble}RUST_FLAGS ?= -D warnings\nWARM_FLAGS ?=\n.PHONY: warmup test\n"
        "warmup:\n\t$(CARGO) fetch --locked\n"
        f"\t{flags} $(CARGO) test --no-run --all-targets $(WARM_FLAGS)\n"
        f"\t{flags} $(CARGO) test {test_run} $(WARM_FLAGS)\n\n"
        "test: warmup\n\t$(CARGO) nextest run\n"
    )


ORDERING_CASES = [
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli"),
        NONE,
        id="an-estate-warm-up-that-runs-the-builders-own-test-binary",
    ),
    pytest.param(
        _estate_warm_up("", "--test cli"),
        NONE,
        id="an-estate-warm-up-with-cargo-unassigned",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test other"),
        UNREADABLE,
        id="a-warm-up-that-runs-another-test-binary",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli --lib"),
        UNREADABLE,
        id="a-warm-up-that-also-runs-the-library-tests",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "1> --no-run"),
        UNREADABLE,
        id="a-no-run-that-is-a-redirection-target",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli; echo $$(car\\go test)"),
        UNREADABLE,
        id="a-substitution-that-hides-a-test-run",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli $(shell echo --lib)"),
        UNREADABLE,
        id="a-warm-up-whose-argument-is-a-make-function",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli | tee run.log"),
        UNREADABLE,
        id="a-warm-up-run-in-a-pipeline",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli $(FLAGS)"),
        UNREADABLE,
        id="a-warm-up-whose-argument-comes-from-the-environment",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli -p other"),
        UNREADABLE,
        id="a-warm-up-that-selects-another-package",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--no-run $(shell cargo test --lib)"),
        UNREADABLE,
        id="a-compile-only-line-with-a-make-function-that-runs-tests",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli -pother"),
        UNREADABLE,
        id="a-warm-up-with-an-attached-package-selector",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--no-run ${shell cargo test --lib}"),
        UNREADABLE,
        id="a-braced-make-function-that-runs-tests",
    ),
    pytest.param(
        _estate_warm_up("CARGO := ./tools/cargo\n", "--test cli"),
        UNREADABLE,
        id="a-warm-up-whose-cargo-is-a-wrapper-path",
    ),
    pytest.param(
        _estate_warm_up("CARGO := mycargo\n", "--test cli"),
        UNREADABLE,
        id="a-warm-up-whose-cargo-is-another-program",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli &"),
        UNREADABLE,
        id="a-warm-up-run-in-the-background",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli --workspace"),
        UNREADABLE,
        id="a-warm-up-that-widens-the-package-scope",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", "--test cli --bin=other"),
        UNREADABLE,
        id="a-warm-up-that-selects-a-binary-with-an-equals-sign",
    ),
    pytest.param(
        _estate_warm_up(
            "ifdef WIDE\nFLAGS = --lib\nelse\nFLAGS = --quiet\nendif\n",
            "--test cli $(FLAGS)",
        ),
        UNREADABLE,
        id="a-warm-up-whose-argument-variable-is-conditional",
    ),
    pytest.param(
        _estate_warm_up("FLAGS = --lib\n", "--test cli $(FLAGS)"),
        UNREADABLE,
        id="a-warm-up-whose-argument-variable-holds-a-selector",
    ),
    pytest.param(
        _estate_warm_up("FLAGS = --quiet\n", "--test cli $(FLAGS)"),
        NONE,
        id="a-warm-up-whose-argument-variable-holds-a-plain-flag",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= cargo\n", ""),
        UNREADABLE,
        id="a-warm-up-that-runs-the-whole-suite",
    ),
    pytest.param(
        _estate_warm_up("CARGO ?= $(shell command -v cargo)\n", "--test cli"),
        UNREADABLE,
        id="a-warm-up-whose-cargo-is-computed",
    ),
    pytest.param("test:\n\tcargo nextest run\n\n" + WARM, NC013, id="never-reached"),
    pytest.param(
        "test: warmup\n\tcargo nextest run\n\n" + WARM, NONE, id="prerequisite"
    ),
    pytest.param(
        "test: one\n\ttrue\n\none: warmup\n\ttrue\n\n" + WARM,
        NONE,
        id="nested-prerequisite",
    ),
    pytest.param(
        "test:\n\t$(MAKE) warmup\n\tcargo nextest run\n\n" + WARM,
        UNREADABLE,
        id="a-recipe-call-is-unproven",
    ),
    pytest.param(
        "test:\n\tcargo nextest run\n\t$(MAKE) warmup\n\n" + WARM,
        UNREADABLE,
        id="a-call-after-the-tests-is-unproven",
    ),
    pytest.param(
        "test: warmup run\n" + TEST_RUN + WARM, UNREADABLE, id="unordered-siblings"
    ),
    pytest.param(
        "test: warmup run\n\ttrue\n\nrun: warmup\n\tcargo nextest run\n\n" + WARM,
        NONE,
        id="a-sibling-that-depends-on-the-warm-up",
    ),
    pytest.param(
        "test: warmup run\n\ttrue\n\nrun: warmup run-tests\n\ttrue\n\n"
        "run-tests:\n\tcargo nextest run\n\n" + WARM,
        UNREADABLE,
        id="unordered-siblings-one-level-down",
    ),
    pytest.param(
        "test: warmup run\n\ttrue\n\nrun: warmup run-tests\n\ttrue\n\n"
        "run-tests: warmup\n\tcargo nextest run\n\n" + WARM,
        NONE,
        id="ordered-siblings-one-level-down",
    ),
    pytest.param(
        "test: warmup\ntest: run\n\ttrue\n\nrun:\n\tcargo nextest run\n\n" + WARM,
        UNREADABLE,
        id="separate-rules-for-one-target",
    ),
    pytest.param(
        "RUN := run\ntest: warmup $(RUN)\n\ttrue\n\nrun:\n\tcargo nextest run\n\n"
        + WARM,
        UNREADABLE,
        id="a-variable-prerequisite",
    ),
    pytest.param(
        "test: warmup run\n\ttrue\n\nrun:\n\t$(CARGO) nextest run\n\n" + WARM,
        UNREADABLE,
        id="a-sibling-with-a-variable-command",
    ),
    pytest.param(
        "test: warmup prep\n\ttrue\n\nprep:\n\t$(CARGO) metadata --locked\n\t"
        "$(CARGO) fetch --locked\n\t$(CARGO) build --locked\n\n" + WARM,
        NONE,
        id="a-sibling-whose-variable-command-only-resolves-or-builds",
    ),
    pytest.param(
        "test: warmup prep\n\ttrue\n\nprep:\n\t$(CARGO) build && $(CARGO) test\n\n"
        + WARM,
        UNREADABLE,
        id="a-sibling-that-builds-and-then-tests-through-the-variable",
    ),
    pytest.param(
        "test: warmup prep\n\ttrue\n\nprep:\n\t$(CARGO) build-test --locked\n\n" + WARM,
        UNREADABLE,
        id="a-sibling-running-an-external-subcommand-that-starts-with-build",
    ),
    pytest.param(
        "test: warmup prep\n\ttrue\n\nprep:\n\t$(CARGO) $(SUBCOMMAND) --locked\n\n"
        + WARM,
        UNREADABLE,
        id="a-sibling-whose-subcommand-is-a-variable",
    ),
    pytest.param(
        "test: warmup run\n\ttrue\n\nrun:\n\tcar\\go nextest run\n\n" + WARM,
        UNREADABLE,
        id="a-sibling-with-an-unreadable-line",
    ),
    pytest.param(
        "test: warmup run\n\ttrue\n\nrun:\n\t$(MAKE) noop verify\n\n"
        "noop:\n\ttrue\n\nverify:\n\tcargo nextest run\n\n" + WARM,
        UNREADABLE,
        id="a-sibling-calling-several-goals",
    ),
    pytest.param(
        "test: warmup run\n\ttrue\n\nrun:\n\tenv $(RUNNER)\n\n" + WARM,
        UNREADABLE,
        id="a-wrapped-variable-command",
    ),
    pytest.param(
        "ifeq (1,0)\ntest: warmup\nendif\ntest:\n\tcargo nextest run\n\n" + WARM,
        UNREADABLE,
        id="a-conditional-prerequisite",
    ),
    pytest.param(
        "test: warmup run\n\ttrue\n\nr%:\n\tcargo nextest run\n\n" + WARM,
        UNREADABLE,
        id="a-recipe-from-a-pattern-rule",
    ),
    pytest.param(
        "test: warmup\n\ttrue\n\nwarmup:\n\tcargo nextest run\n\tcargo build\n",
        UNREADABLE,
        id="a-warm-up-that-runs-the-tests",
    ),
    pytest.param(
        "test: warmup\n\tcargo nextest run\n\nwarmup:\n\tcargo test --no-run\n",
        NONE,
        id="a-compile-only-warm-up",
    ),
    pytest.param(
        "test: warmup\n\ttrue\n\nwarmup:\n\tcargo nextest run && cargo test --no-run\n",
        UNREADABLE,
        id="a-compile-only-marker-beside-a-test-command",
    ),
    pytest.param(
        "test: run\n\ttrue\n\nrun: warmup\n\tcargo nextest run\n\n"
        "warmup:\n\tcargo test --no-run\n",
        NONE,
        id="a-warm-up-below-a-test-starting-prerequisite",
    ),
    pytest.param(
        "test: warmup\n\ttrue\n\nwarmup:\n\tcargo test --test archive\n",
        UNREADABLE,
        id="a-test-target-named-archive",
    ),
    pytest.param(
        "test: a b\n\ttrue\n\na: warmup\n\tcargo test --test a\n\n"
        "b: warmup\n\tcargo test --test b\n\nwarmup:\n\tcargo test --no-run\n",
        NONE,
        id="a-warm-up-shared-below-two-test-runners",
    ),
    pytest.param(
        "test: a b\n\ttrue\n\na: warmup\n\tcargo test --test a\n\n"
        "b:\n\tcargo test --test b\n\nwarmup:\n\tcargo test --no-run\n",
        UNREADABLE,
        id="a-warm-up-below-only-one-test-runner",
    ),
    pytest.param(
        "test: warmup\n\ttrue\n\nwarmup:\n\tcargo test --test nextest archive\n",
        UNREADABLE,
        id="a-test-target-named-nextest-with-a-filter",
    ),
    pytest.param(
        "test: warmup\n\tcargo nextest run\n\nwarmup:\n\tcargo nextest archive\n",
        NONE,
        id="a-nextest-archive-warm-up",
    ),
    pytest.param(
        "test: warmup\n\ttrue\n\n"
        "warmup:\n\tcargo test -- --skip 'cargo nextest archive'\n",
        UNREADABLE,
        id="a-quoted-archive-is-a-test-argument",
    ),
    pytest.param(
        "test: warmup\n\ttrue\n\nwarmup:\n\tcargo test -- --no-run\n",
        UNREADABLE,
        id="no-run-after-the-separator",
    ),
    pytest.param(
        "test: warmup\n\ttrue\n\nwarmup:\n\tcargo test > --no-run\n",
        UNREADABLE,
        id="no-run-is-a-redirection-target",
    ),
    pytest.param(
        "test: warmup\n\ttrue\n\nwarmup:\n\tcargo test # --no-run\n",
        UNREADABLE,
        id="no-run-is-in-a-comment",
    ),
    pytest.param(
        "test: warmup cargo\n\ttrue\n\ncargo:\n\t$@ test\n\n" + WARM,
        UNREADABLE,
        id="an-automatic-variable-names-the-command",
    ),
    pytest.param(
        "test:: warmup\ntest::\n\tcargo nextest run\n\n" + WARM,
        UNREADABLE,
        id="a-double-colon-rule",
    ),
    pytest.param(
        "test: warmup\n\tcargo nextest run\ntest:\n\tcargo nextest run -r\n\n" + WARM,
        UNREADABLE,
        id="a-target-with-two-recipes",
    ),
    pytest.param(
        ".ONESHELL:\ntest: warmup\n\tcargo nextest run\n\n" + WARM,
        UNREADABLE,
        id="oneshell",
    ),
]


@pytest.mark.parametrize(("makefile", "expected"), ORDERING_CASES)
def test_a_make_warm_up_counts_only_when_make_proves_it_runs_first(
    tmp_path: pathlib.Path, makefile: str, expected: set[tuple[str, str]]
) -> None:
    """Only prerequisite order proves `make:warmup` pays for the build."""
    root = checkout(tmp_path, {"tests/cli.rs": PLUGIN_TEST, "Makefile": makefile})
    declare(root, entry("tests/cli.rs", "make:warmup"))
    assert profile(root) == expected


def test_a_metadata_query_through_an_import_alias_is_a_builder(
    tmp_path: pathlib.Path,
) -> None:
    """`use ... MetadataCommand as Metadata;` then `Metadata::new()` is a query."""
    root = checkout(tmp_path, {"tests/graph.rs": ALIASED_METADATA_TEST})
    assert profile(root) == {("NC-011", "tests/graph.rs")}


def test_an_alias_is_scoped_to_the_function_that_imports_it(
    tmp_path: pathlib.Path,
) -> None:
    """A local `as Runner` import does not make `Runner` elsewhere a query."""
    root = checkout(tmp_path, {"tests/graph.rs": OTHER_RUNNER_TEST})
    assert profile(root) == set()
