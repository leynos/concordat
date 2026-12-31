"""Read the files that decide test parallelism without running a command.

Three groups of facts come from files, all by parsing rather than searching
prose:

- the pytest and pylint configuration, which can turn parallelism on for every
  run (`addopts = "-n auto"`, `jobs = 0`), so a bare `pytest` is not serial;
- `.config/nextest.toml`, whose `max-threads = 1` test groups and
  `test-threads = 1` profiles pin Rust tests to one thread;
- the `#[serial]` attributes of the Rust sources, each with its key and
  whether a "stays serial because" comment gives the reason.

A file that cannot be read is a problem fact, never an assumption.
"""

from __future__ import annotations

import configparser
import os
import pathlib
import re
import typing as typ

from .dependency_family_coverage import mapping
from .fs_probe import probe_file
from .nested_cargo import read_toml
from .nested_cargo_spawn import MAX_BYTES, SKIPPED_DIRECTORIES
from .rust_source import mask_literals
from .test_parallelism_commands import (
    KIND_SERIAL_LANE,
    SERIAL,
    Config,
    Use,
    classify_pylint,
    classify_pytest,
)

NEXTEST_CONFIG: typ.Final = ".config/nextest.toml"
_PYTEST_INI: typ.Final = (
    ("pytest.ini", "pytest"),
    ("tox.ini", "pytest"),
    ("setup.cfg", "tool:pytest"),
)
_PYLINT_INI: typ.Final = (
    (".pylintrc", ("MAIN", "MASTER")),
    ("pylintrc", ("MAIN", "MASTER")),
    ("setup.cfg", ("pylint.main", "pylint.MAIN")),
    ("tox.ini", ("pylint.main", "pylint.MAIN")),
)
_PYLINT_KEYS: typ.Final = ("main", "MAIN", "master", "MASTER")
_SERIAL_ATTRIBUTE: typ.Final = re.compile(
    r"#\[\s*(?:serial_test::)?(?:file_)?serial\s*(?:\((?P<key>[^)]*)\))?\s*\]"
)
_REASON: typ.Final = re.compile(
    r"(?://|/\*|^\s*\*).*stays serial because", re.IGNORECASE
)
_REASON_WINDOW: typ.Final = 3


class SerialFile(typ.TypedDict):
    """The `#[serial]` attributes of one Rust source file."""

    path: str
    unkeyed: int
    keyed: list[SerialKey]


class SerialKey(typ.TypedDict):
    """One keyed `#[serial(key)]` attribute."""

    key: str
    line: int
    has_reason: bool


def _escapes(checkout: pathlib.Path, path: pathlib.Path) -> bool:
    """Return whether *path* resolves to a location outside *checkout*."""
    try:
        path.resolve().relative_to(checkout.resolve())
    except (OSError, ValueError):
        return True
    return False


def _read_ini(
    checkout: pathlib.Path, name: str, problems: list[str]
) -> configparser.ConfigParser | None:
    """Return the parsed INI-style file at *path*, or ``None`` if there is none.

    A file that exists but cannot be read or parsed is recorded as a problem:
    the configuration it holds might have turned parallelism on.

    Returns
    -------
    configparser.ConfigParser | None
        The parsed file, or ``None`` when it is absent or unreadable.
    """
    path = checkout / name
    if _escapes(checkout, path):
        problems.append(f"{name}: resolves outside the checkout and was not read")
        return None
    probe = probe_file(path)
    if probe.read_error is not None:
        problems.append(f"{name}: {probe.read_error}")
        return None
    if not probe.present:
        return None
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, configparser.Error) as error:
        problems.append(f"{name}: cannot be read as an INI file ({error})")
        return None
    return parser


def _toml_file(
    checkout: pathlib.Path, name: str, problems: list[str]
) -> dict[str, object]:
    """Return the decoded TOML file *name*, or an empty table without one."""
    path = checkout / name
    if _escapes(checkout, path):
        problems.append(f"{name}: resolves outside the checkout and was not read")
        return {}
    probe = probe_file(path)
    if probe.read_error is not None:
        problems.append(f"{name}: {probe.read_error}")
        return {}
    if not probe.present:
        return {}
    document, error = read_toml(path)
    if error is not None:
        problems.append(f"{name}: {error}")
    return dict(document)


def _pyproject(checkout: pathlib.Path, problems: list[str]) -> dict[str, object]:
    """Return the decoded `pyproject.toml`, or an empty table without one."""
    return _toml_file(checkout, "pyproject.toml", problems)


