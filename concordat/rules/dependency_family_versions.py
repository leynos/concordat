"""Compare the version ranges a dependency declaration or contract states.

The dependency-family rule judges whether a repository has relaxed a documented
compatibility bound, and whether a recorded derived input still satisfies its
canonical pin. It cannot ask `packaging` (the project does not depend on it) or
a registry, so this module implements the small, well-specified subset those
judgements need: dotted release versions, Cargo caret requirements, and the
PEP 440 `<`, `<=`, `~=`, `==` and `!=` operators.

A version this module cannot parse, or an operator it does not implement, is
reported as unknown. Unknown is never treated as satisfied or as held: the
caller turns it into an indeterminate fact.
"""

from __future__ import annotations

import re
import typing as typ

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_VERSION: typ.Final = re.compile(r"^v?(?P<release>\d+(?:\.\d+)*)$")
_CLAUSE: typ.Final = re.compile(
    r"^(?P<operator><=|>=|==|!=|~=|\^|<|>|=)\s*(?P<text>.+)$"
)
_PLAIN_RELEASE: typ.Final = re.compile(r"\d+(?:\.\d+)*")
_FLOOR_CLAUSE: typ.Final = re.compile(
    r"(?:>=|>|===|==|~=|=|\^|~)?\s*(\d+(?:\.\d+)*)(?:\.\*)?"
)

# The specification levels this module distinguishes. `unknown` is a fact, not
# an error: the caller reports it rather than guessing.
HELD: typ.Final = "held"
RELAXED: typ.Final = "relaxed"
OPEN: typ.Final = "open"
UNKNOWN: typ.Final = "unknown"


class UpperBound(typ.NamedTuple):
    """An upper limit expressed by a requirement."""

    version: tuple[int, ...]
    inclusive: bool
    raw: str


def parse_version(text: str) -> tuple[int, ...] | None:
    """Return the numeric release segments of *text*, or None when unusable.

    A pre-release or build suffix is *not* a final release. Treating `1.0.0-rc.1`
    as `1.0.0` would let a requirement admit a version it does not, so the
    spelling is reported as unknown instead of being compared as its release.

    Returns
    -------
    tuple[int, ...] | None
        The release segments, or None when *text* is not a plain dotted
        version.
    """
    match = _VERSION.match(text.strip())
    if match is None:
        return None
    return tuple(int(part) for part in match.group("release").split("."))


