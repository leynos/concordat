"""Specify the spelling-config-baseline policy-input envelope."""

from __future__ import annotations

import typing as typ

import pytest

from concordat.errors import OperationalRuleError
from concordat.rules import packages, rule_package
from concordat.rules.spelling_envelope import (
    DEFAULT_VENDORED_PATTERNS,
    ENVELOPE_KIND,
    ENVELOPE_SCHEMA_VERSION,
    build_spelling_envelope,
)

if typ.TYPE_CHECKING:
    import pathlib

    from concordat.rules.spelling_envelope import SpellingEnvelope

RULE_ID: typ.Final = "spelling-config-baseline"


def _write(checkout: pathlib.Path, relative: str, text: str) -> pathlib.Path:
    """Write *text* at *relative* under *checkout* and return the path."""
    path = checkout / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_an_empty_checkout_carries_no_facts(tmp_path: pathlib.Path) -> None:
    """Nothing to read is recorded as absence, never as a decoding error."""
    envelope = build_spelling_envelope(tmp_path)

    assert envelope["schema_version"] == ENVELOPE_SCHEMA_VERSION
    assert envelope["kind"] == ENVELOPE_KIND
    assert envelope["makefile"] is None
    assert envelope["typos_local"] is None
    assert envelope["gitignore"] is None
    assert envelope["workflows"] == []
    assert envelope["vendored"] == []
    assert envelope["applicability"] == {
        "root_makefile": False,
        "typos_config": False,
        "typos_local": False,
    }


def test_the_overlay_is_decoded_as_toml(tmp_path: pathlib.Path) -> None:
    """The overlay's tables reach the policy as decoded values."""
    _write(tmp_path, "typos.local.toml", "schema = 1\n[patterns]\nignore = ['x']\n")
    _write(tmp_path, "typos.toml", "[default]\n")

    envelope = build_spelling_envelope(tmp_path)

    assert envelope["typos_local"] == {
        "path": "typos.local.toml",
        "parsed": {"schema": 1, "patterns": {"ignore": ["x"]}},
        "error": None,
    }
    assert envelope["applicability"]["typos_local"] is True
    assert envelope["applicability"]["typos_config"] is True


@pytest.mark.parametrize(
    ("content", "reason"),
    [(b"schema = [\n", "invalid TOML"), (b"\xff\xfe", "not UTF-8")],
    ids=["invalid TOML", "not UTF-8"],
)
def test_an_undecodable_overlay_keeps_its_reason(
    tmp_path: pathlib.Path, content: bytes, reason: str
) -> None:
    """A content failure is evidence for an indeterminate verdict, not absence."""
    (tmp_path / "typos.local.toml").write_bytes(content)

    overlay = build_spelling_envelope(tmp_path)["typos_local"]

    assert overlay is not None
    assert overlay["parsed"] is None
    assert reason in str(overlay["error"]), overlay


def test_gitignore_lines_are_stripped_and_blank_lines_dropped(
    tmp_path: pathlib.Path,
) -> None:
    """The policy compares whole lines, so surrounding space must not count."""
    _write(tmp_path, ".gitignore", "  .typos-oxendict-base.json  \n\n/target/\n")

    gitignore = build_spelling_envelope(tmp_path)["gitignore"]

    assert gitignore == {
        "path": ".gitignore",
        "lines": [".typos-oxendict-base.json", "/target/"],
        "error": None,
    }


def test_vendored_machinery_is_found_by_pattern(tmp_path: pathlib.Path) -> None:
    """Each default pattern matches its legacy file, and nothing else matches."""
    legacy = (
        "scripts/generate_typos_config.py",
        "scripts/typos_rollout.py",
        "scripts/typos_rollout_check.py",
        "scripts/tests/test_typos_rollout_check.py",
        "scripts/tests/test_generate_typos_config.py",
        "scripts/check_phrase_check.py",
    )
    for relative in legacy:
        _write(tmp_path, relative, "")
    _write(tmp_path, "scripts/release.py", "")
    _write(tmp_path, "docs/typos_rollout.py", "")

    assert build_spelling_envelope(tmp_path)["vendored"] == sorted(legacy)


def test_pruned_directories_are_not_scanned(tmp_path: pathlib.Path) -> None:
    """A virtual environment's copy of a script is not the repository's."""
    _write(tmp_path, ".venv/scripts/typos_rollout.py", "")
    _write(tmp_path, "target/scripts/typos_rollout.py", "")

    assert build_spelling_envelope(tmp_path)["vendored"] == []


