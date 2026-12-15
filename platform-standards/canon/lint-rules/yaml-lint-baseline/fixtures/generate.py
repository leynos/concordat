"""Regenerate the policy-input fixture envelopes for yaml-lint-baseline.

Each scenario lays out a synthetic checkout from the fixture files under
``makefiles/``, ``workflows/``, ``yamllint-base/``, ``yamllint-local/``, and
``actionlint/``, then hands it to the production ``build_yaml_lint_envelope`` so
the recorded envelopes are exactly what ``concordat artefact rule run`` would
send to Conftest. The Makefile facts therefore come from the pinned ``makeutil``
on PATH. ``data.json`` bundles every envelope under a ``fixtures`` key for
``conftest verify``, beside the manifest's defaults under ``parameters``, so the
Rego suite compares against the digest and patterns the runner uses.

Run from the repository root::

    uv run python \
        platform-standards/canon/lint-rules/yaml-lint-baseline/fixtures/generate.py
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import tempfile
import typing as typ
from pathlib import Path

from ruamel.yaml import YAML

from concordat.rules.yaml_lint_envelope import (
    YamlLintEnvelope,
    build_yaml_lint_envelope,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc

FIXTURES_DIR = Path(__file__).resolve().parent
MAKEFILES_DIR = FIXTURES_DIR / "makefiles"
WORKFLOWS_DIR = FIXTURES_DIR / "workflows"
BASES_DIR = FIXTURES_DIR / "yamllint-base"
LOCALS_DIR = FIXTURES_DIR / "yamllint-local"
ACTIONLINT_DIR = FIXTURES_DIR / "actionlint"
MANIFEST_PATH = FIXTURES_DIR.parent / "rule.yaml"
ENVELOPES_DIR = FIXTURES_DIR / "envelopes"

# The recorded repository path must not leak the temporary directory the
# scenario was laid out in; every envelope names the checkout as `.`.
RECORDED_REPOSITORY_PATH: typ.Final = "."


@dataclasses.dataclass(frozen=True)
class Scenario:
    """The files one fixture checkout is composed from.

    Attributes
    ----------
    makefile:
        Stem of the ``makefiles/*.mk`` fixture to install as ``Makefile``, or
        ``None`` for a checkout without one.
    workflows:
        Mapping of workflow file name under ``.github/workflows`` to the
        ``workflows/*.yml`` fixture stem that supplies its content.
    base:
        Stem of the ``yamllint-base/*.yml`` fixture to install as
        ``.yamllint-estate.yml``, or ``None`` for none.
    local:
        Stem of the ``yamllint-local/*.yml`` fixture to install as
        ``.yamllint.yml``, or ``None`` for none.
    alternates:
        Alternate yamllint configuration names to create beside the others.
    actionlint:
        Stem of the ``actionlint/*.yaml`` fixture to install, or ``None``.
    actionlint_name:
        Where the actionlint fixture is installed.
    other_yaml:
        Extra YAML files to create, so a checkout with no workflows can still
        carry YAML.
    """

    makefile: str | None = "compliant"
    workflows: cabc.Mapping[str, str] = dataclasses.field(
        default_factory=lambda: {"ci.yml": "lint-lane"}
    )
    base: str | None = "canonical"
    local: str | None = "thin"
    alternates: tuple[str, ...] = ()
    actionlint: str | None = "ubicloud"
    actionlint_name: str = ".github/actionlint.yaml"
    other_yaml: tuple[str, ...] = ()


BARE: typ.Final = Scenario(
    makefile=None, workflows={}, base=None, local=None, actionlint=None
)

# A repository with YAML but no workflows: the yamllint checks apply, the
# actionlint and CI checks do not.
YAML_ONLY: typ.Final = dataclasses.replace(
    BARE,
    makefile="compliant",
    base="canonical",
    local="thin",
    other_yaml=("deploy/values.yaml",),
)

SCENARIOS: typ.Final[dict[str, Scenario]] = {
    # -- clean checkouts ---------------------------------------------------
    "compliant": Scenario(),
    "delegated": Scenario(makefile="delegated"),
    "delegated_flags": Scenario(makefile="delegated-flags"),
    "split_lint": Scenario(makefile="split-lint"),
    "xargs_options": Scenario(makefile="xargs-options"),
    "literal_tools": Scenario(makefile="literal-tools"),
    "local_ignore": Scenario(local="with-ignore"),
    "local_ignore_list": Scenario(local="ignore-list"),
    "extra_labels": Scenario(actionlint="extra-labels"),
    "actionlint_yml_spelling": Scenario(actionlint_name=".github/actionlint.yml"),
    "make_flags": Scenario(workflows={"ci.yml": "make-flags"}),
    "version_probe": Scenario(workflows={"ci.yml": "version-probe"}),
    "config_file_local": Scenario(makefile="config-file-local"),
    "ci_env_prefix": Scenario(workflows={"ci.yml": "env-prefix"}),
    "ci_make_path": Scenario(workflows={"ci.yml": "make-path"}),
    "ci_chained": Scenario(workflows={"ci.yml": "chained"}),
    "ci_multi_line": Scenario(workflows={"ci.yml": "multi-line"}),
    "ci_redirected": Scenario(workflows={"ci.yml": "redirected"}),
    "other_lint_targets_beside_lint": Scenario(
        workflows={"ci.yml": "lint-lane", "docs.yml": "other-lint-targets"}
    ),
    "yaml_only": YAML_ONLY,
    "not_applicable": BARE,
    # -- YL-001 / YL-002: the lint gate ------------------------------------
    "no_makefile": Scenario(makefile=None),
    "no_lint_target": Scenario(makefile="no-lint-target"),
    "no_yamllint": Scenario(makefile="no-yamllint"),
    "no_actionlint": Scenario(makefile="no-actionlint"),
    "not_in_lint": Scenario(makefile="not-in-lint"),
    "no_strict": Scenario(makefile="no-strict"),
    "no_ls_files": Scenario(makefile="no-ls-files"),
    # These two also lack --strict and, for the second, carry an unresolved
    # flag variable: the missing-enumeration finding must still be reported.
    "unfed_no_strict": Scenario(makefile="unfed-no-strict"),
    "unfed_unresolved": Scenario(makefile="unfed-unresolved"),
    "one_pathspec": Scenario(makefile="one-pathspec"),
    "config_data": Scenario(makefile="config-data"),
    "no_warnings": Scenario(makefile="no-warnings"),
    "discarded_ls_files": Scenario(makefile="discarded-ls-files"),
    # The guarded form buffers the Git listing in a temporary file so the
    # linter runs only after enumeration succeeds.
    "guarded": Scenario(makefile="guarded"),
    "guarded_no_trap": Scenario(makefile="guarded-no-trap"),
    "guarded_after_failure": Scenario(makefile="guarded-after-failure"),
    "guarded_different_file": Scenario(makefile="guarded-different-file"),
    "guarded_discarded": Scenario(makefile="guarded-discarded"),
    "guarded_missing_pathspec": Scenario(makefile="guarded-missing-pathspec"),
    "guarded_no_nul": Scenario(makefile="guarded-no-nul"),
    "guarded_not_strict": Scenario(makefile="guarded-not-strict"),
    "guarded_soft_skip": Scenario(makefile="guarded-soft-skip"),
    "guarded_unresolved": Scenario(makefile="guarded-unresolved"),
    "guarded_trap_masks": Scenario(makefile="guarded-trap-masks"),
    # Options that change what Git enumerates, or where xargs reads, must not
    # count as coverage of the tracked YAML.
    "guarded_pathspec_suffix": Scenario(makefile="guarded-pathspec-suffix"),
    "guarded_untracked": Scenario(makefile="guarded-untracked"),
    "guarded_xargs_arg_file": Scenario(makefile="guarded-xargs-arg-file"),
    "xargs_arg_file": Scenario(makefile="xargs-arg-file"),
    "untracked_ls_files": Scenario(makefile="untracked-ls-files"),
    # Long xargs options, informational modes and unquoted globs are further
    # ways to claim enumeration evidence without reading the listing.
    "guarded_xargs_help": Scenario(makefile="guarded-xargs-help"),
    "guarded_xargs_long_arg_file": Scenario(makefile="guarded-xargs-long-arg-file"),
    "xargs_long_arg_file": Scenario(makefile="xargs-long-arg-file"),
    "guarded_unquoted_pathspec": Scenario(makefile="guarded-unquoted-pathspec"),
    "unquoted_pathspec": Scenario(makefile="unquoted-pathspec"),
    # Grouped short options, quoted long options, replacement modes and a
    # compound mktemp substitution are further ways to hide an unsafe xargs
    # option or to point the temporary file somewhere else.
    "guarded_xargs_cluster": Scenario(makefile="guarded-xargs-cluster"),
    "xargs_cluster": Scenario(makefile="xargs-cluster"),
    "guarded_mktemp_extra": Scenario(makefile="guarded-mktemp-extra"),
    "guarded_xargs_replace": Scenario(makefile="guarded-xargs-replace"),
    "xargs_replace": Scenario(makefile="xargs-replace"),
    "guarded_xargs_quoted_help": Scenario(makefile="guarded-xargs-quoted-help"),
    "xargs_quoted_help": Scenario(makefile="xargs-quoted-help"),
    # A strict flag in a second yamllint invocation does not make the fed
    # invocation strict.
    "strict_elsewhere": Scenario(makefile="strict-elsewhere"),
    # One outer quote pair is all the shell removes, so nested quotes reach Git
    # literally; arithmetic expansion can reassign the temporary-file variable;
    # and a fed invocation whose status is masked is not the binding one.
    "nested_quoted_pathspec": Scenario(makefile="nested-quoted-pathspec"),
    "guarded_nested_quoted_pathspec": Scenario(
        makefile="guarded-nested-quoted-pathspec"
    ),
    "guarded_arithmetic_argument": Scenario(makefile="guarded-arithmetic-argument"),
    "pipeline_evidence_elsewhere": Scenario(makefile="pipeline-evidence-elsewhere"),
    "pipeline_no_null": Scenario(makefile="pipeline-no-null"),
    # A runtime expansion in the fed invocation's arguments, a quoted flag
    # composed into `--help`, and a comment that swallows the redirection each
    # leave the linter without the enumerated files, so none is evidence.
    "pipeline_dollar_expansion": Scenario(makefile="pipeline-dollar-expansion"),
    "pipeline_quoted_flag": Scenario(makefile="pipeline-quoted-flag"),
    "guarded_quoted_flag": Scenario(makefile="guarded-quoted-flag"),
    "guarded_comment_redirection": Scenario(makefile="guarded-comment-redirection"),
    # A backslash-newline with no blank joins the two pathspecs, so the parser
    # cannot recover the recipe and the check fails closed.
    "guarded_joined_pathspec": Scenario(makefile="guarded-joined-pathspec"),
    # -0 after an option that takes an operand is that operand, and --strict
    # after -- is a file name; both stop proving what they appear to.
    "xargs_option_operand": Scenario(makefile="xargs-option-operand"),
    "guarded_xargs_option_operand": Scenario(makefile="guarded-xargs-option-operand"),
    "strict_after_separator": Scenario(makefile="strict-after-separator"),
    "guarded_strict_after_separator": Scenario(
        makefile="guarded-strict-after-separator"
    ),
    # A trailing suffix such as `yamllint-helper`, and an unquoted glob among
    # the tool arguments, each name a different command or flag.
    "tool_name_suffix": Scenario(makefile="tool-name-suffix"),
    "guarded_tool_name_suffix": Scenario(makefile="guarded-tool-name-suffix"),
    "tool_glob_flag": Scenario(makefile="tool-glob-flag"),
    "guarded_tool_glob_flag": Scenario(makefile="guarded-tool-glob-flag"),
    # -z after -- is a pathspec, so Git writes newline-delimited names.
    "ls_files_z_after_separator": Scenario(makefile="ls-files-z-after-separator"),
    "guarded_ls_files_z_after_separator": Scenario(
        makefile="guarded-ls-files-z-after-separator"
    ),
    # A shell keeps the low eight bits of an exit status, so `exit 256` is 0.
    "guarded_exit_overflow": Scenario(makefile="guarded-exit-overflow"),
    "guarded_exit_small": Scenario(makefile="guarded-exit-small"),
    # Without a separator, `exit 1 git ...` runs nothing and continues.
    "guarded_exit_run_on": Scenario(makefile="guarded-exit-run-on"),
    # Only a shell-metacharacter boundary ends the command word, so
    # `yamllint+helper` is a different executable.
    "tool_name_plus_suffix": Scenario(makefile="tool-name-plus-suffix"),
    "guarded_tool_name_plus_suffix": Scenario(makefile="guarded-tool-name-plus-suffix"),
    # `--list-files` lists the names and exits without linting, and `argparse`
    # accepts the unambiguous abbreviation `--he` for `--help`.
    "yamllint_list_files": Scenario(makefile="yamllint-list-files"),
    "guarded_yamllint_list_files": Scenario(makefile="guarded-yamllint-list-files"),
    "yamllint_abbreviated_help": Scenario(makefile="yamllint-abbreviated-help"),
    "guarded_yamllint_abbreviated_help": Scenario(
        makefile="guarded-yamllint-abbreviated-help"
    ),
    # A suffix glues onto the `mktemp` command name, so `mktemp-helper` is a
    # different executable whose output need not be a temporary file.
    "guarded_mktemp_suffix": Scenario(makefile="guarded-mktemp-suffix"),
    # Without `--`, a tracked file named `-v/...` is read by yamllint as its
    # option and the run prints a version instead of linting.
    "no_option_separator": Scenario(makefile="no-option-separator"),
    "guarded_no_option_separator": Scenario(makefile="guarded-no-option-separator"),
    # A tool word glued to a separator, a producer after `||`, a stdin
    # redirection, `mktemp -d`, `.ONESHELL`, and a shell-expanded actionlint
    # argument each stop the invocation proving what it appears to.
    "actionlint_separator": Scenario(makefile="actionlint-separator"),
    "yamllint_separator": Scenario(makefile="yamllint-separator"),
    "pipeline_skipped": Scenario(makefile="pipeline-skipped"),
    # The producer's command position also allows leading environment
    # assignments and a subshell, and both remain valid enumeration.
    "pipeline_env_prefix": Scenario(makefile="pipeline-env-prefix"),
    "pipeline_subshell": Scenario(makefile="pipeline-subshell"),
    # A subshell after `||` is skipped by the shell, and a trailing unresolved
    # reference must keep its closing parenthesis.
    "pipeline_skipped_subshell": Scenario(makefile="pipeline-skipped-subshell"),
    "pipeline_trailing_reference": Scenario(makefile="pipeline-trailing-reference"),
    # A pipeline inside a quoted argument, an alternate index, and an output
    # redirection each stop the invocation proving what it appears to.
    "pipeline_quoted_command": Scenario(makefile="pipeline-quoted-command"),
    "pipeline_alternate_index": Scenario(makefile="pipeline-alternate-index"),
    "pipeline_output_redirection": Scenario(makefile="pipeline-output-redirection"),
    "pipeline_stdin": Scenario(makefile="pipeline-stdin"),
    "guarded_mktemp_dir": Scenario(makefile="guarded-mktemp-dir"),
    "oneshell_guarded": Scenario(makefile="oneshell-guarded"),
    "actionlint_shell_expansion": Scenario(makefile="actionlint-shell-expansion"),
    "config_file_other": Scenario(makefile="config-file-other"),
    "config_file_attached": Scenario(makefile="config-file-attached"),
    "config_short_attached": Scenario(makefile="config-short-attached"),
    "config_data_attached": Scenario(makefile="config-data-attached"),
    "config_data_long": Scenario(makefile="config-data-long"),
    "yamllint_version": Scenario(makefile="yamllint-version"),
    "shellcheck_off": Scenario(makefile="shellcheck-off"),
    "shellcheck_separate": Scenario(makefile="shellcheck-separate"),
    "shellcheck_long": Scenario(makefile="shellcheck-long"),
    "actionlint_version": Scenario(makefile="actionlint-version"),
    "soft_skip": Scenario(makefile="soft-skip"),
    "echo_decoy": Scenario(makefile="echo-decoy"),
    "unresolved": Scenario(makefile="unresolved"),
    "hidden_tool": Scenario(makefile="hidden-tool"),
    "with_include": Scenario(makefile="with-include"),
    "conditional": Scenario(makefile="conditional"),
    "delegated_redirecting_flag": Scenario(makefile="delegated-redirecting-flag"),
    "split_lint_two_recipes": Scenario(makefile="split-lint-two-recipes"),
    "overridden_prerequisite": Scenario(makefile="overridden-prerequisite"),
    "delegated_ignored": Scenario(makefile="delegated-ignored"),
    "delegated_makeflags": Scenario(makefile="delegated-makeflags"),
    "delegated_option_target": Scenario(makefile="delegated-option-target"),
    "ignore_global": Scenario(makefile="ignore-global"),
    "ignore_targets": Scenario(makefile="ignore-targets"),
    "ignore_variable": Scenario(makefile="ignore-variable"),
    "ignore_variable_target": Scenario(makefile="ignore-variable-target"),
    "ignore_variable_list": Scenario(makefile="ignore-variable-list"),
    "overridden_by_variable": Scenario(makefile="overridden-by-variable"),
    "unresolved_target_variable": Scenario(makefile="unresolved-target-variable"),
    "delegated_prefixed_makeflags": Scenario(makefile="delegated-prefixed-makeflags"),
    "delegated_variable_override": Scenario(makefile="delegated-variable-override"),
    "yaml_only_no_makefile": dataclasses.replace(YAML_ONLY, makefile=None),
    # -- YL-003: the yamllint configuration --------------------------------
    "base_missing": Scenario(base=None),
    "base_drifted": Scenario(base="drifted"),
    "local_missing": Scenario(local=None),
    "local_extends_default": Scenario(local="extends-default"),
    "local_no_extends": Scenario(local="no-extends"),
    "local_sets_rules": Scenario(local="sets-rules"),
    "local_extra_keys": Scenario(local="extra-keys"),
    "local_ignore_number": Scenario(local="ignore-number"),
    "local_non_mapping": Scenario(local="non-mapping"),
    "local_malformed": Scenario(local="malformed"),
    "alternate_dotless": Scenario(alternates=(".yamllint",)),
    "alternate_yaml": Scenario(alternates=(".yamllint.yaml",)),
    "alternate_only": Scenario(local=None, alternates=(".yamllint",)),
    # -- YL-004: the actionlint configuration ------------------------------
    "actionlint_missing": Scenario(actionlint=None),
    "actionlint_other_labels": Scenario(actionlint="other-labels"),
    "actionlint_no_section": Scenario(actionlint="no-section"),
    "actionlint_labels_not_list": Scenario(actionlint="labels-not-list"),
    "actionlint_section_not_mapping": Scenario(actionlint="section-not-mapping"),
    "actionlint_malformed": Scenario(actionlint="malformed"),
    # -- YL-005: CI ----------------------------------------------------------
    "ci_no_installer": Scenario(workflows={"ci.yml": "no-installer"}),
    "ci_unpinned_installer": Scenario(workflows={"ci.yml": "unpinned-installer"}),
    "ci_installer_after": Scenario(workflows={"ci.yml": "installer-after"}),
    "ci_installer_other_job": Scenario(workflows={"ci.yml": "installer-other-job"}),
    "ci_installer_disabled": Scenario(workflows={"ci.yml": "installer-disabled"}),
    "ci_lint_disabled": Scenario(workflows={"ci.yml": "lint-disabled"}),
    "ci_two_jobs": Scenario(workflows={"ci.yml": "two-jobs"}),
    "ci_decoy_echo": Scenario(workflows={"ci.yml": "decoy-echo"}),
    "ci_decoy_quoted": Scenario(workflows={"ci.yml": "decoy-quoted"}),
    "ci_decoy_double_quoted": Scenario(workflows={"ci.yml": "decoy-double-quoted"}),
    "ci_decoy_comment": Scenario(workflows={"ci.yml": "decoy-comment"}),
    "ci_dry_run": Scenario(workflows={"ci.yml": "dry-run"}),
    "ci_soft_skip": Scenario(workflows={"ci.yml": "soft-skip"}),
    "ci_piped": Scenario(workflows={"ci.yml": "piped"}),
    "ci_step_continue_on_error": Scenario(
        workflows={"ci.yml": "step-continue-on-error"}
    ),
    "ci_job_continue_on_error": Scenario(workflows={"ci.yml": "job-continue-on-error"}),
    "ci_no_lint": Scenario(workflows={"ci.yml": "no-lint"}),
    "ci_other_lint_targets": Scenario(workflows={"ci.yml": "other-lint-targets"}),
    "ci_reusable_only": Scenario(workflows={"ci.yml": "reusable-only"}),
    "ci_hand_rolled_uv": Scenario(workflows={"ci.yml": "hand-rolled-uv"}),
    "ci_hand_rolled_download": Scenario(workflows={"ci.yml": "hand-rolled-download"}),
    "ci_hand_rolled_apt": Scenario(workflows={"ci.yml": "hand-rolled-apt"}),
    "ci_third_party_action": Scenario(workflows={"ci.yml": "third-party-action"}),
    "ci_malformed": Scenario(
        workflows={"ci.yml": "lint-lane", "broken.yml": "malformed"}
    ),
    "ci_malformed_only": Scenario(workflows={"broken.yml": "malformed"}),
}


def lay_out(scenario: Scenario, checkout: Path) -> None:
    """Populate *checkout* with the files *scenario* names.

    Parameters
    ----------
    scenario:
        The scenario whose fixture files compose the checkout.
    checkout:
        An existing empty directory to lay the files out in.
    """
    (checkout / "README.md").write_text("# Fixture\n", encoding="utf-8")
    copies = (
        (scenario.makefile, MAKEFILES_DIR, ".mk", "Makefile"),
        (scenario.base, BASES_DIR, ".yml", ".yamllint-estate.yml"),
        (scenario.local, LOCALS_DIR, ".yml", ".yamllint.yml"),
        (scenario.actionlint, ACTIONLINT_DIR, ".yaml", scenario.actionlint_name),
    )
    for stem, directory, suffix, target in copies:
        if stem is not None:
            destination = checkout / target
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(directory / f"{stem}{suffix}", destination)
    for name in scenario.alternates:
        (checkout / name).write_text("extends: default\n", encoding="utf-8")
    for relative in scenario.other_yaml:
        path = checkout / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("key: value\n", encoding="utf-8")
    _write_workflows(checkout, scenario.workflows)


def _write_workflows(checkout: Path, workflows: cabc.Mapping[str, str]) -> None:
    """Install each named workflow fixture under `.github/workflows`."""
    if not workflows:
        return
    directory = checkout / ".github" / "workflows"
    directory.mkdir(parents=True, exist_ok=True)
    for name, stem in workflows.items():
        shutil.copyfile(WORKFLOWS_DIR / f"{stem}.yml", directory / name)


def build_fixture_envelope(scenario: Scenario) -> YamlLintEnvelope:
    """Return the production envelope for *scenario*, with a stable path.

    Parameters
    ----------
    scenario:
        The scenario to lay out and record.

    Returns
    -------
    YamlLintEnvelope
        The recorded envelope, with the checkout path rewritten to ``.`` so
        the temporary directory does not leak into version control.
    """
    with tempfile.TemporaryDirectory(prefix="yaml-lint-fixture-") as scratch:
        checkout = Path(scratch)
        lay_out(scenario, checkout)
        envelope = build_yaml_lint_envelope(checkout)
    envelope["repository"]["path"] = RECORDED_REPOSITORY_PATH
    return envelope


def manifest_parameters() -> dict[str, object]:
    """Return the manifest defaults the Rego suite must share with the runner.

    Returns
    -------
    dict[str, object]
        The ``defaults`` block of ``rule.yaml``.
    """
    manifest = YAML(typ="safe").load(MANIFEST_PATH.read_text(encoding="utf-8"))
    return dict(manifest["parameters"]["defaults"])


def main() -> None:
    """Regenerate every envelope and the bundled data document.

    Writes one JSON file per scenario under ``envelopes/`` and the bundle
    ``data.json`` that ``conftest verify --data`` consumes. Existing files
    are overwritten, so the pinned ``makeutil`` must be on PATH.
    """
    ENVELOPES_DIR.mkdir(exist_ok=True)
    envelopes = {
        key: build_fixture_envelope(scenario) for key, scenario in SCENARIOS.items()
    }
    for key, envelope in envelopes.items():
        target = ENVELOPES_DIR / f"{key}.json"
        target.write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    bundle = FIXTURES_DIR / "data.json"
    bundle.write_text(
        json.dumps(
            {"fixtures": envelopes, "parameters": manifest_parameters()}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
