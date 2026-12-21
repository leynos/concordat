"""Contracts shared by the estate and XDG configuration readers."""

from __future__ import annotations

import pytest

from concordat.errors import ConcordatError
from concordat.owner_settings import normalise_owner, validate_owner
from concordat.settings_yaml import settings_yaml


@pytest.mark.parametrize(
    ("raw", "expected"), [(None, None), (" ", None), (" org ", "org")]
)
def test_optional_owner(raw: str | None, expected: str | None) -> None:
    """Whitespace-only owner settings have no value."""
    assert normalise_owner(raw) == expected


def test_invalid_path_owner() -> None:
    """Reject an owner that could escape its namespace."""
    with pytest.raises(ConcordatError):
        validate_owner("../other")


def test_yaml_readers_are_independent() -> None:
    """A failed parse must not contaminate a later settings operation."""
    assert settings_yaml() is not settings_yaml()
    assert settings_yaml().load("key: value") == {"key": "value"}
