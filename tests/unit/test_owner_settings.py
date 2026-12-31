"""Contracts shared by the estate and XDG configuration readers."""

from __future__ import annotations

import typing as typ

import pytest

from concordat import xdg
from concordat.errors import ConcordatError
from concordat.owner_settings import normalise_owner, validate_owner

if typ.TYPE_CHECKING:
    import pathlib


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


def test_a_failed_read_leaves_the_next_one_working(tmp_path: pathlib.Path) -> None:
    """A malformed headline must not poison the read after it is repaired."""
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    path = xdg.headline_config_path(env)
    path.parent.mkdir(parents=True)
    path.write_text("github_owner: [", encoding="utf-8")
    with pytest.raises(ConcordatError):
        xdg.get_active_owner(env)

    path.write_text("github_owner: org\n", encoding="utf-8")

    assert xdg.get_active_owner(env) == "org"