def _native_pytest_tables(
    checkout: pathlib.Path, problems: list[str]
) -> list[dict[str, object]]:
    """Return the pytest 9 native TOML tables and the older `ini_options`.

    pytest 9 reads `[tool.pytest]` in `pyproject.toml`, where `addopts` is a
    list, and the `[pytest]` table of `pytest.toml` and `.pytest.toml`.

    Returns
    -------
    list[dict[str, object]]
        Each table that can hold `addopts`, empty when its file is absent.
    """
    tool = mapping(_pyproject(checkout, problems).get("tool")) or {}
    table = mapping(tool.get("pytest")) or {}
    tables: list[dict[str, object]] = [
        dict(table),
        dict(mapping(table.get("ini_options")) or {}),
    ]
    for name in ("pytest.toml", ".pytest.toml"):
        document = _toml_file(checkout, name, problems)
        tables.append(dict(mapping(document.get("pytest")) or {}))
    return tables


def _addopts(value: object) -> list[str]:
    """Return an `addopts` value, a string or a list, as words."""
    match value:
        case str():
            return value.split()
        case list():
            return [word for item in value for word in str(item).split()]
        case _:
            return []


def _is_parallel_addopts(words: list[str]) -> bool:
    """Return whether *words* put pytest on workers."""
    verdict = classify_pytest(["pytest", *words], config_parallel=False)
    return verdict is not None and verdict[0] == "parallel"


def _ini_parallel(checkout: pathlib.Path, problems: list[str]) -> bool:
    """Return whether an INI-style pytest section sets `-n` in `addopts`."""
    for name, section in _PYTEST_INI:
        parser = _read_ini(checkout, name, problems)
        if parser is None or not parser.has_option(section, "addopts"):
            continue
        if _is_parallel_addopts(parser.get(section, "addopts").split()):
            return True
    return False


def declares_pytest(directory: pathlib.Path) -> bool:
    """Return whether pytest would stop its configuration search at *directory*.

    A `pyproject.toml`, `tox.ini` or `setup.cfg` without a pytest section does
    not stop it. A file that cannot be read does, so that the reading reports
    the problem.

    Returns
    -------
    bool
        Whether this directory holds the pytest configuration.
    """
    native = ("pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml")
    if any((directory / name).is_file() for name in native):
        return True
    problems: list[str] = []
    tool = mapping(_pyproject(directory, problems).get("tool")) or {}
    declared = _has_pytest_section(directory, problems)
    return declared or "pytest" in tool or bool(problems)


def _has_pytest_section(directory: pathlib.Path, problems: list[str]) -> bool:
    """Return whether an INI-style file in *directory* has a pytest section."""
    parsers = (
        (_read_ini(directory, name, problems), section) for name, section in _PYTEST_INI
    )
    return any(found and found.has_section(name) for found, name in parsers)


def pytest_config_parallel(checkout: pathlib.Path, problems: list[str]) -> bool:
    """Return whether the pytest configuration sets `-n` in `addopts`."""
    tables = _native_pytest_tables(checkout, problems)
    native = any(_is_parallel_addopts(_addopts(t.get("addopts"))) for t in tables)
    return native or _ini_parallel(checkout, problems)


def _jobs_set(value: object) -> bool:
    """Return whether a `jobs` setting asks for more than one worker."""
    verdict = classify_pylint(["pylint", "-j", str(value)], config_jobs=False)
    return verdict is not None and verdict[0] == "parallel"


def _pyproject_jobs(checkout: pathlib.Path, problems: list[str]) -> bool:
    """Return whether `[tool.pylint]` in `pyproject.toml` sets parallel `jobs`."""
    tool = mapping(_pyproject(checkout, problems).get("tool")) or {}
    pylint = mapping(tool.get("pylint")) or {}
    sections = (mapping(pylint.get(key)) or {} for key in _PYLINT_KEYS)
    return any("jobs" in section and _jobs_set(section["jobs"]) for section in sections)


def _section_jobs(parser: configparser.ConfigParser, sections: tuple[str, ...]) -> bool:
    """Return whether one of *sections* of an INI file sets parallel `jobs`."""
    return any(
        parser.has_option(section, "jobs")
        and _jobs_set(parser.get(section, "jobs").strip())
        for section in sections
    )


def _ini_jobs(checkout: pathlib.Path, problems: list[str]) -> bool:
    """Return whether an INI-style pylint file sets parallel `jobs`."""
    for name, sections in _PYLINT_INI:
        parser = _read_ini(checkout, name, problems)
        if parser is not None and _section_jobs(parser, sections):
            return True
    return False


def pylint_config_jobs(checkout: pathlib.Path, problems: list[str]) -> bool:
    """Return whether the pylint configuration sets `jobs` to 0 or above 1."""
    return _pyproject_jobs(checkout, problems) or _ini_jobs(checkout, problems)


def read_config(checkout: pathlib.Path, problems: list[str]) -> Config:
    """Return the repository's pytest and pylint parallelism configuration."""
    return Config(
        pytest_config_parallel(checkout, problems),
        pylint_config_jobs(checkout, problems),
    )


