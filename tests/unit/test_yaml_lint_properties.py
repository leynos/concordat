"""Property tests for the lint-gate and CI clauses of `yaml-lint-baseline`.

Each example writes a generated Makefile and workflow beside the compliant
configuration files, builds the real envelope (through `makeutil`) and
evaluates the real policy (through Conftest, by the public `runner.run_rule`),
then compares which rules found something with an oracle computed from the
generated decisions alone. The oracle never reads the generated text back, so a
defect in the policy's closure, flag or step-order handling cannot be shared
with it.

The fixture-based Rego tests pin chosen shapes and messages; these cover the
combinations: where on the `lint` path a tool sits, how it is invoked, which
flags override the estate configuration, and where the installer sits relative
to the lint step.
"""

from __future__ import annotations

import dataclasses
import pathlib
import tempfile
import typing as typ

from hypothesis import given, settings
from hypothesis import strategies as st

from concordat.rules import runner
from concordat.rules.yaml_lint_envelope import build_yaml_lint_envelope

_RULE_ID: typ.Final = "yaml-lint-baseline"
_FIXTURES: typ.Final = (
    pathlib.Path(__file__).resolve().parents[2]
    / "platform-standards/canon/lint-rules"
    / _RULE_ID
    / "fixtures"
)
_CANON: typ.Final = pathlib.Path(__file__).resolve().parents[2] / (
    "platform-standards/canon/lint"
)
_INSTALLER: typ.Final = (
    "leynos/shared-actions/.github/actions/install-yaml-lint@"
    "0123456789abcdef0123456789abcdef01234567"
)
_PIPE: typ.Final = "git ls-files -z '*.yml' '*.yaml' | xargs -0 -r"
# Every form the generated yamllint recipe may feed the tool with. `unfed` is
# the control: the tool runs, but nothing proves the tracked YAML reaches it.
# `guarded-semicolon` has the guarded clauses but separates enumeration from
# linting with `;`, so a failed Git still lets the linter run on partial output.
_FEEDERS: typ.Final = ("pipeline", "guarded", "guarded-semicolon", "unfed")

# (text appended to the yamllint arguments, whether it overrides the config)
_YAMLLINT_FLAGS: typ.Final = (
    ("", False),
    (" --config-file .yamllint.yml", False),
    (" -c .yamllint.yml", False),
    (" -d relaxed", True),
    (" -drelaxed", True),
    (" --config-data=relaxed", True),
    (" -c relaxed.yml", True),
    (" -crelaxed.yml", True),
    (" --config-file=relaxed.yml", True),
    (" --no-warnings", True),
    # The shell hides these from a Make-reference check but still applies them:
    # `$${YAMLLINT_FLAGS}` can supply `--help`, the shell removes the quotes in
    # `--"help"`, and `#` starts a comment that swallows what follows.
    (" $${YAMLLINT_FLAGS}", True),
    (' --"help"', True),
    (" -- #", True),
    (" --*", True),
)
_STRICT_SPELLINGS: typ.Final = ("--strict", "-s", "")

# (text placed after the mandatory `--`, whether it overrides the config)
# A `--strict` after the separator is a file name, but the invocation's own
# `--strict` before the separator still enables strict mode, so this only
# matters for the oracle in the same way the flags above do.
_POST_SEPARATOR: typ.Final = (
    ("", False),
    (" --strict", False),
    (" --help", True),
)
# xargs option tails that look like a null-delimited read but are not: `-0`
# consumed as the operand of `-P`, and `-z` after `--` in the producer.
_XARGS_TAILS: typ.Final = (
    ("-0 -r", True),
    ("-P -0 -r", False),
)
_INVOCATIONS: typ.Final = (
    # (shell prefix of the make command, runs the gate)
    ("make lint", True),
    ("/usr/bin/make lint", True),
    ("make -j4 check-fmt lint", True),
    ("CI=1 make lint", True),
    ("make -n lint", False),
    ("echo make lint", False),
    ("echo '; make lint'", False),
    ("make lint || true", False),
    ("make markdownlint", False),
)


@dataclasses.dataclass(frozen=True)
class GateChoice:
    """One generated shape for the `lint` target's yamllint recipe."""

    depth: int
    on_path: bool
    strict: str
    feeder: str
    flags: tuple[str, bool]
    soft: bool
    xargs_tail: tuple[str, bool]
    post_separator: tuple[str, bool]

    def provides_yamllint(self) -> bool:
        """Return whether the policy should accept this yamllint recipe."""
        return (
            self.on_path
            and self.strict != ""
            and self.feeder in {"pipeline", "guarded"}
            and not self.flags[1]
            and not self.soft
            and self.xargs_tail[1]
            and not self.post_separator[1]
        )

    def _recipe_lines(self, arguments: str) -> list[str]:
        """Render the recipe body for the chosen feeder form."""
        prefix = "-" if self.soft else ""
        tail = self.xargs_tail[0]
        if self.feeder == "pipeline":
            return [f"\t{prefix}{_PIPE.replace('-0 -r', tail)} $(YAMLLINT) {arguments}"]
        if self.feeder == "unfed":
            return [f"\t{prefix}true && $(YAMLLINT) {arguments}"]
        separator = "&&" if self.feeder == "guarded" else ";"
        return [
            f"\t{prefix}@tmp=$$(mktemp) || exit 1; \\",
            "\ttrap 'rm -f \"$$tmp\"' EXIT; \\",
            f"\tgit ls-files -z '*.yml' '*.yaml' >\"$$tmp\" {separator} \\",
            f'\txargs {tail} $(YAMLLINT) {arguments} <"$$tmp"',
        ]

    def makefile(self) -> str:
        """Render a Makefile whose `lint` closure holds this recipe."""
        chain = [f"stage{index}" for index in range(self.depth)]
        entry = chain[0] if chain else "yamllint"
        targets = ["actionlint", entry] if self.on_path else ["actionlint"]
        names = [*chain, "yamllint"]
        lines = [
            "YAMLLINT ?= yamllint",
            "ACTIONLINT ?= actionlint",
            f".PHONY: lint actionlint yamllint {' '.join(chain)}",
            f"lint: {' '.join(targets)}",
            "",
        ]
        for index, name in enumerate(chain):
            following = names[index + 1]
            lines += [f"{name}: {following}", ""]
        arguments = " ".join(
            part
            for part in (
                self.strict,
                self.flags[0].strip(),
                "--",
                self.post_separator[0].strip(),
            )
            if part
        )
        lines += [
            "yamllint:",
            *self._recipe_lines(arguments),
            "",
            "actionlint:",
            "\t$(ACTIONLINT)",
        ]
        return "\n".join(lines) + "\n"


