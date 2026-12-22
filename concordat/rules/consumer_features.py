"""Work out which features a package has and which a consumer check builds.

The `[package.metadata.df12.consumer]` table names feature sets to build and
internal features to leave out. A feature that enables an optional dependency,
directly or through another feature, must be one or the other, or the check
never resolves that dependency. This module follows Cargo's rules for what a
feature enables; it reads a decoded manifest and nothing else.
"""

from __future__ import annotations

import typing as typ

from .test_environment_types import strings, table

if typ.TYPE_CHECKING:
    import collections.abc as cabc

TABLE_KEYS: typ.Final = frozenset({
    "canary",
    "run",
    "no-default-features",
    "dependencies",
    "siblings",
    "internal-features",
    "feature-sets",
})
FEATURE_SET_KEYS: typ.Final = frozenset({
    "name",
    "features",
    "default-features",
    "canary",
})
INTERNAL_FEATURE_KEYS: typ.Final = frozenset({"name", "reason"})


def _tables(value: object) -> list[dict[str, object]]:
    """Return the tables in an array, ignoring anything else."""
    if not isinstance(value, list):
        return []
    return [table(item) for item in typ.cast("list[object]", value)]


def _optional_dependencies(manifest: dict[str, object]) -> set[str]:
    """Return the optional dependency names, target-specific ones included."""
    targets = table(manifest.get("target"))
    scopes = [manifest, *(table(target) for target in targets.values())]
    return {
        name
        for scope in scopes
        for section in ("dependencies", "build-dependencies")
        for name, spec in table(scope.get(section)).items()
        if table(spec).get("optional") is True
    }


def feature_graph(manifest: dict[str, object]) -> dict[str, list[str]]:
    """Return every feature of a package with what it enables.

    An optional dependency that no feature names as `dep:x` is also a feature
    of that name.

    Returns
    -------
    dict[str, list[str]]
        Feature name to the values Cargo would enable with it.
    """
    declared = {
        name: strings(value) for name, value in table(manifest.get("features")).items()
    }
    named = {
        value.removeprefix("dep:")
        for values in declared.values()
        for value in values
        if value.startswith("dep:")
    }
    implicit = {
        name: [f"dep:{name}"]
        for name in _optional_dependencies(manifest)
        if name not in named and name not in declared
    }
    return declared | implicit


def _enabled_dependency(
    value: str, graph: cabc.Mapping[str, list[str]], optional: set[str]
) -> bool:
    """Return whether one feature value switches an optional dependency on."""
    if value.startswith("dep:"):
        return value.removeprefix("dep:") in optional
    dependency, slash, _ = value.partition("/")
    # `x?/feature` is weak: it enables nothing unless something else does.
    if slash:
        return dependency in optional
    return value not in graph and value in optional


def _enabled_feature(value: str, optional: set[str]) -> str:
    """Return the name of the package's own feature one value may switch on."""
    name, slash, _ = value.partition("/")
    # `x/feature` enables the feature `x` only when `x` is an optional
    # dependency. In `x?/feature` the name is `x?`, which is never one.
    return name if not slash or name in optional else ""


def closure(
    names: cabc.Iterable[str],
    graph: cabc.Mapping[str, list[str]],
    optional: set[str],
) -> set[str]:
    """Return *names* with every feature of the package they enable.

    Returns
    -------
    set[str]
        The features built when *names* are.
    """
    found: set[str] = set()
    pending = [name for name in names if name in graph]
    while pending:
        name = pending.pop()
        if name in found:
            continue
        found.add(name)
        pending += [
            f for v in graph[name] if (f := _enabled_feature(v, optional)) in graph
        ]
    return found


class Exclusion(typ.TypedDict):
    """A feature the consumer check does not build, and why."""

    feature: str
    reason: str


class FeatureFacts(typ.TypedDict):
    """What one consumer table says about its package's features."""

    features: list[str]
    set_features: list[str]
    exclusions: list[Exclusion]
    uncovered: list[str]
    unknown_keys: list[str]


def _unknown_keys(consumer: dict[str, object]) -> list[str]:
    """Return each key the table holds that neither reader knows."""
    found = [key for key in consumer if key not in TABLE_KEYS]
    for label, known in (
        ("feature-sets", FEATURE_SET_KEYS),
        ("internal-features", INTERNAL_FEATURE_KEYS),
    ):
        found += [
            f"{label}.{key}"
            for entry in _tables(consumer.get(label))
            for key in entry
            if key not in known
        ]
    return sorted(set(found))


def _exclusion(entry: dict[str, object]) -> Exclusion:
    """Return one internal feature, with "" for an absent name or reason."""
    name, reason = entry.get("name"), entry.get("reason")
    return {
        "feature": name if isinstance(name, str) else "",
        "reason": reason.strip() if isinstance(reason, str) else "",
    }


def _reaches_optional(
    name: str, graph: cabc.Mapping[str, list[str]], optional: set[str]
) -> bool:
    """Return whether building one feature resolves an optional dependency."""
    return any(
        _enabled_dependency(value, graph, optional)
        for enabled in closure([name], graph, optional)
        for value in graph[enabled]
    )


def _listed_features(consumer: dict[str, object]) -> list[str]:
    """Return every feature that any feature set names."""
    return [
        name
        for entry in _tables(consumer.get("feature-sets"))
        for name in strings(entry.get("features"))
    ]


def _no_facts() -> FeatureFacts:
    """Return the evidence for a package with no table: nothing to judge."""
    return {
        "features": [],
        "set_features": [],
        "exclusions": [],
        "uncovered": [],
        "unknown_keys": [],
    }


def feature_facts(
    manifest: dict[str, object], consumer: dict[str, object] | None
) -> FeatureFacts:
    """Return the feature evidence for one package.

    Default features are always checked, so what `default` enables is built
    without being listed, as is what a listed feature enables.

    Parameters
    ----------
    manifest:
        The decoded Cargo manifest.
    consumer:
        Its `[package.metadata.df12.consumer]` table, or None when it has none.

    Returns
    -------
    FeatureFacts
        Empty lists when there is no table: there is then nothing to judge.
    """
    if consumer is None:
        return _no_facts()
    graph = feature_graph(manifest)
    optional = _optional_dependencies(manifest)
    listed = _listed_features(consumer)
    exclusions = [_exclusion(e) for e in _tables(consumer.get("internal-features"))]
    accounted = closure(["default", *listed], graph, optional) | {
        e["feature"] for e in exclusions
    }
    return {
        "features": sorted(graph),
        "set_features": sorted(set(listed)),
        "exclusions": exclusions,
        "uncovered": sorted(
            name
            for name in graph
            if name not in accounted and _reaches_optional(name, graph, optional)
        ),
        "unknown_keys": _unknown_keys(consumer),
    }
