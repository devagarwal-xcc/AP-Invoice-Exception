"""The agent activity feed and notifications."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.deps import APStaff, SessionDep
from app.engine.state import AppNotification, FeedItem
from app.schemas.commands import Updated
from app.services import commands, workspace

router = APIRouter()


@router.get("/feed", response_model=list[FeedItem], summary="Agent activity feed (newest first)")
def read_feed(session: SessionDep, _: APStaff, limit: Annotated[int, Query(ge=1, le=80)] = 16) -> list[FeedItem]:
    return workspace.list_feed(session, limit)


@router.get("/notifications", response_model=list[AppNotification], summary="Notifications (newest first)")
def read_notifications(
    session: SessionDep, _: APStaff, unread: Annotated[bool, Query(description="Only unread")] = False
) -> list[AppNotification]:
    return workspace.list_notifications(session, unread)


@router.post("/notifications/read-all", response_model=Updated, summary="Mark every notification as read")
def mark_all_read(session: SessionDep, _: APStaff) -> Updated:
    return Updated(updated=commands.mark_all_notifications_read(session))


@router.post("/notifications/{notification_id}/read", status_code=204, summary="Mark one notification as read")
def mark_read(notification_id: str, session: SessionDep, _: APStaff) -> Response:
    if not commands.mark_notification_read(session, notification_id):
        raise HTTPException(404, f"Notification {notification_id} not found")
    return Response(status_code=204)