def _serial_use(site: str, detail: str) -> Use:
    """Return a serial-lane use read from the nextest configuration."""
    return {
        "kind": KIND_SERIAL_LANE,
        "site": f"{NEXTEST_CONFIG}:{site}",
        "source": NEXTEST_CONFIG,
        "command": detail,
        "state": SERIAL,
        "detail": detail,
    }


def _nextest_document(checkout: pathlib.Path, problems: list[str]) -> dict[str, object]:
    """Return the decoded `.config/nextest.toml`, empty when absent or unreadable."""
    path = checkout / NEXTEST_CONFIG
    probe = probe_file(path)
    if probe.read_error is not None:
        problems.append(f"{NEXTEST_CONFIG}: {probe.read_error}")
        return {}
    if not probe.present:
        return {}
    document, error = read_toml(path)
    if error is not None:
        problems.append(f"{NEXTEST_CONFIG}: {error}")
        return {}
    return dict(document)


def _pinned(table: object, setting: str) -> list[str]:
    """Return the names in *table* whose `setting` is one, in order."""
    return [
        str(name)
        for name, value in sorted((mapping(table) or {}).items())
        if (mapping(value) or {}).get(setting) == 1
    ]


def nextest_uses(checkout: pathlib.Path, problems: list[str]) -> list[Use]:
    """Return the serial test groups and profiles of `.config/nextest.toml`.

    Returns
    -------
    list[Use]
        One serial lane per `max-threads = 1` test group and per profile with
        `test-threads = 1`.
    """
    document = _nextest_document(checkout, problems)
    found = [
        _serial_use(name, f"test group {name} has max-threads = 1")
        for name in _pinned(document.get("test-groups"), "max-threads")
    ]
    found.extend(
        _serial_use(f"profile.{name}", f"profile {name} has test-threads = 1")
        for name in _pinned(document.get("profile"), "test-threads")
    )
    return found


def _rust_files(checkout: pathlib.Path, problems: list[str]) -> list[pathlib.Path]:
    """Return every `.rs` file below the checkout, skipping non-source trees."""

    def unreadable(error: OSError) -> None:
        """Record an unreadable directory as a problem, once."""
        message = f"cannot scan {error.filename} for #[serial]: {error.strerror}"
        if message not in problems:
            problems.append(message)

    found: list[pathlib.Path] = []
    for directory, subdirectories, files in os.walk(checkout, onerror=unreadable):
        subdirectories[:] = [
            name
            for name in subdirectories
            if not name.startswith(".") and name not in SKIPPED_DIRECTORIES
        ]
        found.extend(
            pathlib.Path(directory) / name for name in files if name.endswith(".rs")
        )
    return sorted(found)


def _serial_keys(lines: list[str]) -> tuple[int, list[SerialKey]]:
    """Return the count of unkeyed `#[serial]` and each keyed one with its reason."""
    unkeyed = 0
    keyed: list[SerialKey] = []
    # Match only code, but keep the original comments for the reason window.
    code = mask_literals("\n".join(lines))
    for number, line in enumerate(code.splitlines(), start=1):
        keys = [
            (matched.group("key") or "").strip()
            for matched in _SERIAL_ATTRIBUTE.finditer(line)
        ]
        unkeyed += keys.count("")
        window = lines[max(0, number - 1 - _REASON_WINDOW) : number]
        has_reason = any(_REASON.search(near) for near in window)
        keyed.extend(
            {"key": key, "line": number, "has_reason": has_reason}
            for key in keys
            if key
        )
    return unkeyed, keyed


def _file_facts(relative: str, text: str) -> SerialFile | None:
    """Return the `#[serial]` attributes of one source, or ``None`` without any."""
    unkeyed, keyed = _serial_keys(text.splitlines())
    if not unkeyed and not keyed:
        return None
    return {"path": relative, "unkeyed": unkeyed, "keyed": keyed}


def serial_files(checkout: pathlib.Path, problems: list[str]) -> list[SerialFile]:
    """Return the Rust sources that carry `#[serial]` attributes.

    Returns
    -------
    list[SerialFile]
        One entry per file, in path order. A file that cannot be read, or is
        larger than 1 MiB, is a problem fact.
    """
    found: list[SerialFile] = []
    for path in _rust_files(checkout, problems):
        relative = path.relative_to(checkout).as_posix()
        if _escapes(checkout, path):
            problems.append(
                f"{relative} resolves outside the checkout and was not read"
            )
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                problems.append(f"{relative} is larger than {MAX_BYTES} bytes")
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            problems.append(f"{relative} cannot be read: {error}")
            continue
        facts = _file_facts(relative, text)
        if facts is not None:
            found.append(facts)
    return found
