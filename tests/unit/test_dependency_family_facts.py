"""Specify how a declared requirement is classified.

PEP 508 permits the specifier group to be written in parentheses, and the
parentheses are punctuation rather than part of a clause's operator.
"""

from __future__ import annotations

import pytest

from concordat.rules.dependency_family_facts import classify
from concordat.rules.dependency_family_versions import (
    lowest_version,
    satisfies,
    upper_bound,
)


@pytest.mark.parametrize(
    ("requirement", "kind", "bounded"),
    [
        ("(<2)", "bounded", True),
        ("(>=1.13,<2)", "bounded", True),
        ("(==1.13.3)", "exact", False),
        ("(~=4.0)", "bounded", True),
        ("(>=1.13)", "caret", False),
    ],
)
def test_a_parenthesised_specifier_is_read_as_its_clauses(
    requirement: str, kind: str, *, bounded: bool
) -> None:
    """An upper bound hidden in parentheses is still an upper bound."""
    assert classify(requirement) == (kind, bounded)


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("1.14.0", True),
        ("1.13.3", True),
        ("2.0.0", False),
    ],
)
def test_a_parenthesised_specifier_decides_a_lock_candidate(
    version: str, *, expected: bool
) -> None:
    """The same clauses disambiguate a package the lock records twice."""
    assert satisfies("(>=1.13,<2)", version, "uv") is expected


def test_a_parenthesised_specifier_carries_its_upper_bound() -> None:
    """A bound comparison must see the clause, not the grouping bracket."""
    bound = upper_bound("(>=1.13,<2)", "uv")

    assert bound is not None
    assert bound.version == (2,)
    assert bound.inclusive is False


def test_a_parenthesised_specifier_still_yields_its_lowest_release() -> None:
    """A representative version must not be lost to the grouping bracket."""
    assert lowest_version("(>=1.13,<2)") == "1.13"
