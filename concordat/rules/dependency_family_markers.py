"""Compare PEP 508 environment markers by what they mean in a uv lock.

uv rewrites requirement markers when it writes ``uv.lock``. It expresses
``python_version`` tests over ``python_full_version``, removes clauses that
the lock's ``requires-python`` already implies, and records one marker per
resolution fork. A declaration and the lock edge that carries it therefore
rarely share the same text even when they describe the same environments.
This module parses the marker grammar uv writes and compares two markers over
the Python versions the lock admits and the free string variables they name.
An unparseable marker, or an operation this module cannot evaluate, is never
treated as equivalent.
"""

from __future__ import annotations

import dataclasses
import re
import typing as typ

from .dependency_family_versions import parse_version, satisfies

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_VERSION_VARIABLES: typ.Final[frozenset[str]] = frozenset({
    "implementation_version",
    "python_full_version",
    "python_version",
})
_VERSION_OPERATORS: typ.Final[frozenset[str]] = frozenset({
    "!=",
    "<",
    "<=",
    "==",
    ">",
    ">=",
    "~=",
})
_RESERVED_WORDS: typ.Final[frozenset[str]] = frozenset({
    "and",
    "in",
    "not",
    "or",
})
_BASE_VERSIONS: typ.Final[frozenset[tuple[int, ...]]] = frozenset({
    (0, 0, 0),
    (2, 7, 0),
    (3, 0, 0),
    (3, 8, 0),
    (3, 10, 0),
    (3, 12, 0),
    (4, 0, 0),
    (99, 0, 0),
})
_MAX_ASSIGNMENTS: typ.Final = 4096
_SPECIFIER_NUMBER: typ.Final = re.compile(r"\d+(?:\.\d+)*")
_TOKEN: typ.Final = re.compile(
    r"""
    (?:
        (?P<lparen>\()
      | (?P<rparen>\))
      | (?P<string>'[^']*'|"[^"]*")
      | (?P<operator>===|==|!=|<=|>=|~=|<|>)
      | (?P<word>[A-Za-z_][A-Za-z0-9_.]*)
    )
    """,
    re.VERBOSE,
)
_FLIPPED_OPERATORS: typ.Final[dict[str, str]] = {
    "<": ">",
    "<=": ">=",
    ">": "<",
    ">=": "<=",
}
_VARIABLE_ALIASES: typ.Final[dict[str, str]] = {
    "python_implementation": "platform_python_implementation",
}


def _normalise_variable(text: str) -> str:
    """Return a marker variable in the underscore spelling this module reads."""
    name = text.lower().replace(".", "_")
    return _VARIABLE_ALIASES.get(name, name)


@dataclasses.dataclass(frozen=True, slots=True)
class _Variable:
    """A marker environment variable operand."""

    name: str


@dataclasses.dataclass(frozen=True, slots=True)
class _Literal:
    """A quoted marker operand."""

    value: str


type _Operand = _Variable | _Literal


@dataclasses.dataclass(frozen=True, slots=True)
class _Atom:
    """One comparison between marker operands."""

    left: _Operand
    operator: str
    right: _Operand


@dataclasses.dataclass(frozen=True, slots=True)
class _And:
    """A marker conjunction."""

    left: _Expr
    right: _Expr


@dataclasses.dataclass(frozen=True, slots=True)
class _Or:
    """A marker disjunction."""

    left: _Expr
    right: _Expr


type _Expr = _Atom | _And | _Or
type _Version = tuple[int, ...]


class _MarkerError(ValueError):
    """Marker text outside the subset this module understands."""


class _Token(typ.NamedTuple):
    """One lexical token of a marker expression."""

    kind: str
    text: str


class _Sample(typ.NamedTuple):
    """One environment a marker is evaluated in."""

    version: _Version
    values: dict[str, str]


def _is_keyword(token: _Token | None, word: str) -> bool:
    """Return whether *token* is the keyword *word*."""
    if token is None:
        return False
    if token.kind != "word":
        return False
    return token.text.lower() == word


