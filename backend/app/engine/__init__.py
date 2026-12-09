"""Deterministic rule engine (3-way match, duplicate check, classify, role policy).

Ported from frontend/src/agent/engine.ts and proven identical by tests/test_engine_parity.py.
Pure functions: no I/O, no database, no LLM. The agent can only propose, hold or escalate. It never pays.
"""

from app.engine.classify import AgentContext, classify, confidence_level, tolerance_note
from app.engine.defaults import DEFAULT_TEMPLATES, MERGE_FIELDS, PEOPLE, default_settings
from app.engine.duplicate import DuplicateResult, detect_duplicate
from app.engine.match import three_way_match
from app.engine.policy import (
    TEMPLATE_FOR,
    age_hours,
    amount_usd,
    credit_usd,
    discount_captured_usd,
    is_closed,
    is_open,
    parse_discount,
    primary_action,
    priority,
    sla_level,
    status_label,
)
from app.engine.templates import build_draft, merge_fields, render_template

__all__ = [
    "DEFAULT_TEMPLATES",
    "MERGE_FIELDS",
    "PEOPLE",
    "TEMPLATE_FOR",
    "AgentContext",
    "DuplicateResult",
    "age_hours",
    "amount_usd",
    "build_draft",
    "classify",
    "confidence_level",
    "credit_usd",
    "default_settings",
    "detect_duplicate",
    "discount_captured_usd",
    "is_closed",
    "is_open",
    "merge_fields",
    "parse_discount",
    "primary_action",
    "priority",
    "render_template",
    "sla_level",
    "status_label",
    "three_way_match",
    "tolerance_note",
]