@dataclasses.dataclass(frozen=True)
class CiChoice:
    """One generated shape for the workflow's lint job."""

    installer_before: bool
    installer_present: bool
    invocation: tuple[str, bool]
    continue_on_error: bool

    def provides_lint(self) -> bool:
        """Return whether the policy should accept this workflow."""
        return (
            self.installer_present
            and self.installer_before
            and self.invocation[1]
            and not self.continue_on_error
        )

    def workflow(self) -> str:
        """Render the workflow."""
        installer = f"      - uses: {_INSTALLER}\n"
        lint = f"      - run: {self.invocation[0]}\n"
        if self.continue_on_error:
            lint += "        continue-on-error: true\n"
        steps = lint
        if self.installer_present:
            steps = installer + lint if self.installer_before else lint + installer
        return (
            "name: CI\non: [push]\njobs:\n  lint:\n    runs-on: ubuntu-latest\n"
            f"    steps:\n{steps}"
        )


_GATES = st.builds(
    GateChoice,
    depth=st.integers(min_value=0, max_value=3),
    on_path=st.booleans(),
    strict=st.sampled_from(_STRICT_SPELLINGS),
    feeder=st.sampled_from(_FEEDERS),
    flags=st.sampled_from(_YAMLLINT_FLAGS),
    soft=st.booleans(),
    xargs_tail=st.sampled_from(_XARGS_TAILS),
    post_separator=st.sampled_from(_POST_SEPARATOR),
)
_CI = st.builds(
    CiChoice,
    installer_before=st.booleans(),
    installer_present=st.booleans(),
    invocation=st.sampled_from(_INVOCATIONS),
    continue_on_error=st.booleans(),
)


def _evaluate(makefile: str, workflow: str) -> set[str]:
    """Return the rule ids that found something in a checkout of the two files."""
    with tempfile.TemporaryDirectory(prefix="yl-property-") as scratch:
        root = pathlib.Path(scratch)
        (root / "Makefile").write_text(makefile, encoding="utf-8")
        (root / ".yamllint-estate.yml").write_bytes(
            (_CANON / "yaml/.yamllint-estate.yml").read_bytes()
        )
        (root / ".yamllint.yml").write_bytes(
            (_CANON / "yaml/.yamllint.yml").read_bytes()
        )
        (root / ".github/workflows").mkdir(parents=True)
        (root / ".github/actionlint.yaml").write_bytes(
            (_CANON / "yaml/actionlint.yaml").read_bytes()
        )
        (root / ".github/workflows/ci.yml").write_text(workflow, encoding="utf-8")
        envelope = build_yaml_lint_envelope(root)
        result = runner.run_rule(
            _RULE_ID,
            root,
            envelope_builder=lambda _rule_id, _checkout: typ.cast(
                "runner.RuleEnvelope", envelope
            ),
        )
    return {finding.rule_id for finding in result.findings}


_COMPLIANT_CI: typ.Final = CiChoice(
    installer_before=True,
    installer_present=True,
    invocation=("make lint", True),
    continue_on_error=False,
)
_COMPLIANT_GATE: typ.Final = GateChoice(
    depth=0,
    on_path=True,
    strict="--strict",
    feeder="pipeline",
    flags=("", False),
    soft=False,
    xargs_tail=("-0 -r", True),
    post_separator=("", False),
)


@settings(max_examples=40, deadline=None)
@given(gate=_GATES)
def test_yl001_holds_exactly_when_a_binding_strict_git_fed_yamllint_is_reachable(
    gate: GateChoice,
) -> None:
    """The yamllint clause depends on reachability, flags and status alone."""
    found = _evaluate(gate.makefile(), _COMPLIANT_CI.workflow())

    assert ("YL-001" not in found) == gate.provides_yamllint(), (gate, found)
    assert "YL-002" not in found, (gate, found)


@settings(max_examples=40, deadline=None)
@given(ci=_CI)
def test_yl005_holds_exactly_when_an_enabled_lint_step_follows_the_installer(
    ci: CiChoice,
) -> None:
    """The CI clause depends on the command, the step order and error handling."""
    found = _evaluate(_COMPLIANT_GATE.makefile(), ci.workflow())

    assert ("YL-005" not in found) == ci.provides_lint(), (ci, found)
    assert found - {"YL-005"} == set(), (ci, found)