def _padded(
    left: tuple[int, ...], right: tuple[int, ...]
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Return two versions padded to a common length with zeroes."""
    width = max(len(left), len(right))
    return left + (0,) * (width - len(left)), right + (0,) * (width - len(right))


def compare(left: tuple[int, ...], right: tuple[int, ...]) -> int:
    """Return -1, 0 or 1 as *left* sorts before, with or after *right*."""
    padded_left, padded_right = _padded(left, right)
    if padded_left < padded_right:
        return -1
    if padded_left > padded_right:
        return 1
    return 0


def _caret_upper(parts: tuple[int, ...]) -> tuple[int, ...]:
    """Return the exclusive upper limit of Cargo's caret requirement."""
    major = parts[0]
    if major != 0:
        return (major + 1,)
    if len(parts) == 1:
        return (1,)
    minor = parts[1]
    if minor != 0 or len(parts) == 2:
        return (0, minor + 1)
    return (0, 0, parts[2] + 1)


def _tilde_upper(parts: tuple[int, ...]) -> tuple[int, ...]:
    """Return the exclusive upper limit of PEP 440's compatible release."""
    if len(parts) == 1:
        return (parts[0] + 1,)
    prefix = list(parts[:-1])
    prefix[-1] += 1
    return tuple(prefix)


def _bound_from_clause(clause: str, ecosystem: str) -> UpperBound | None:
    """Return the upper limit one requirement clause states, if any.

    Returns
    -------
    UpperBound | None
        The limit, or None when the clause states no upper limit or is not
        one this module understands.
    """
    text = clause.strip()
    if not text:
        return None
    match = _CLAUSE.match(text)
    if match is None:
        # A bare Cargo requirement is a caret requirement; a bare Python
        # requirement is not a valid specifier and states no limit.
        if ecosystem != "cargo":
            return None
        version = parse_version(text)
        return (
            None
            if version is None
            else UpperBound(_caret_upper(version), inclusive=False, raw=text)
        )
    operator = match.group("operator")
    version = parse_version(match.group("text"))
    if version is None:
        return None
    match operator:
        case "<":
            return UpperBound(version, inclusive=False, raw=text)
        case "<=":
            return UpperBound(version, inclusive=True, raw=text)
        case "~=":
            return UpperBound(_tilde_upper(version), inclusive=False, raw=text)
        case "^":
            return UpperBound(_caret_upper(version), inclusive=False, raw=text)
        case _:
            return None


def without_outer_parentheses(requirement: str) -> str:
    """Return *requirement* without PEP 508's optional specifier parentheses.

    A requirement may be written as ``maturin (<2)``. The parentheses group the
    clauses and are not part of any operator, so splitting the text on commas
    without removing them would leave a stray bracket on the first and last
    clause.

    Returns
    -------
    str
        The stripped requirement, with one outer parenthesis pair removed.
    """
    literal = requirement.strip()
    if literal.startswith("(") and literal.endswith(")"):
        return literal[1:-1].strip()
    return literal


def upper_bound(requirement: str, ecosystem: str) -> UpperBound | None:
    """Return the tightest upper limit *requirement* states, or None.

    Parameters
    ----------
    requirement:
        The declaration's requirement text.
    ecosystem:
        ``cargo`` or a Python ecosystem (``pip``/``uv``). Bare Cargo
        requirements are caret requirements; bare Python ones are not
        specifiers.

    Returns
    -------
    UpperBound | None
        The tightest limit, or None when the requirement states none.
    """
    bounds = [
        bound
        for clause in without_outer_parentheses(requirement).split(",")
        if (bound := _bound_from_clause(clause, ecosystem)) is not None
    ]
    if not bounds:
        return None
    # Endpoints compare with the same zero padding as `compare`, so `<=2` and
    # `<2.0` are one limit; on a tie the exclusive limit is the tighter one.
    # Endpoints compare with `compare`'s zero padding, so `<=2` and `<2.0` are
    # one limit; on a tie the exclusive limit is the tighter one.
    return min(
        bounds,
        key=lambda bound: (_stripped(bound.version), bound.inclusive),
    )


def _stripped(parts: tuple[int, ...]) -> tuple[int, ...]:
    """Return *parts* without trailing zero segments, as `compare` reads them."""
    end = len(parts)
    while end > 1 and parts[end - 1] == 0:
        end -= 1
    return parts[:end]


def _bare_cargo_satisfied(
    text: str, version: tuple[int, ...], ecosystem: str
) -> bool | None:
    """Return whether a bare Cargo requirement holds for *version*."""
    if ecosystem != "cargo":
        return None
    lower = parse_version(text)
    if lower is None:
        return None
    # `all` rather than `and`: both bounds compare against the same version,
    # and Pylint reads the pair as a chainable comparison.
    return all((
        compare(version, lower) >= 0,
        compare(version, _caret_upper(lower)) < 0,
    ))


def _wildcard_satisfied(version: tuple[int, ...], wanted_text: str) -> bool | None:
    """Return whether *version* matches a `==x.y.*` prefix clause."""
    prefix = parse_version(wanted_text[:-2])
    if prefix is None:
        return None
    return _padded(version, prefix)[0][: len(prefix)] == prefix


def _relation_holds(
    operator: str,
    relation: int,
    version: tuple[int, ...],
    wanted: tuple[int, ...],
) -> bool | None:
    """Return whether one comparison operator holds for *relation*."""
    match operator:
        case "==" | "=":
            return relation == 0
        case "!=":
            return relation != 0
        case "<":
            return relation < 0
        case "<=":
            return relation <= 0
        case ">":
            return relation > 0
        case ">=":
            return relation >= 0
        case "~=":
            return all((relation >= 0, compare(version, _tilde_upper(wanted)) < 0))
        case "^":
            return all((relation >= 0, compare(version, _caret_upper(wanted)) < 0))
        case _:
            return None


def _clause_satisfied(
    clause: str, version: tuple[int, ...], ecosystem: str
) -> bool | None:
    """Return whether *version* satisfies one clause, or None when unknown."""
    text = clause.strip()
    if not text:
        return True
    match = _CLAUSE.match(text)
    if match is None:
        return _bare_cargo_satisfied(text, version, ecosystem)
    operator = match.group("operator")
    wanted_text = match.group("text").strip()
    if operator == "==" and wanted_text.endswith(".*"):
        return _wildcard_satisfied(version, wanted_text)
    wanted = parse_version(wanted_text)
    if wanted is None:
        return None
    return _relation_holds(operator, compare(version, wanted), version, wanted)


def _outcomes(
    requirement: str, version: tuple[int, ...], ecosystem: str
) -> list[bool | None]:
    """Return each clause's outcome for *version*."""
    return [
        _clause_satisfied(clause, version, ecosystem)
        for clause in without_outer_parentheses(requirement).split(",")
        if clause.strip()
    ]


def _combine(outcomes: list[bool | None]) -> bool | None:
    """Return the conjunction of clause outcomes, unknown propagating."""
    if not outcomes:
        return True
    if any(outcome is False for outcome in outcomes):
        return False
    if any(outcome is None for outcome in outcomes):
        return None
    return True


def satisfies(requirement: str, version: str, ecosystem: str) -> bool | None:
    """Return whether *version* satisfies *requirement*, or None when unknown.

    A requirement is a conjunction: every clause must hold. Any clause this
    module cannot evaluate makes the whole answer unknown rather than false,
    so a selector is never reported as matching by accident.

    Returns
    -------
    bool | None
        True when every clause holds, False when one does not, and None when
        any clause or the version could not be evaluated.
    """
    wanted = parse_version(version)
    if wanted is None:
        return None
    return _combine(_outcomes(requirement, wanted, ecosystem))


def lowest_version(requirement: str) -> str | None:
    """Return the lowest release a requirement admits, when it is knowable.

    This is used only to choose a representative version for Dependabot's
    update classification when no lock records one. It is evidence, not a
    resolution: an open requirement yields None.

    Returns
    -------
    str | None
        The dotted lower release, or None when the requirement admits none.
    """
    for clause in without_outer_parentheses(requirement).split(","):
        text = clause.strip()
        match = _CLAUSE.match(text)
        candidate = match.group("text") if match is not None else text
        if match is not None and match.group("operator") in {"<", "<=", "!="}:
            continue
        parsed = parse_version(candidate)
        if parsed is not None:
            return ".".join(str(part) for part in parsed)
    return None


def _release_parts(text: str) -> tuple[int, ...]:
    """Return a plain release's numeric segments."""
    return tuple(int(part) for part in text.split("."))


def _clause_floor(clause: str) -> tuple[int, ...] | None:
    """Return the release one requirement clause names as a floor."""
    match = _FLOOR_CLAUSE.fullmatch(clause.strip())
    return None if match is None else _release_parts(match.group(1))


def _requirement_floors(requirement: str) -> list[tuple[int, ...]]:
    """Return the releases the requirement clauses name as floors."""
    literal = without_outer_parentheses(requirement)
    return [
        floor
        for clause in literal.split(",")
        if (floor := _clause_floor(clause)) is not None
    ]


def _locked_floor(locked: cabc.Iterable[str]) -> tuple[int, ...] | None:
    """Return the lowest locked release, or None when any entry is not plain."""
    entries = list(locked)
    if not entries or not all(_PLAIN_RELEASE.fullmatch(entry) for entry in entries):
        return None
    return min(_release_parts(entry) for entry in entries)


def known_floor(requirement: str, locked: cabc.Iterable[str]) -> str | None:
    """Return the lowest release a declaration is known to be at or above.

    A relationship may record the release that ended an incompatibility
    (`fixed_from`), so a member that cannot resolve below that release needs no
    ceiling. Two facts establish the floor: a requirement clause that names a
    minimum (`>=`, `==`, `~=`, a caret or a bare Cargo version) and the lowest
    locked version, because a version update only moves a lock forward. A
    clause with a suffix (`rc1`, `.dev1`, `+local`) is not a floor, and one
    locked version that is not a plain numeric release voids the lock evidence:
    an unreadable version must never stand for the lowest.

    Returns
    -------
    str | None
        The highest known floor as dotted numbers, or None when nothing is
        known.
    """
    known = _requirement_floors(requirement)
    locked_floor = _locked_floor(locked)
    if locked_floor is not None:
        known.append(locked_floor)
    if not known:
        return None
    return ".".join(str(part) for part in max(known))


def bound_status(recorded: str, current: str, ecosystem: str) -> str:
    """Return how *current* compares with the documented *recorded* bound.

    Returns
    -------
    str
        ``held`` when the current requirement is the same or tighter,
        ``relaxed`` when it admits a version the recorded bound excludes,
        ``open`` when it states no upper limit, and ``unknown`` when either
        requirement cannot be compared.
    """
    current_bound = upper_bound(current, ecosystem)
    if current_bound is None:
        return OPEN
    recorded_bound = upper_bound(recorded, ecosystem)
    if recorded_bound is None:
        return UNKNOWN
    relation = compare(current_bound.version, recorded_bound.version)
    if relation < 0:
        return HELD
    if relation > 0:
        return RELAXED
    # At the same version, an inclusive limit admits more than an exclusive
    # one. Anything else is the same limit.
    if current_bound.inclusive and not recorded_bound.inclusive:
        return RELAXED
    return HELD
