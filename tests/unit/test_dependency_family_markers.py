"""Specify how declaration markers and uv lock-edge markers are compared."""

from __future__ import annotations

import pytest

from concordat.rules.dependency_family_markers import markers_equivalent


@pytest.mark.parametrize(
    ("declaration", "edge", "requires_python"),
    [
        pytest.param(
            "python_version<'3.13'",
            "python_version < '3.13'",
            None,
            id="spacing",
        ),
        pytest.param(
            "python_version < '3.13'",
            "python_full_version < '3.13'",
            None,
            id="full-version-rewrite",
        ),
        pytest.param(
            "python_version == '3.11'",
            "python_full_version == '3.11.*'",
            None,
            id="minor-equality",
        ),
        pytest.param(
            "python_version != '3.11'",
            "python_full_version != '3.11.*'",
            None,
            id="minor-inequality",
        ),
        pytest.param(
            "python_version <= '3.11'",
            "python_full_version < '3.12'",
            None,
            id="inclusive-floor",
        ),
        pytest.param(
            "python_version > '3.10'",
            "python_full_version >= '3.11'",
            None,
            id="exclusive-floor",
        ),
        pytest.param(
            "'3.13' > python_version",
            "python_full_version < '3.13'",
            None,
            id="literal-left",
        ),
        pytest.param(
            "os.name == 'posix'",
            'os_name == "posix"',
            None,
            id="dotted-alias",
        ),
        pytest.param(
            "python_implementation == 'CPython'",
            "platform_python_implementation == 'CPython'",
            None,
            id="implementation-alias",
        ),
        pytest.param(
            "sys_platform == 'linux' and python_version < '3.13'",
            "python_version < '3.13' and sys_platform == 'linux'",
            None,
            id="conjunctive-order",
        ),
        pytest.param(
            "(sys_platform == 'linux' or sys_platform == 'darwin') "
            "and python_version < '3.13'",
            "python_version < '3.13' and "
            "(sys_platform == 'linux' or sys_platform == 'darwin')",
            None,
            id="disjunctive-parentheses",
        ),
        pytest.param(
            "python_version >= '3.10' and python_version < '3.13'",
            "python_full_version < '3.13'",
            ">=3.10",
            id="requires-python-prunes-clause",
        ),
        pytest.param(
            "python_version >= '3.10'",
            None,
            ">=3.10",
            id="requires-python-implies-marker",
        ),
        pytest.param(
            "python_version < '3.13' or python_version >= '3.13'",
            None,
            None,
            id="tautology",
        ),
        pytest.param(
            "python_version ~= '3.10'",
            "python_full_version >= '3.10' and python_full_version < '4'",
            None,
            id="compatible-release",
        ),
        pytest.param(
            "python_full_version < '3.10.2'",
            "python_full_version <= '3.10.1'",
            None,
            id="patch-boundary",
        ),
        pytest.param(
            "platform_machine == 'x86_64'",
            'platform_machine=="x86_64"',
            None,
            id="free-string-variable",
        ),
        pytest.param(None, "   ", None, id="unconditional-blank"),
        pytest.param(
            "python_version <",
            "python_version  <",
            None,
            id="unparseable-identical-text",
        ),
    ],
)
def test_equivalent_markers_agree(
    declaration: str | None,
    edge: str | None,
    requires_python: str | None,
) -> None:
    """Markers with one meaning agree even when their spelling differs."""
    assert markers_equivalent(declaration, edge, requires_python)


@pytest.mark.parametrize(
    ("declaration", "edge", "requires_python"),
    [
        pytest.param(
            "python_version < '3.13'",
            "python_full_version >= '3.13'",
            None,
            id="disjoint-versions",
        ),
        pytest.param(
            "python_version < '3.13'",
            None,
            None,
            id="conditional-vs-unconditional",
        ),
        pytest.param(
            "python_version >= '3.10' and python_version < '3.13'",
            "python_full_version < '3.13'",
            None,
            id="requires-python-needed",
        ),
        pytest.param(
            "python_version == '3.11'",
            "python_full_version == '3.11.0'",
            None,
            id="minor-not-patch",
        ),
        pytest.param(
            "python_full_version < '3.10.2'",
            "python_full_version < '3.10.1'",
            None,
            id="patch-difference",
        ),
        pytest.param(
            "sys_platform == 'linux'",
            "sys_platform == 'darwin'",
            None,
            id="platform-difference",
        ),
        pytest.param(
            "sys_platform == 'linux' and python_version < '3.13'",
            "sys_platform == 'linux'",
            None,
            id="missing-clause",
        ),
        pytest.param(
            "sys_platform == 'linux' or "
            "sys_platform == 'darwin' and python_version < '3.13'",
            "(sys_platform == 'linux' or sys_platform == 'darwin') "
            "and python_version < '3.13'",
            None,
            id="precedence",
        ),
        pytest.param(
            "sys_platform == 'linux'",
            None,
            None,
            id="unconditional-vs-platform",
        ),
        pytest.param(
            "platform_release >= '5.0'",
            "platform_release >= '6.0'",
            None,
            id="unknown-ordering",
        ),
        pytest.param(
            "sys_platform in 'linux'",
            "sys_platform == 'linux'",
            None,
            id="unsupported-in",
        ),
        pytest.param(
            "python_version <",
            "python_version < '3.13'",
            None,
            id="unparseable-vs-valid",
        ),
        pytest.param(
            "python_version >= '3.10'",
            None,
            "not a specifier",
            id="unparseable-requires-python",
        ),
        pytest.param(
            "python_version < '3.10'",
            None,
            ">=3.10",
            id="marker-excluded-by-requires-python",
        ),
    ],
)
def test_inequivalent_markers_stay_apart(
    declaration: str | None,
    edge: str | None,
    requires_python: str | None,
) -> None:
    """Different or unevaluable markers are never treated as equivalent."""
    assert not markers_equivalent(declaration, edge, requires_python)
