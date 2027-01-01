"""Email, connected accounts, interviews, notifications and analytics."""

import uuid
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Query, Response
from fastapi.responses import RedirectResponse
from pydantic import AwareDatetime
from sqlalchemy import func, select

from app.api.deps import CurrentUser, Db, Expensive, PageNumber, PageSize
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import now
from app.integrations import oauth
from app.models import Notification, OAuthConnection
from app.schemas.applications import ApprovalOut
from app.schemas.common import Page
from app.schemas.misc import (
    AnswerIn,
    ChartsOut,
    ConnectionOut,
    EmailDraftIn,
    EmailDraftOut,
    EmailDraftUpdate,
    EmailMessageOut,
    FollowUpIn,
    InterviewIn,
    InterviewOut,
    InterviewUpdate,
    MockIn,
    MockOut,
    NotificationOut,
    NotificationPage,
    SummaryOut,
    TaskOut,
)
from app.services import analytics, emails, interviews, notifications

email_router = APIRouter(prefix="/email", tags=["email"])
integration_router = APIRouter(prefix="/integrations", tags=["integrations"])
interview_router = APIRouter(prefix="/interviews", tags=["interviews"])
notification_router = APIRouter(prefix="/notifications", tags=["notifications"])
analytics_router = APIRouter(prefix="/analytics", tags=["analytics"])


# --- email ---------------------------------------------------------------------------


@email_router.get("/messages")
def list_messages(
    user: CurrentUser, db: Db, category: str | None = None, page: PageNumber = 1, page_size: PageSize = 20
) -> Page[EmailMessageOut]:
    rows, total = emails.list_messages(db, user.id, category=category, page=page, page_size=page_size)
    return Page(items=rows, total=total, page=page, page_size=page_size)


@email_router.post("/sync", dependencies=[Expensive])
def sync(user: CurrentUser, db: Db) -> dict:
    """Look for recruitment email in the connected mailbox. Stores sender, subject and preview only."""
    return emails.sync_messages(db, user.id)


@email_router.get("/drafts")
def list_drafts(user: CurrentUser, db: Db) -> list[EmailDraftOut]:
    return emails.list_drafts(db, user.id)


@email_router.post("/drafts", status_code=201)
def create_draft(body: EmailDraftIn, user: CurrentUser, db: Db) -> EmailDraftOut:
    return emails.create_draft(
        db,
        user.id,
        to=body.to_address,
        subject=body.subject,
        body=body.body,
        application_id=body.application_id,
    )


@email_router.post("/drafts/follow-up", status_code=201, dependencies=[Expensive])
def write_follow_up(body: FollowUpIn, user: CurrentUser, db: Db) -> EmailDraftOut:
    return emails.write_follow_up(db, user.id, body.application_id, body.to_address, body.purpose)


@email_router.patch("/drafts/{draft_id}")
def update_draft(draft_id: uuid.UUID, body: EmailDraftUpdate, user: CurrentUser, db: Db) -> EmailDraftOut:
    return emails.update_draft(db, user.id, draft_id, body.model_dump(exclude_none=True))


