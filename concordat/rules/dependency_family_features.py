"""Read what a Cargo manifest's features and dependency tables request.

A Cargo edge is activated by more than the table it sits in: `[features]`
decides which optional dependencies a build includes, and a workspace member
adds its own `features` and `default-features` to the inherited ones. These
readings follow Cargo's own semantics rather than matching keywords, so the
activation facts a relationship is judged on match what a build does.
"""

from __future__ import annotations

from .dependency_family_facts import strings
from .dependency_family_shapes import mapping


def cargo_features(
    value: object, key: str, inherited: dict[str, object]
) -> tuple[list[str], bool]:
    """Return the features an edge requests and whether defaults stay on.

    A workspace member's `features` are added to the inherited ones and a
    member's `default-features = false` applies to the inherited dependency
    too, so both tables are read.

    Returns
    -------
    tuple[list[str], bool]
        The requested features and whether default features stay enabled.
    """
    table = mapping(value) or {}
    parent = mapping(inherited.get(key)) or {}
    features = sorted(
        set(strings(table.get("features"))) | set(strings(parent.get("features")))
    )
    default = table.get("default-features", parent.get("default-features", True))
    return features, default is not False


def feature_lanes(manifest: dict[str, object], key: str) -> tuple[list[str], bool]:
    """Return the project features that enable one optional dependency.

    Cargo's feature semantics are recorded as Cargo reads them, not as a
    textual keyword match:

    - a bare item or `dep:<key>` enables the dependency;
    - `<key>/<feature>` enables the dependency and one of its features;
    - `<key>?/<feature>` enables that feature only if another lane already
      enabled the dependency, so it does not enable the dependency itself;
    - an item naming another feature of this package enables that feature's
      own items, so activation is transitive (`default = ["legacy"]` with
      `legacy = ["dep:sha2"]` does put `sha2` in a default build);
    - Cargo also creates an implicit feature named after the optional
      dependency, unless some declared feature references it as `dep:<key>`.
      Enabling that implicit lane (`--features sha2`) builds the dependency.

    Returns
    -------
    tuple[list[str], bool]
        The feature lanes whose enabling activates the dependency, including
        the implicit one when Cargo creates it, and whether `default` is one
        of them.
    """
    features = _feature_items(manifest)
    lanes = {name for name in features if _enables(features, name, key)}
    if _implicit_lane(features, key):
        lanes.add(key)
    return sorted(lanes), "default" in lanes


def _implicit_lane(features: dict[str, list[str]], key: str) -> bool:
    """Return whether Cargo creates an implicit feature for the dependency.

    Cargo creates the implicit feature only when the dependency is optional,
    no `dep:<key>` item appears anywhere in `[features]`, and no declared
    feature already uses that name. An explicit `serde = []` therefore
    replaces the implicit lane and does not enable the dependency.

    Returns
    -------
    bool
        Whether Cargo creates the implicit feature for the dependency.
    """
    if key in features:
        return False
    return not any(
        item == f"dep:{key}" for items in features.values() for item in items
    )


def _feature_items(manifest: dict[str, object]) -> dict[str, list[str]]:
    """Return each declared feature and the items it lists."""
    features = mapping(manifest.get("features")) or {}
    return {str(name): strings(items) for name, items in features.items()}


def _enables(features: dict[str, list[str]], name: str, key: str) -> bool:
    """Return whether enabling feature *name* enables dependency *key*."""
    return any(
        _enables_dependency(item, key, features)
        for enabled in _feature_closure(features, name)
        for item in features.get(enabled, ())
    )


def _feature_closure(
    features: dict[str, list[str]], name: str, seen: set[str] | None = None
) -> set[str]:
    """Return *name* and every local feature enabling it reaches, transitively."""
    found = set() if seen is None else seen
    if name in found or name not in features:
        return found
    found.add(name)
    for item in features[name]:
        if _is_local_feature(features, item):
            _feature_closure(features, item, found)
    return found


def _is_local_feature(features: dict[str, list[str]], item: str) -> bool:
    """Return whether *item* names another feature of this package."""
    if "/" in item or item.startswith("dep:"):
        return False
    return item in features


def _enables_dependency(item: str, key: str, features: dict[str, list[str]]) -> bool:
    """Return whether one feature item enables dependency *key*."""
    if item == f"dep:{key}":
        return True
    if "/" in item:
        # A weak `key?/feature` only reaches into an already-enabled
        # dependency; a strong `key/feature` enables it.
        if item.startswith(f"{key}?"):
            return False
        return item.startswith(f"{key}/")
    # A bare item names a local feature when one exists, else the optional
    # dependency.
    return item == key and item not in features
