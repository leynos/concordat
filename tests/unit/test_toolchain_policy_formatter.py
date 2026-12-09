"""Specify the formatter-nightly exemption the toolchain policy grants.

A Makefile may reserve one dated nightly for `cargo fmt` alone. The envelope
reports it separately, so RT-027 accepts it beside the pin until a workflow
builds or selects with the same nightly.
"""

from __future__ import annotations

import datetime as dt
import typing as typ

import pytest

from concordat.rules.toolchain_policy_envelope import build_toolchain_policy_envelope

if typ.TYPE_CHECKING:
    import pathlib

TODAY = dt.date(2026, 10, 11)

_MANIFEST = """\
[package]
name = "demo"
version = "0.1.0"
rust-version = "1.85"
"""


def _write(checkout: pathlib.Path, relative: str, text: str) -> None:
    """Write *text* at *relative* under *checkout*."""
    path = checkout / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _build(checkout: pathlib.Path) -> dict[str, typ.Any]:
    """Return the envelope for *checkout*, dated at TODAY."""
    return typ.cast(
        "dict[str, typ.Any]", build_toolchain_policy_envelope(checkout, today=TODAY)
    )


_FMT_MAKEFILE = """\
FMT_TOOLCHAIN ?= nightly-2026-08-07
CARGO_FMT ?= cargo +$(FMT_TOOLCHAIN) fmt
fmt:
\t$(CARGO_FMT) --all
"""


def test_a_formatter_only_nightly_is_reported_as_such(tmp_path: pathlib.Path) -> None:
    """A nightly used only as the `cargo fmt` override is the formatter's."""
    _write(tmp_path, "Cargo.toml", _MANIFEST)
    _write(tmp_path, "Makefile", _FMT_MAKEFILE)

    ci = _build(tmp_path)["ci"]

    assert ci["formatter_nightlies"] == ["nightly-2026-08-07"], ci


def test_a_nightly_also_used_to_build_is_not_a_formatter_nightly(
    tmp_path: pathlib.Path,
) -> None:
    """Any other use of the variable disqualifies it."""
    _write(tmp_path, "Cargo.toml", _MANIFEST)
    _write(
        tmp_path,
        "Makefile",
        _FMT_MAKEFILE + "build:\n\tcargo +$(FMT_TOOLCHAIN) build\n",
    )

    ci = _build(tmp_path)["ci"]

    assert ci["formatter_nightlies"] == [], ci


def test_a_formatter_nightly_may_pass_through_one_alias(
    tmp_path: pathlib.Path,
) -> None:
    """`FMT_CARGO = cargo +$(NAME)` used as `$(FMT_CARGO) fmt` is formatting."""
    _write(tmp_path, "Cargo.toml", _MANIFEST)
    _write(
        tmp_path,
        "Makefile",
        "FMT_TOOLCHAIN ?= nightly-2026-05-28\n"
        "FMT_CARGO ?= $(CARGO) +$(FMT_TOOLCHAIN)\n"
        "fmt:\n\t$(FMT_CARGO) fmt --all\n",
    )

    ci = _build(tmp_path)["ci"]

    assert ci["formatter_nightlies"] == ["nightly-2026-05-28"], ci


@pytest.mark.parametrize(
    "extra",
    [
        "check:\n\t$(FMT_CARGO) fmt --all && $(FMT_CARGO) test\n",
        "x:\n\tcargo +$(FMT_TOOLCHAIN) --version\n",
        "x:\n\tcargo +$(FMT_TOOLCHAIN) fmt-check\n",
        "x:\n\techo +$(FMT_TOOLCHAIN) fmt\n",
        "x:\n\techo cargo +$(FMT_TOOLCHAIN) fmt\n",
        "x:\n\techo $(FMT_CARGO) fmt\n",
    ],
)
def test_only_an_exact_cargo_fmt_use_makes_a_formatter_nightly(
    tmp_path: pathlib.Path, extra: str
) -> None:
    """Any use that is not `cargo fmt` itself disqualifies the nightly."""
    _write(tmp_path, "Cargo.toml", _MANIFEST)
    _write(
        tmp_path,
        "Makefile",
        "FMT_TOOLCHAIN ?= nightly-2026-08-07\nFMT_CARGO ?= cargo +$(FMT_TOOLCHAIN)\n"
        + extra,
    )

    ci = _build(tmp_path)["ci"]

    assert ci["formatter_nightlies"] == [], ci


def test_a_workflow_that_builds_with_the_formatter_nightly_competes(
    tmp_path: pathlib.Path,
) -> None:
    """The exemption ends when CI tests with the nightly the Makefile reserves."""
    _write(tmp_path, "Cargo.toml", _MANIFEST)
    _write(tmp_path, "Makefile", _FMT_MAKEFILE)
    _write(
        tmp_path,
        ".github/workflows/ci.yml",
        "jobs:\n  b:\n    steps:\n      - run: cargo +nightly-2026-08-07 test\n",
    )

    ci = _build(tmp_path)["ci"]

    assert ci["dated_nightlies"] == ["nightly-2026-08-07"], ci
    assert ci["formatter_nightlies"] == [], ci


@pytest.mark.parametrize(
    ("command", "formatter_kept"),
    [
        ("cargo +nightly-2026-08-07 fmt", True),
        ("cargo +nightly-2026-08-07  fmt", True),
        ("rustup toolchain install nightly-2026-08-07 --profile minimal", True),
        ("rustup default nightly-2026-08-07", False),
        ("cargo +nightly-2026-08-07 test", False),
    ],
)
def test_only_building_or_selecting_ends_the_formatter_exemption(
    tmp_path: pathlib.Path, command: str, *, formatter_kept: bool
) -> None:
    """Installing the nightly or formatting with it keeps the exemption."""
    _write(tmp_path, "Cargo.toml", _MANIFEST)
    _write(tmp_path, "Makefile", _FMT_MAKEFILE)
    _write(
        tmp_path,
        ".github/workflows/ci.yml",
        f"jobs:\n  b:\n    steps:\n      - run: {command}\n",
    )

    ci = _build(tmp_path)["ci"]

    expected = ["nightly-2026-08-07"] if formatter_kept else []
    assert ci["formatter_nightlies"] == expected, ci