@email_router.delete("/drafts/{draft_id}", status_code=204)
def delete_draft(draft_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    emails.delete_draft(db, user.id, draft_id)


@email_router.post("/drafts/{draft_id}/save-to-mailbox")
def save_to_mailbox(draft_id: uuid.UUID, user: CurrentUser, db: Db) -> EmailDraftOut:
    """Put it in your own Drafts folder. Nothing is sent."""
    return emails.save_to_mailbox(db, user.id, draft_id)


@email_router.post("/drafts/{draft_id}/request-approval", status_code=201)
def request_send(draft_id: uuid.UUID, user: CurrentUser, db: Db) -> ApprovalOut:
    return emails.request_approval(db, user.id, draft_id)


# --- connected accounts -----------------------------------------------------------------


@integration_router.get("")
def list_integrations(user: CurrentUser, db: Db) -> list[ConnectionOut]:
    saved = {
        c.provider: c for c in db.scalars(select(OAuthConnection).where(OAuthConnection.user_id == user.id))
    }
    result = []
    for key, provider in oauth.providers().items():
        connection, configured = saved.get(key), all(oauth.credentials(key))
        prefix = key.upper()
        result.append(ConnectionOut(
            key=key, name=provider.name, configured=configured,
            connected=bool(connection and connection.status == "connected"),
            account_email=connection.account_email if connection else None, status=connection.status if connection else None,
            last_error=connection.last_error if connection else None,
            setup=None if configured else f"Set {prefix}_CLIENT_ID and {prefix}_CLIENT_SECRET on the server, with redirect "
                                          f"address {oauth.redirect_uri(key)}",
        ))  # fmt: skip
    return result


@integration_router.post("/{key}/connect")
def connect(key: str, user: CurrentUser, response: Response) -> dict[str, str]:
    """Returns the provider's sign-in page address. The browser must go there itself."""
    url, browser = oauth.begin(user.id, key)
    response.set_cookie("careersync_oauth", browser, max_age=600, path="/api/v1/integrations", httponly=True,
                        secure=get_settings().cookie_secure, samesite="lax")  # fmt: skip
    return {"url": url}


@integration_router.get("/{key}/callback", include_in_schema=False)
def callback(
    key: str,
    db: Db,
    state: str = "",
    code: str = "",
    error: str = "",
    careersync_oauth: Annotated[str | None, Cookie()] = None,
):
    """The provider sends the browser back here."""
    result = {"tab": "integrations", "provider": key}
    if error or not code:
        result["error"] = "The sign-in was cancelled"
    else:
        try:
            oauth.finish(db, key, state, code, careersync_oauth)
            db.commit()
            result["connected"] = "1"
        except AppError as exc:
            db.rollback()
            result["error"] = exc.message
    target = RedirectResponse(
        f"{get_settings().frontend_url.rstrip('/')}/settings?{urlencode(result)}", status_code=303
    )
    target.delete_cookie("careersync_oauth", path="/api/v1/integrations")
    return target


@integration_router.delete("/{key}", status_code=204)
def disconnect(key: str, user: CurrentUser, db: Db) -> None:
    """Delete the stored tokens. Access can also be removed in the Google or Microsoft account settings."""
    oauth.get_provider(key)
    connection = db.scalar(
        select(OAuthConnection).where(OAuthConnection.user_id == user.id, OAuthConnection.provider == key)
    )
    if connection:
        db.delete(connection)


# --- interviews --------------------------------------------------------------------------


@interview_router.get("")
def list_interviews(user: CurrentUser, db: Db, upcoming_only: bool = False) -> list[InterviewOut]:
    return interviews.list_interviews(db, user.id, upcoming_only=upcoming_only)


@interview_router.post("", status_code=201)
def create_interview(body: InterviewIn, user: CurrentUser, db: Db) -> InterviewOut:
    return interviews.create_interview(db, user.id, body.model_dump())


@interview_router.get("/availability")
def availability(user: CurrentUser, db: Db, start: AwareDatetime, end: AwareDatetime) -> dict:
    """Busy times in the connected calendar."""
    return interviews.availability(db, user.id, start, end)


@interview_router.get("/mock")
def list_mocks(user: CurrentUser, db: Db) -> list[MockOut]:
    return interviews.list_mock_interviews(db, user.id)


@interview_router.post("/mock", status_code=201, dependencies=[Expensive])
def start_mock(body: MockIn, user: CurrentUser, db: Db) -> MockOut:
    return interviews.start_mock(db, user.id, job_id=body.job_id, role=body.role, count=body.questions)


@interview_router.get("/mock/{mock_id}")
def get_mock(mock_id: uuid.UUID, user: CurrentUser, db: Db) -> MockOut:
    return interviews.get_mock(db, user.id, mock_id)


@interview_router.post("/mock/{mock_id}/answer", dependencies=[Expensive])
def answer(mock_id: uuid.UUID, body: AnswerIn, user: CurrentUser, db: Db) -> MockOut:
    return interviews.answer_question(db, user.id, mock_id, body.question, body.answer)


@interview_router.post("/mock/{mock_id}/finish", dependencies=[Expensive])
def finish(mock_id: uuid.UUID, user: CurrentUser, db: Db) -> MockOut:
    return interviews.finish_mock(db, user.id, mock_id)


@interview_router.patch("/{interview_id}")
def update_interview(
    interview_id: uuid.UUID, body: InterviewUpdate, user: CurrentUser, db: Db
) -> InterviewOut:
    changes = {
        k: v
        for k, v in body.model_dump(exclude_unset=True).items()
        if v is not None or k in ("location", "notes")
    }
    return interviews.update_interview(db, user.id, interview_id, changes)


@interview_router.delete("/{interview_id}", status_code=204)
def delete_interview(interview_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    interviews.delete_interview(db, user.id, interview_id)


@interview_router.post("/{interview_id}/calendar", dependencies=[Expensive])
def add_to_calendar(interview_id: uuid.UUID, user: CurrentUser, db: Db) -> InterviewOut:
    """Create or update the event in the connected calendar. Marked as synced only after the provider confirms."""
    return interviews.sync_to_calendar(db, user.id, interview_id)


# --- notifications and reminders -------------------------------------------------------------


@notification_router.get("")
def list_notifications(
    user: CurrentUser, db: Db, unread_only: bool = False, page: PageNumber = 1, page_size: PageSize = 20
) -> NotificationPage:
    rows, total = notifications.list_notifications(
        db, user.id, unread_only=unread_only, page=page, page_size=page_size
    )
    unread = db.scalar(select(func.count(Notification.id)).where(
        Notification.user_id == user.id, Notification.read_at.is_(None), Notification.due_at <= now())) or 0  # fmt: skip
    return NotificationPage(items=rows, total=total, unread=unread, page=page, page_size=page_size)


@notification_router.get("/reminders")
def reminders(user: CurrentUser, db: Db) -> list[NotificationOut]:
    return notifications.upcoming(db, user.id)


@notification_router.post("/read")
def mark_all_read(user: CurrentUser, db: Db) -> dict[str, int]:
    return {"updated": notifications.mark_read(db, user.id)}


@notification_router.post("/{notification_id}/read")
def mark_read(notification_id: uuid.UUID, user: CurrentUser, db: Db) -> dict[str, int]:
    return {"updated": notifications.mark_read(db, user.id, notification_id)}


@notification_router.post("/{notification_id}/complete", status_code=204)
def complete(notification_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    notifications.complete_reminder(db, user.id, notification_id)


# --- analytics ----------------------------------------------------------------------------------


@analytics_router.get("/summary")
def summary(user: CurrentUser, db: Db) -> SummaryOut:
    return analytics.summary(db, user.id)


@analytics_router.get("/charts")
def charts(user: CurrentUser, db: Db, days: Annotated[int, Query(ge=7, le=90)] = 30) -> ChartsOut:
    return analytics.charts(db, user.id, days)


@analytics_router.get("/activity")
def activity(user: CurrentUser, db: Db, limit: Annotated[int, Query(ge=1, le=50)] = 12) -> list[TaskOut]:
    return analytics.recent_activity(db, user.id, limit)
