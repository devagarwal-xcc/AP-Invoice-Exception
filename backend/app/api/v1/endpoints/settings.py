"""The rules the agent follows, and reference data for creating invoices.

Changing a rule or a template is for the AP Manager. Every change is audited (under ``RULES``) and re-runs the
agent on all open, unlocked invoices at once, so the queue reflects the new rules immediately.
"""

from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.commands import IdempotencyKey, notice, send, signature
from app.api.deps import APStaff, Manager, NowDep, SessionDep
from app.db.state_io import load_catalog, load_settings
from app.engine import actions
from app.engine.models import EmailTemplate, Settings
from app.engine.state import Catalog
from app.schemas.commands import (
    Reclassification,
    SettingsChangeResult,
    SettingsUpdate,
    TemplateChangeResult,
    TemplateUpdate,
)
from app.services import commands

router = APIRouter()

TemplateKey = Literal["price", "qty", "grn", "po", "duplicate"]


@router.get("/settings", response_model=Settings, summary="Agent rules: tolerances, thresholds, autonomy, templates")
def read_settings(session: SessionDep, _: APStaff) -> Settings:
    return load_settings(session)


@router.patch(
    "/settings",
    response_model=SettingsChangeResult,
    summary="Change rules (manager); open invoices are re-classified at once",
)
def update_settings(
    body: SettingsUpdate, request: Request, session: SessionDep, now: NowDep, user: Manager, key: IdempotencyKey
) -> JSONResponse:
    patch = body.model_dump(exclude_none=True, exclude={"label"})

    def act(s):
        changes = {k: v for k, v in patch.items() if getattr(s.settings, k) != v}
        label = body.label or commands.settings_label(changes) or "rules"
        return actions.update_settings(s, patch, label, user.role, now)

    def respond(_s, state, o: actions.Outcome) -> SettingsChangeResult:
        return SettingsChangeResult(
            notice=notice(o),
            changed=o.extra["changed"],
            reclassify=Reclassification.model_validate(o.extra["reclassify"].to_json()),
            settings=state.settings,
        )

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=signature(request, body),
            action=act,
            respond=respond,
        )
    )


@router.put(
    "/settings/templates/{template_key}",
    response_model=TemplateChangeResult,
    summary="Replace an email template (manager); open, unedited drafts that use it are refreshed",
)
def update_template(
    template_key: TemplateKey,
    body: TemplateUpdate,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: Manager,
    key: IdempotencyKey,
) -> JSONResponse:
    tpl = EmailTemplate(name=body.name, subject=body.subject, body=body.body)

    def respond(_s, state, o: actions.Outcome) -> TemplateChangeResult:
        return TemplateChangeResult(notice=notice(o), refreshed=o.extra["refreshed"], settings=state.settings)

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=signature(request, body),
            action=lambda s: actions.update_template(s, template_key, tpl, user.role, now),
            respond=respond,
        )
    )


@router.get("/catalog", response_model=Catalog, summary="Supplier defaults and demo invoice templates")
def read_catalog(session: SessionDep, _: APStaff) -> Catalog:
    return load_catalog(session)
