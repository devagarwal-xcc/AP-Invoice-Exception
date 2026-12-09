"""JSON exactly as the web app writes it (JSON.stringify of the TypeScript state).

TypeScript tells two kinds of "no value" apart, and the frontend code relies on it:
- ``field: T | null``: the key is always there, ``null`` when empty (``isClosed`` tests ``approval !== null``);
- ``field?: T``: the key is left out when empty (``fieldConfidence[k] === undefined`` means "not read").

Python models use ``None`` for both. ``ts_json`` keeps ``null`` for the fields TypeScript declares ``T | null`` (listed
below) and drops every other ``None``. tests/test_api_workspace.py checks the result against the TypeScript seed and
action fixtures key for key, so a field missing from this list fails there.
"""

from typing import Any

from pydantic import BaseModel

# Model class name → fields (Python names) that TypeScript declares as ``T | null`` (frontend/src/types.ts).
NULLABLE: dict[str, frozenset[str]] = {
    "MatchLine": frozenset(
        {"qty_po", "qty_grn", "price_po", "price_variance_pct", "price_variance_amt", "qty_variance"}
    ),
    "Classification": frozenset({"exception_type", "draft_email"}),
    "Invoice": frozenset({"po_no", "approval", "exception_type", "draft", "cls"}),
    "Extraction": frozenset({"detected_type"}),
}


def ts_json(value: Any) -> Any:
    if isinstance(value, BaseModel):
        keep_null = NULLABLE.get(type(value).__name__, frozenset())
        out: dict[str, Any] = {}
        for name, field in type(value).model_fields.items():
            v = getattr(value, name)
            if v is None and name not in keep_null:
                continue
            out[field.alias or name] = ts_json(v)
        return out
    if isinstance(value, dict):
        return {k: ts_json(v) for k, v in value.items() if v is not None}
    if isinstance(value, (list, tuple)):
        return [ts_json(v) for v in value]
    return value
