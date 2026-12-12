"""Pure policy logic: layering, locks and merging. No I/O lives here.

Layers are applied from most general (org) to most specific (groups by priority).
Merge rules mirror Claude Code's own drop-in semantics so admins meet no surprises:

* objects merge key by key,
* lists are combined with duplicates removed,
* scalars from a later layer replace earlier ones,
* a path locked by an earlier layer cannot be changed by any later layer.
"""

from __future__ import annotations

import copy
import enum
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

type Settings = dict[str, Any]

# Keys a computed policy must never contain: the bootstrap file owns them.
FORBIDDEN_KEYS: frozenset[str] = frozenset({"policyHelper"})


class ScopeType(enum.StrEnum):
    ORG = "org"
    GROUP = "group"


@dataclass(frozen=True, slots=True)
class PolicyLayer:
    scope_type: ScopeType
    scope_name: str
    settings: Settings
    locks: frozenset[str] = frozenset()
    priority: int = 0
    version: int = 0

    @property
    def label(self) -> str:
        return f"{self.scope_type}:{self.scope_name}@v{self.version}"


@dataclass(frozen=True, slots=True)
class IgnoredChange:
    path: str
    layer: str
    locked_by: str


@dataclass(slots=True)
class MergeResult:
    settings: Settings = field(default_factory=dict)
    ignored: list[IgnoredChange] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)


def order_layers(layers: Iterable[PolicyLayer]) -> list[PolicyLayer]:
    """Org first, then groups by ascending priority (name breaks ties deterministically)."""
    rank = {ScopeType.ORG: 0, ScopeType.GROUP: 1}
    return sorted(
        layers, key=lambda layer: (rank[layer.scope_type], layer.priority, layer.scope_name)
    )


def merge_layers(layers: Sequence[PolicyLayer]) -> MergeResult:
    """Merge already-ordered layers into one effective settings document."""
    result = MergeResult()
    locks: dict[str, str] = {}
    for layer in layers:
        _merge_into(
            result.settings, layer.settings, prefix="", layer=layer, locks=locks, result=result
        )
        for path in layer.locks:
            locks.setdefault(path, layer.label)
        result.sources.append(layer.label)
    return result


def find_lock_conflicts(settings: Mapping[str, Any], locks: Iterable[str]) -> list[str]:
    """Paths in ``settings`` that a lower layer may not set because of ``locks``."""
    lock_set = set(locks)
    return [path for path in _leaf_paths(settings) if _lock_for(path, lock_set) is not None]


def find_forbidden_keys(settings: Mapping[str, Any]) -> list[str]:
    return sorted(FORBIDDEN_KEYS.intersection(settings))


def _merge_into(
    target: Settings,
    source: Mapping[str, Any],
    *,
    prefix: str,
    layer: PolicyLayer,
    locks: Mapping[str, str],
    result: MergeResult,
) -> None:
    for key, value in source.items():
        path = f"{prefix}{key}"
        locked_by = _lock_for(path, locks)
        if locked_by is None and not isinstance(value, Mapping):
            # Replacing a whole object would wipe locked children too.
            locked_by = next(
                (by for lock, by in locks.items() if lock.startswith(f"{path}.")), None
            )
        if locked_by is not None:
            result.ignored.append(IgnoredChange(path=path, layer=layer.label, locked_by=locked_by))
            continue

        current = target.get(key)
        if isinstance(value, Mapping) and isinstance(current, dict):
            _merge_into(current, value, prefix=f"{path}.", layer=layer, locks=locks, result=result)
        elif isinstance(value, Mapping):
            target[key] = {}
            _merge_into(
                target[key], value, prefix=f"{path}.", layer=layer, locks=locks, result=result
            )
        elif isinstance(value, list) and isinstance(current, list):
            target[key] = _union(current, value)
        else:
            target[key] = copy.deepcopy(value)


def _lock_for(path: str, locks: Mapping[str, str] | set[str]) -> str | None:
    """Return who locked ``path`` (itself or an ancestor), if anyone did."""
    for lock in locks:
        if path == lock or path.startswith(f"{lock}."):
            return locks[lock] if isinstance(locks, Mapping) else lock
    return None


def _union(first: list[Any], second: list[Any]) -> list[Any]:
    merged = copy.deepcopy(first)
    for item in second:
        if item not in merged:
            merged.append(copy.deepcopy(item))
    return merged


def _leaf_paths(settings: Mapping[str, Any], prefix: str = "") -> Iterable[str]:
    for key, value in settings.items():
        path = f"{prefix}{key}"
        if isinstance(value, Mapping) and value:
            yield from _leaf_paths(value, f"{path}.")
        else:
            yield path
