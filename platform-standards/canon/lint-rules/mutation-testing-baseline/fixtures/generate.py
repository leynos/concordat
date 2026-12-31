"""Regenerate `data.json` for the mutation-testing-baseline policy tests.

Run from the repository root:

    uv run python \
      platform-standards/canon/lint-rules/mutation-testing-baseline/fixtures/generate.py
"""

from __future__ import annotations

import json
import pathlib
import tempfile

import pygit2

from concordat.rules.mutation_testing_envelope import build_mutation_testing_envelope
from concordat.rules.packages import rule_package_dir, rule_parameters

SHA = "0123456789abcdef0123456789abcdef01234567"
SHARED = "leynos/shared-actions/.github/workflows/"
CARGO = {
    "Cargo.toml": '[package]\nname = "x"\n',
    "src/lib.rs": "#[cfg(test)]\nmod t {\n    #[test]\n    fn t() {}\n}\n",
}
PYTHON = {
    "pyproject.toml": '[project]\nname = "x"\n',
    "tests/test_x.py": "def test_x():\n    pass\n",
}
SCHEDULED = "on:\n  schedule:\n    - cron: '7 1 * * *'\n  workflow_dispatch:\n"
WORKFLOW = ".github/workflows/mutation-testing.yml"


def caller(*stems: str, on: str = SCHEDULED, ref: str = SHA) -> dict[str, str]:
    """Return a workflow file that calls the named shared workflows.

    Returns
    -------
    dict[str, str]
        The workflow's path and text.
    """
    jobs = "".join(
        f"  {stem}:\n    uses: {SHARED}mutation-{stem}.yml@{ref}\n" for stem in stems
    )
    return {WORKFLOW: f"{on}jobs:\n{jobs}"}


SCENARIOS: dict[str, tuple[str, dict[str, str]]] = {
    "compliant_rust": ("x", CARGO | caller("cargo")),
    "compliant_python": ("x", PYTHON | caller("mutmut")),
    "compliant_both": ("x", CARGO | PYTHON | caller("cargo", "mutmut")),
    "no_languages": ("x", {"README.md": "x\n"}),
    "no_tests": ("x", {"Cargo.toml": CARGO["Cargo.toml"], "src/lib.rs": "\n"}),
    "tool_config_only": (
        "x",
        {"pyproject.toml": "[tool.ruff]\n", "tests/test_x.py": "def test_x(): ...\n"},
    ),
    "missing": ("x", CARGO),
    "one_of_two": ("x", CARGO | PYTHON | caller("cargo")),
    "branch_pin": ("x", CARGO | caller("cargo", ref="main")),
    "tag_pin": ("x", CARGO | caller("cargo", ref="v1.2.3")),
    "dynamic_ref": ("x", CARGO | caller("cargo", ref="${{ vars.REF }}")),
    "no_schedule": ("x", CARGO | caller("cargo", on="on:\n  workflow_dispatch:\n")),
    "no_dispatch": (
        "x",
        CARGO | caller("cargo", on="on:\n  schedule:\n    - cron: '7 1 * * *'\n"),
    ),
    "pull_request": (
        "x",
        CARGO | caller("cargo", on=SCHEDULED + "  pull_request:\n"),
    ),
    "unreadable": ("x", CARGO | {WORKFLOW: "on: [\n"}),
    "exempt": ("femtologging", CARGO),
    "exempt_one_language": ("femtologging", CARGO | PYTHON),
    "local_call": (
        "shared-actions",
        CARGO
        | {
            WORKFLOW: f"{SCHEDULED}jobs:\n  cargo:\n"
            "    uses: ./.github/workflows/mutation-cargo.yml\n"
        },
    ),
    "local_call_with_ref": (
        "shared-actions",
        CARGO
        | {
            WORKFLOW: f"{SCHEDULED}jobs:\n  cargo:\n"
            f"    uses: ./.github/workflows/mutation-cargo.yml@{SHA}\n"
        },
    ),
    "nested_manifest": (
        "x",
        {f"rust/{path}": text for path, text in CARGO.items()},
    ),
}


def envelope(slug: str, files: dict[str, str]) -> dict[str, object]:
    """Return the envelope the real builder makes of *files*.

    Returns
    -------
    dict[str, object]
        The policy input document.
    """
    with tempfile.TemporaryDirectory() as directory:
        checkout = pathlib.Path(directory)
        repository = pygit2.init_repository(checkout)
        repository.remotes.create("origin", f"https://github.com/leynos/{slug}.git")
        for name, text in files.items():
            path = checkout / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return dict(build_mutation_testing_envelope(checkout))


def main() -> None:
    """Write every scenario's envelope and the manifest defaults."""
    parameters = rule_parameters(rule_package_dir("mutation-testing-baseline"))
    # The builder cannot be made to fail a read on every host, so the problem
    # it would record is written in.
    unread = envelope("x", {"README.md": "x\n"}) | {
        "problems": ["cannot read pyproject.toml: Permission denied"]
    }
    document = {
        "fixtures": {name: envelope(*scenario) for name, scenario in SCENARIOS.items()}
        | {"unread_project": unread},
        "parameters": parameters,
    }
    target = pathlib.Path(__file__).with_name("data.json")
    target.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
