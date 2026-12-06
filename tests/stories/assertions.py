"""Small expect language for curioshelf story YAML (MechaHarness-shaped)."""

from __future__ import annotations

from typing import Any, Mapping


def lookup(observation: Mapping[str, Any], key: str) -> Any:
    cur: Any = observation
    for part in key.split("."):
        if isinstance(cur, Mapping) and part in cur:
            cur = cur[part]
        else:
            raise KeyError(key)
    return cur


def check_expect(observation: Mapping[str, Any], spec: Mapping[str, Any]) -> None:
    kind = spec.get("kind")
    # YAML may parse unquoted true/false as booleans — accept both.
    if kind is True:
        kind = "true"
    elif kind is False:
        kind = "false"
    if kind == "equals":
        actual = lookup(observation, str(spec["key"]))
        expected = spec["value"]
        if actual != expected:
            raise AssertionError(
                f"equals {spec['key']}: expected {expected!r}, got {actual!r}"
            )
        return
    if kind == "includes":
        actual = lookup(observation, str(spec["key"]))
        needle = spec["value"]
        if needle not in actual:
            raise AssertionError(
                f"includes {spec['key']}: {needle!r} not in {actual!r}"
            )
        return
    if kind == "contains":
        actual = lookup(observation, str(spec["key"]))
        needle = spec["value"]
        if isinstance(actual, str):
            ok = needle in actual
        else:
            ok = needle in actual
        if not ok:
            raise AssertionError(
                f"contains {spec['key']}: {needle!r} not in {actual!r}"
            )
        return
    if kind == "true":
        actual = lookup(observation, str(spec["key"]))
        if actual is not True:
            raise AssertionError(f"true {spec['key']}: got {actual!r}")
        return
    if kind == "false":
        actual = lookup(observation, str(spec["key"]))
        if actual is not False:
            raise AssertionError(f"false {spec['key']}: got {actual!r}")
        return
    if kind == "gte":
        actual = lookup(observation, str(spec["key"]))
        if not (actual >= spec["value"]):
            raise AssertionError(
                f"gte {spec['key']}: {actual!r} < {spec['value']!r}"
            )
        return
    if kind == "nonempty":
        actual = lookup(observation, str(spec["key"]))
        if actual is None or actual == "" or actual == [] or actual == {}:
            raise AssertionError(f"nonempty {spec['key']}: got {actual!r}")
        return
    raise ValueError(f"unknown expect kind {kind!r}")
