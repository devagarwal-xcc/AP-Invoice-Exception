"""Helpers for comparing Python output with the TypeScript fixtures."""

import json
from functools import cache
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


@cache
def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def drop_none(x):
    """JSON.stringify keeps null but drops undefined; compare both sides without null object values."""
    if isinstance(x, dict):
        return {k: drop_none(v) for k, v in x.items() if v is not None}
    if isinstance(x, list):
        return [drop_none(v) for v in x]
    return x


def first_difference(expected, actual, path="$"):
    """Path and values of the first difference, or None when equal."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        for k in sorted(set(expected) | set(actual)):
            if k not in expected or k not in actual:
                return f"{path}.{k}: expected {expected.get(k, '<missing>')!r}, got {actual.get(k, '<missing>')!r}"
            d = first_difference(expected[k], actual[k], f"{path}.{k}")
            if d:
                return d
        return None
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return f"{path}: expected {len(expected)} items, got {len(actual)}"
        for i, (e, a) in enumerate(zip(expected, actual, strict=True)):
            d = first_difference(e, a, f"{path}[{i}]")
            if d:
                return d
        return None
    if expected != actual:
        return f"{path}: expected {expected!r}, got {actual!r}"
    return None


def without_ids(items: list[dict]) -> list[dict]:
    """Drop the random uid() ids (audit, feed, notifications, threads and their messages)."""
    out = []
    for item in items:
        item = {k: v for k, v in item.items() if k != "id"}
        if isinstance(item.get("messages"), list):
            item["messages"] = without_ids(item["messages"])
        out.append(item)
    return out


RANDOM_ID_LISTS = ("audit", "feed", "notifications", "threads")


def comparable_state(state: dict) -> dict:
    state = drop_none(state)
    return {k: without_ids(v) if k in RANDOM_ID_LISTS else v for k, v in state.items()}