def _tokenise(text: str) -> list[_Token]:
    """Return the tokens of a marker expression.

    Returns
    -------
    list[_Token]
        The tokens in source order.

    Raises
    ------
    _MarkerError
        When a character starts no known marker token.
    """
    tokens: list[_Token] = []
    position = 0
    while position < len(text):
        if text[position].isspace():
            position += 1
            continue
        match = _TOKEN.match(text, position)
        if match is None:
            message = f"unexpected marker text at {position}: {text[position:]!r}"
            raise _MarkerError(message)
        kind = match.lastgroup
        if kind is None:
            message = f"unrecognised marker token at {position}"
            raise _MarkerError(message)
        tokens.append(_Token(kind, match.group(kind)))
        position = match.end()
    return tokens


class _Parser:
    """A recursive-descent parser for the marker expression grammar."""

    def __init__(self, tokens: list[_Token]) -> None:
        """Keep the token stream and a cursor into it."""
        self._tokens = tokens
        self._position = 0

    def parse(self) -> _Expr:
        """Parse the whole token stream as one marker expression."""
        expression = self._or()
        remaining = self._peek()
        if remaining is not None:
            message = f"unexpected trailing marker token {remaining.text!r}"
            raise _MarkerError(message)
        return expression

    def _or(self) -> _Expr:
        """Parse a sequence of `and` expressions joined by `or`."""
        expression = self._and()
        while self._accept_word("or"):
            expression = _Or(expression, self._and())
        return expression

    def _and(self) -> _Expr:
        """Parse a sequence of comparisons joined by `and`."""
        expression = self._atom()
        while self._accept_word("and"):
            expression = _And(expression, self._atom())
        return expression

    def _atom(self) -> _Expr:
        """Parse a parenthesised expression or one comparison."""
        if self._accept("lparen"):
            expression = self._or()
            self._expect("rparen")
            return expression
        left = self._operand()
        operator = self._operator()
        right = self._operand()
        return _Atom(left, operator, right)

    def _operand(self) -> _Operand:
        """Parse one variable or quoted literal operand."""
        token = self._next()
        if token is None:
            message = "expected a marker operand"
            raise _MarkerError(message)
        if token.kind == "string":
            return _Literal(token.text[1:-1])
        if token.kind == "word" and token.text.lower() not in _RESERVED_WORDS:
            return _Variable(_normalise_variable(token.text))
        message = f"expected a marker operand, found {token.text!r}"
        raise _MarkerError(message)

    def _operator(self) -> str:
        """Parse one marker comparison operator."""
        token = self._next()
        if token is None:
            message = "expected a marker operator"
            raise _MarkerError(message)
        if token.kind == "operator":
            return token.text
        if _is_keyword(token, "in"):
            return "in"
        if _is_keyword(token, "not"):
            return self._not_in()
        message = f"expected a marker operator, found {token.text!r}"
        raise _MarkerError(message)

    def _not_in(self) -> str:
        """Parse the `in` keyword that completes `not in`."""
        following = self._next()
        if not _is_keyword(following, "in"):
            message = "expected `in` after `not` in a marker"
            raise _MarkerError(message)
        return "not in"

    def _peek(self) -> _Token | None:
        """Return the next token without consuming it."""
        if self._position >= len(self._tokens):
            return None
        return self._tokens[self._position]

    def _next(self) -> _Token | None:
        """Consume and return the next token, if any."""
        token = self._peek()
        if token is not None:
            self._position += 1
        return token

    def _accept(self, kind: str) -> bool:
        """Consume a token of *kind* when it is next."""
        token = self._peek()
        if token is None:
            return False
        if token.kind != kind:
            return False
        self._position += 1
        return True

    def _accept_word(self, word: str) -> bool:
        """Consume the keyword *word* when it is next."""
        if not _is_keyword(self._peek(), word):
            return False
        self._position += 1
        return True

    def _expect(self, kind: str) -> _Token:
        """Consume a token of *kind*, or fail when it is missing."""
        token = self._next()
        if token is None:
            message = f"expected {kind}, found end of marker"
            raise _MarkerError(message)
        if token.kind != kind:
            message = f"expected {kind}, found {token.text!r}"
            raise _MarkerError(message)
        return token


