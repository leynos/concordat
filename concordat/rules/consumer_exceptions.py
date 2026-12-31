"""Read the consumer-compatibility exceptions a repository declares in `.concordat`.

An exception covers one package and one clause:

```yaml
language:
  rust:
    consumer:
      exceptions:
        - package: example
          clause: FC-001
          reason: Why the package cannot meet the clause yet.
          issue: https://github.com/leynos/example/issues/1
          review_by: 2027-03-01
```

A block that is not the right shape is an operational error, as for the other
`language.rust` declarations. A missing or malformed field is not: the policy
reports the exception as invalid, so that the excepted clause reports too.
"""

from __future__ import annotations

import datetime as dt
import typing as typ

from concordat.errors import OperationalRuleError

from .rust_surfaces import CONCORDAT_FILENAME, rust_language_mapping

if typ.TYPE_CHECKING:
    import pathlib

OPERATION: typ.Final = "read-consumer-compatibility-facts"
FIELDS: typ.Final = ("package", "clause", "reason", "issue")


class ConsumerException(typ.TypedDict):
    """One declared exception, with an empty string for each absent field."""

    package: str
    clause: str
    reason: str
    issue: str
    review_by: str


def _error(message: str, checkout: pathlib.Path) -> OperationalRuleError:
    """Create a declaration error with a stable operation boundary."""
    return OperationalRuleError(
        message, operation=OPERATION, resource=checkout / CONCORDAT_FILENAME
    )


def _review_date(value: object) -> str:
    """Return the review date as `YYYY-MM-DD`, or "" when it is not a date."""
    match value:
        case dt.date():
            return value.strftime("%Y-%m-%d")
        case str():
            try:
                return dt.date.fromisoformat(value).isoformat()
            except ValueError:
                return ""
        case _:
            return ""


def _exception(entry: object, checkout: pathlib.Path) -> ConsumerException:
    """Return one declaration's fields."""
    if not isinstance(entry, dict):
        message = f"a consumer exception must be a mapping: {entry!r}"
        raise _error(message, checkout)
    mapping = typ.cast("dict[str, object]", entry)
    text = {
        key: value.strip() if isinstance(value := mapping.get(key), str) else ""
        for key in FIELDS
    }
    return {
        "package": text["package"],
        "clause": text["clause"],
        "reason": text["reason"],
        "issue": text["issue"],
        "review_by": _review_date(mapping.get("review_by")),
    }


def declared_exceptions(checkout: pathlib.Path) -> list[ConsumerException]:
    """Read the declared exceptions; a wrong shape is an operational error."""
    rust = rust_language_mapping(checkout)
    block = None if rust is None else rust.get("consumer")
    if block is None:
        return []
    if not isinstance(block, dict):
        message = "language.rust.consumer must be a mapping"
        raise _error(message, checkout)
    entries = typ.cast("dict[str, object]", block).get("exceptions")
    if entries is None:
        return []
    if not isinstance(entries, list):
        message = "language.rust.consumer.exceptions must be a list"
        raise _error(message, checkout)
    return [_exception(entry, checkout) for entry in typ.cast("list[object]", entries)]
