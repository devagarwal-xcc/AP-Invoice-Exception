"""Operations views for managers.

GET /llm/usage   model calls by task and outcome (tokens, latency) plus the most recent calls
"""
from fastapi import APIRouter
from sqlalchemy import desc, func, select

from ..config import settings
from ..deps import DB, require_roles
from ..models import LlmCall

router = APIRouter(tags=["admin"], dependencies=[require_roles("manager")])


@router.get("/llm/usage")
def llm_usage(db: DB, limit: int = 50):
    rows = db.execute(
        select(LlmCall.task, LlmCall.status, func.count(), func.coalesce(func.sum(LlmCall.input_tokens), 0), func.coalesce(func.sum(LlmCall.output_tokens), 0),
               func.coalesce(func.avg(LlmCall.latency_ms), 0)).group_by(LlmCall.task, LlmCall.status).order_by(LlmCall.task, LlmCall.status)
    ).all()
    recent = db.scalars(select(LlmCall).order_by(desc(LlmCall.id)).limit(min(max(limit, 1), 500)))
    return {
        "provider": settings.llm_provider,
        "model": settings.anthropic_model if settings.llm_provider == "anthropic" else "fake",
        "byTask": [{"task": t, "status": s, "calls": n, "inputTokens": int(i), "outputTokens": int(o), "avgLatencyMs": round(float(a))} for t, s, n, i, o, a in rows],
        "recent": [{"ts": c.ts, "task": c.task, "entity": c.entity, "model": c.model, "inputTokens": c.input_tokens, "outputTokens": c.output_tokens,
                    "latencyMs": c.latency_ms, "status": c.status, "detail": c.detail} for c in recent],
    }