def _parse_marker(text: str | None) -> _Expr | None:
    """Return the parsed marker, or None when it is unconditional."""
    if text is None or not text.strip():
        return None
    parser = _Parser(_tokenise(text))
    return parser.parse()


def _normalised_marker_text(text: str | None) -> str:
    """Return marker text with its white space collapsed for fallback matching."""
    if text is None:
        return ""
    return " ".join(text.split())


def markers_equivalent(
    declaration: str | None,
    edge: str | None,
    requires_python: str | None,
) -> bool:
    """Return whether two marker texts hold for the same environments.

    The comparison is limited to the Python versions *requires_python* admits,
    so a lock marker simplified by uv -- a clause dropped because
    ``requires-python`` implies it, or a ``python_version`` test rewritten over
    ``python_full_version`` -- still matches the declaration it came from.
    Free string variables are checked over the literals the markers name and
    one other value. An unparseable marker or an operation this module cannot
    evaluate is never treated as equivalent.

    Parameters
    ----------
    declaration:
        The requirement's marker text, or None when it is unconditional.
    edge:
        The uv lock edge's marker text, or None when it is unconditional.
    requires_python:
        The lock's top-level ``requires-python`` specifier, when present.

    Returns
    -------
    bool
        True only when every sampled environment yields the same outcome.
    """
    try:
        left = _parse_marker(declaration)
        right = _parse_marker(edge)
    except _MarkerError:
        return _normalised_marker_text(declaration) == _normalised_marker_text(edge)
    if left == right:
        return True
    literals = _version_literals((left, right), requires_python)
    versions = _python_domain(_version_samples(literals), requires_python)
    if not versions:
        return False
    assignments = _string_assignments(left, right)
    if assignments is None:
        return False
    return _all_samples_agree(left, right, versions, assignments)


def _all_samples_agree(
    left: _Expr | None,
    right: _Expr | None,
    versions: list[_Version],
    assignments: list[dict[str, str]],
) -> bool:
    """Return whether both markers agree in every sampled environment."""
    for version in versions:
        for values in assignments:
            sample = _Sample(version, values)
            if not _agrees(left, right, sample):
                return False
    return True


def _agrees(left: _Expr | None, right: _Expr | None, sample: _Sample) -> bool:
    """Return whether both markers have the same known outcome in *sample*."""
    left_value = _evaluate(left, sample)
    right_value = _evaluate(right, sample)
    if left_value is None:
        return False
    if right_value is None:
        return False
    return left_value == right_value


def _atoms(expression: _Expr | None) -> cabc.Iterator[_Atom]:
    """Yield each comparison in *expression*."""
    if expression is None:
        return
    if isinstance(expression, _Atom):
        yield expression
        return
    yield from _atoms(expression.left)
    yield from _atoms(expression.right)


def _version_literals(
    expressions: tuple[_Expr | None, _Expr | None],
    requires_python: str | None,
) -> set[_Version]:
    """Return every release tuple a marker comparison or specifier names."""
    found: set[_Version] = set()
    for expression in expressions:
        for atom in _atoms(expression):
            found.update(_version_literal(atom))
    if requires_python:
        found.update(_specifier_literals(requires_python))
    return found


def _specifier_literals(text: str) -> set[_Version]:
    """Return the release literals a version specifier names."""
    found: set[_Version] = set()
    for match in _SPECIFIER_NUMBER.finditer(text):
        parsed = parse_version(match.group(0))
        if parsed is not None:
            found.add(parsed)
    return found


def _version_literal(atom: _Atom) -> set[_Version]:
    """Return the release literals compared with a Python version variable."""
    if not _mentions_version(atom):
        return set()
    found: set[_Version] = set()
    for operand in (atom.left, atom.right):
        if not isinstance(operand, _Literal):
            continue
        parsed = parse_version(operand.value.removesuffix(".*"))
        if parsed is not None:
            found.add(parsed)
    return found