def test_the_vendored_patterns_are_a_parameter(tmp_path: pathlib.Path) -> None:
    """A manifest can name machinery the defaults do not."""
    _write(tmp_path, "tools/spell.py", "")

    envelope = build_spelling_envelope(tmp_path, ("tools/*.py",))

    assert envelope["vendored"] == ["tools/spell.py"]
    assert "tools/*.py" not in DEFAULT_VENDORED_PATTERNS


@pytest.mark.parametrize("name", ["typos.local.toml", "typos.toml"])
def test_a_linked_file_outside_the_checkout_is_refused(
    tmp_path: pathlib.Path, name: str
) -> None:
    """A link could carry another tree's file, or its existence, into the audit.

    `typos.toml` is only probed for applicability, but an escaping link must
    not bring a repository into scope either.
    """
    outside = _write(tmp_path, f"outside/{name}", "schema = 1\n")
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / name).symlink_to(outside)

    with pytest.raises(OperationalRuleError, match="outside the checkout"):
        build_spelling_envelope(checkout)


def test_agents_md_is_carried_as_text(tmp_path: pathlib.Path) -> None:
    """The policy reads the block from the file's text, markers included."""
    text = "# Agents\n\n<!-- typos-config-builder:agents-md:start -->\n"
    _write(tmp_path, "AGENTS.md", text)

    assert build_spelling_envelope(tmp_path)["agents_md"] == {
        "path": "AGENTS.md",
        "text": text,
        "error": None,
    }


def test_an_undecodable_agents_md_keeps_its_reason(tmp_path: pathlib.Path) -> None:
    """Undecodable bytes are evidence for an indeterminate verdict."""
    (tmp_path / "AGENTS.md").write_bytes(b"\xff\xfe")

    agents = build_spelling_envelope(tmp_path)["agents_md"]

    assert agents is not None
    assert agents["text"] is None
    assert "not UTF-8" in str(agents["error"]), agents


@pytest.fixture
def legacy_and_custom(tmp_path: pathlib.Path) -> pathlib.Path:
    """Provide a checkout with one default legacy script and one custom one."""
    _write(tmp_path, "scripts/typos_rollout.py", "")
    _write(tmp_path, "tools/spell.py", "")
    return tmp_path


def test_the_adapter_scans_for_the_manifest_patterns(
    legacy_and_custom: pathlib.Path,
) -> None:
    """Declared patterns replace the defaults rather than adding to them."""
    envelope = packages._spelling_envelope(
        legacy_and_custom, {"vendored_paths": ["tools/*.py"]}
    )

    assert envelope["vendored"] == ["tools/spell.py"]


@pytest.mark.parametrize("parameters", [None, {}, {"vendored_paths": "tools/*.py"}])
def test_the_adapter_falls_back_to_the_defaults(
    legacy_and_custom: pathlib.Path, parameters: dict[str, object] | None
) -> None:
    """A manifest declaring no list of patterns leaves the defaults in force."""
    envelope = packages._spelling_envelope(legacy_and_custom, parameters)

    assert envelope["vendored"] == ["scripts/typos_rollout.py"]


def test_the_resolver_passes_the_manifest_patterns_through(
    legacy_and_custom: pathlib.Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real manifest-to-envelope path carries `vendored_paths`."""
    root = tmp_path_factory.mktemp("lint-rules")
    package = root / RULE_ID
    (package / "policy").mkdir(parents=True)
    (package / "rule.yaml").write_text(
        "parameters:\n  defaults:\n    vendored_paths:\n      - tools/*.py\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(rule_package, "_resolve_rule_packages_dir", lambda: root)
    packages._rule_packages_dir.cache_clear()
    try:
        envelope = packages.default_envelope_builder(RULE_ID, legacy_and_custom)
    finally:
        packages._rule_packages_dir.cache_clear()

    assert envelope["kind"] == ENVELOPE_KIND
    assert typ.cast("SpellingEnvelope", envelope)["vendored"] == ["tools/spell.py"]


def test_target_specific_exports_leave_spelling_visible(tmp_path: pathlib.Path) -> None:
    """Keep thysalion's target-specific exports on the real parser path."""
    _write(
        tmp_path,
        "Makefile",
        "demo: export DEMO_SLUG = $(value DEMO)\n"
        "demo: export DEMO_ALLOWED = $(DEMOS)\n"
        "spelling:\n\t$(TYPOS_CONFIG_BUILDER) gate --repository .\n",
    )
    report = build_spelling_envelope(tmp_path)["makefile"]

    assert report is not None
    assert report["rules"][-1]["targets"] == ["spelling"]
    assert report["rules"][-1]["recipes"][0]["text"].endswith("gate --repository .")
