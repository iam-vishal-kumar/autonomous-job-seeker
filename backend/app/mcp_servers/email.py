import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field

from app.mcp_servers.base import create_server, tool
from app.schemas.common import Output
from app.services import emails

KEY = "email"
server = create_server(KEY)


class EmailItem(Output):
    id: uuid.UUID
    sender: str
    subject: str
    snippet: str
    received_at: datetime
    category: str
    application_id: uuid.UUID | None


class EmailList(BaseModel):
    total: int
    emails: list[EmailItem]
    synced: dict | None = None


class DraftResult(BaseModel):
    draft_id: uuid.UUID
    status: str
    approval_id: uuid.UUID | None = None


class SendResult(BaseModel):
    outcome: Literal["sent", "already_sent"]
    message_id: str | None


@tool(server, KEY, title="Search recruitment emails", open_world=True)
def search_recruitment_emails(
    db, user,
    category: Literal["interview", "offer", "assessment", "rejection", "confirmation", "other"] | None = None,
    refresh: Annotated[bool, Field(description="Check the connected mailbox first")] = False,
    limit: Annotated[int, Field(ge=1, le=50)] = 20,
) -> EmailList:  # fmt: skip
    """List recruitment emails (sender, subject, preview) from the mailbox the user connected."""
    synced = emails.sync_messages(db, user.user_id) if refresh else None
    rows, total = emails.list_messages(db, user.user_id, category=category, page_size=limit)
    return EmailList(total=total, emails=[EmailItem.model_validate(m) for m in rows], synced=synced)


@tool(server, KEY, title="Draft email", idempotent=False)
def draft_email(
    db, user, to: EmailStr, subject: Annotated[str, Field(min_length=1, max_length=300)],
    body: Annotated[str, Field(min_length=1, max_length=10_000)], application_id: uuid.UUID | None = None,
    request_approval: Annotated[bool, Field(description="Also ask the user to approve sending it")] = False,
) -> DraftResult:  # fmt: skip
    """Save an email draft in CareerSync. It is never sent without the user's approval."""
    draft = emails.create_draft(
        db, user.user_id, to=to, subject=subject, body=body, application_id=application_id, generator="agent"
    )
    approval = (
        emails.request_approval(db, user.user_id, draft.id, run_id=user.run_id) if request_approval else None
    )
    return DraftResult(draft_id=draft.id, status=draft.status, approval_id=approval.id if approval else None)


@tool(server, KEY, title="Send approved email", idempotent=False, open_world=True, destructive=True)
def send_approved_email(db, user, draft_id: uuid.UUID) -> SendResult:
    """Send a draft the user has approved. Refuses without a matching, unused approval."""
    return SendResult(**emails.send_approved(db, user.user_id, draft_id))