def _mentions_version(atom: _Atom) -> bool:
    """Return whether a comparison names a Python version variable."""
    return any(_is_version_operand(operand) for operand in (atom.left, atom.right))


def _version_samples(literals: set[_Version]) -> list[_Version]:
    """Return full Python versions around every boundary *literals* name."""
    samples: set[_Version] = set(_BASE_VERSIONS)
    for literal in literals:
        samples.update(_literal_samples(literal))
    return sorted(samples)


def _literal_samples(literal: _Version) -> set[_Version]:
    """Return sample versions around one release literal."""
    padded = (*literal, 0, 0, 0)[:3]
    major, minor, patch = padded
    samples: set[_Version] = {
        padded,
        (major, minor, patch + 1),
        (major, minor + 1, 0),
        (major + 1, 0, 0),
    }
    if patch > 0:
        samples.add((major, minor, patch - 1))
    if minor > 0:
        samples.add((major, minor - 1, 0))
    elif major > 0:
        samples.add((major - 1, 0, 0))
    if len(literal) < 3:
        samples.add((major, minor, 1))
    return samples


def _python_domain(
    versions: list[_Version], requires_python: str | None
) -> list[_Version]:
    """Return the sampled versions *requires_python* admits."""
    if not requires_python or not requires_python.strip():
        return versions
    return [
        version
        for version in versions
        if satisfies(requires_python, _full_version(version), "uv") is not False
    ]


def _full_version(version: _Version) -> str:
    """Return a sampled version as its dotted full version."""
    return ".".join(str(part) for part in version)


def _minor_version(version: _Version) -> str:
    """Return the ``python_version`` value of a sampled full version."""
    padded = (*version, 0, 0)[:2]
    return f"{padded[0]}.{padded[1]}"


def _string_assignments(
    left: _Expr | None, right: _Expr | None
) -> list[dict[str, str]] | None:
    """Return the free string-variable assignments to test both markers over."""
    domains = _string_domains(left, right)
    if not domains:
        return [{}]
    assignments: list[dict[str, str]] = [{}]
    for name, literals in sorted(domains.items()):
        sentinel = _sentinel(name, literals)
        values = sorted(literals | {sentinel})
        if len(assignments) * len(values) > _MAX_ASSIGNMENTS:
            return None
        assignments = _extend_assignments(assignments, name, values)
    return assignments


def _extend_assignments(
    assignments: list[dict[str, str]], name: str, values: list[str]
) -> list[dict[str, str]]:
    """Return *assignments* with each *values* choice added for variable *name*."""
    return [
        {**assignment, name: value} for assignment in assignments for value in values
    ]


def _sentinel(name: str, literals: set[str]) -> str:
    """Return a value that none of *literals* equals."""
    value = f"\x00other:{name}"
    while value in literals:
        value += "\x00"
    return value


def _string_domains(left: _Expr | None, right: _Expr | None) -> dict[str, set[str]]:
    """Return each free string variable and the literals it is compared with."""
    domains: dict[str, set[str]] = {}
    for expression in (left, right):
        for atom in _atoms(expression):
            _record_string_domain(atom, domains)
    return domains


def _record_string_domain(atom: _Atom, domains: dict[str, set[str]]) -> None:
    """Add one comparison's string variables and literals to *domains*."""
    literals = [
        operand.value
        for operand in (atom.left, atom.right)
        if isinstance(operand, _Literal)
    ]
    for operand in (atom.left, atom.right):
        if not isinstance(operand, _Variable):
            continue
        if operand.name in _VERSION_VARIABLES:
            continue
        domains.setdefault(operand.name, set()).update(literals)


def _evaluate(expression: _Expr | None, sample: _Sample) -> bool | None:
    """Evaluate a parsed marker in *sample*, None when an operation is unknown."""
    if expression is None:
        return True
    if isinstance(expression, _Atom):
        return _evaluate_atom(expression, sample)
    left = _evaluate(expression.left, sample)
    right = _evaluate(expression.right, sample)
    if isinstance(expression, _And):
        return _combine_and((left, right))
    return _combine_or((left, right))


def _combine_and(values: tuple[bool | None, ...]) -> bool | None:
    """Return the three-valued conjunction of *values*."""
    if False in values:
        return False
    if None in values:
        return None
    return True


def _combine_or(values: tuple[bool | None, ...]) -> bool | None:
    """Return the three-valued disjunction of *values*."""
    if True in values:
        return True
    if None in values:
        return None
    return False


def _evaluate_atom(atom: _Atom, sample: _Sample) -> bool | None:
    """Evaluate one comparison, refusing operators it cannot model."""
    if _is_version_operand(atom.left):
        return _evaluate_version_left(atom, sample)
    if _is_version_operand(atom.right):
        return _evaluate_version_right(atom, sample)
    left = _operand_value(atom.left, sample)
    right = _operand_value(atom.right, sample)
    return _text_comparison(atom.operator, left, right)


def _evaluate_version_left(atom: _Atom, sample: _Sample) -> bool | None:
    """Evaluate a comparison whose left operand is a version variable."""
    right_operand = atom.right
    if not isinstance(right_operand, _Literal) and not _is_version_operand(
        right_operand
    ):
        return None
    left = _operand_value(atom.left, sample)
    right = _operand_value(right_operand, sample)
    return _version_comparison(atom.operator, left, right)


def _evaluate_version_right(atom: _Atom, sample: _Sample) -> bool | None:
    """Evaluate a literal-left comparison against a version variable."""
    if not isinstance(atom.left, _Literal):
        return None
    left = _operand_value(atom.left, sample)
    right = _operand_value(atom.right, sample)
    return _reversed_version_comparison(atom.operator, left, right)


def _reversed_version_comparison(
    operator: str, left: str | None, right: str | None
) -> bool | None:
    """Evaluate a literal-on-the-left comparison against a version variable."""
    match operator:
        case "<" | "<=" | ">" | ">=":
            return _version_comparison(_FLIPPED_OPERATORS[operator], right, left)
        case "==" | "!=" | "===":
            return _version_comparison(operator, right, left)
        case _:
            return None


def _operand_value(operand: _Operand, sample: _Sample) -> str | None:
    """Return the text of *operand* in *sample*."""
    if isinstance(operand, _Literal):
        return operand.value
    if operand.name == "python_version":
        return _minor_version(sample.version)
    if operand.name in {"python_full_version", "implementation_version"}:
        return _full_version(sample.version)
    return sample.values.get(operand.name)


def _is_version_operand(operand: _Operand) -> bool:
    """Return whether *operand* is a version-valued environment variable."""
    if not isinstance(operand, _Variable):
        return False
    return operand.name in _VERSION_VARIABLES


def _version_comparison(
    operator: str, left: str | None, right: str | None
) -> bool | None:
    """Evaluate an operator between two version-or-literal texts."""
    if left is None or right is None:
        return None
    if operator == "===":
        return left == right
    if right.endswith(".*") and operator in {"==", "!="}:
        return _wildcard_comparison(operator, left, right[:-2])
    if operator not in _VERSION_OPERATORS:
        return None
    return satisfies(f"{operator}{right}", left, "uv")


def _wildcard_comparison(operator: str, left: str, prefix_text: str) -> bool | None:
    """Compare *left* with a ``.x.*`` release prefix for `==` or `!=`."""
    prefix = parse_version(prefix_text)
    version = parse_version(left)
    if prefix is None or version is None:
        return None
    width = max(len(version), len(prefix))
    padded = version + (0,) * (width - len(version))
    matched = padded[: len(prefix)] == prefix
    return matched if operator == "==" else not matched


def _text_comparison(operator: str, left: str | None, right: str | None) -> bool | None:
    """Evaluate equality between string operands, refusing ordering or `in`."""
    if left is None or right is None:
        return None
    match operator:
        case "==" | "===":
            return left == right
        case "!=":
            return left != right
        case _:
            return None
