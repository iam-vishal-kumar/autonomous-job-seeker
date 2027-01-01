"""Recruitment email: reading with permission, drafting, and sending only after approval."""

import re
import uuid
from datetime import timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai import client as ai
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound, UpstreamError
from app.core.security import now
from app.integrations.mail_calendar import IncomingEmail, open_account, sender_domain
from app.integrations.oauth import connection_for
from app.models import AgentApproval, Application, ApprovalKind, ApprovalStatus, EmailDraft, EmailMessage
from app.services import profile as profiles
from app.services.applications import _digest, get_application
from app.services.facts import unsupported
from app.services.notifications import notify

SEARCH_TERMS = [
    "interview",
    "your application",
    "applying",
    "recruiter",
    "assessment",
    "job offer",
    "hiring team",
]
_CATEGORIES = (
    ("rejection", r"unfortunately|not (?:be )?moving forward|other candidates|regret to inform|not selected|decided not to"),
    ("offer", r"offer letter|pleased to offer|job offer|extend (?:you )?an offer"),
    ("assessment", r"assessment|coding (?:test|challenge)|take-?home|hackerrank|codility|online test"),
    ("interview", r"interview|schedule a call|phone screen|availability for a"),
    ("confirmation", r"received your application|thank(?:s| you) for (?:applying|your application|your interest)|application (?:was )?received"),
)  # fmt: skip


def categorize(subject: str, snippet: str) -> str:
    text = f"{subject} {snippet}".lower()
    return next((name for name, pattern in _CATEGORIES if re.search(pattern, text)), "other")


def _match_application(message: IncomingEmail, applications: list[Application]) -> uuid.UUID | None:
    domain = re.sub(r"[^a-z0-9]", "", sender_domain(message.sender))
    text = f"{message.sender} {message.subject} {message.snippet}".lower()
    for app in applications:
        company = app.job.company.lower().strip()
        squashed = re.sub(r"[^a-z0-9]", "", company)
        if len(squashed) >= 4 and squashed in domain or re.search(rf"\b{re.escape(company)}\b", text):
            return app.id
    return None


def sync_messages(
    db: Session, user_id: uuid.UUID, *, days: int = 30, limit: int = 40, transport=None
) -> dict:
    """Copy headers and previews of recruitment emails. Full message bodies are never stored."""
    with open_account(db, user_id, transport=transport) as account:
        provider = account.provider
        messages = account.search_mail(SEARCH_TERMS, days, limit)
    applications = list(db.scalars(select(Application).where(Application.user_id == user_id)))
    added = 0
    for m in messages:
        category, application_id = categorize(m.subject, m.snippet), _match_application(m, applications)
        created = db.execute(
            insert(EmailMessage)
            .values(id=uuid.uuid4(), user_id=user_id, provider=provider, provider_message_id=m.id, sender=m.sender[:500],
                    subject=m.subject[:500], snippet=m.snippet[:1000], received_at=m.received_at, category=category,
                    application_id=application_id)
            .on_conflict_do_nothing(index_elements=["user_id", "provider", "provider_message_id"])
            .returning(EmailMessage.id)
        ).first() is not None  # fmt: skip
        added += created
        if created and category in ("interview", "offer", "assessment", "rejection"):
            notify(db, user_id, "email", f"{category.title()} email: {m.subject[:120]}", body=m.sender,
                   link="/applications?tab=email", application_id=application_id, dedupe_key=f"email:{provider}:{m.id}")  # fmt: skip
    db.flush()
    return {"checked": len(messages), "added": added, "provider": provider}


def list_messages(
    db: Session, user_id: uuid.UUID, *, category: str | None = None, page: int = 1, page_size: int = 20
):
    conditions = [EmailMessage.user_id == user_id]
    if category:
        conditions.append(EmailMessage.category == category)
    total = db.scalar(select(func.count(EmailMessage.id)).where(*conditions)) or 0
    query = select(EmailMessage).where(*conditions).order_by(EmailMessage.received_at.desc())
    return list(db.scalars(query.limit(page_size).offset((page - 1) * page_size))), total


def list_drafts(db: Session, user_id: uuid.UUID) -> list[EmailDraft]:
    return list(
        db.scalars(
            select(EmailDraft)
            .where(EmailDraft.user_id == user_id)
            .order_by(EmailDraft.updated_at.desc())
            .limit(100)
        )
    )


def get_draft(db: Session, user_id: uuid.UUID, draft_id: uuid.UUID, *, lock: bool = False) -> EmailDraft:
    query = select(EmailDraft).where(EmailDraft.id == draft_id, EmailDraft.user_id == user_id)
    draft = db.scalar(query.with_for_update().execution_options(populate_existing=True) if lock else query)
    if draft is None:
        raise NotFound("Email draft not found")
    return draft


def create_draft(db: Session, user_id: uuid.UUID, *, to: str, subject: str, body: str,
                 application_id: uuid.UUID | None = None, generator: str = "user") -> EmailDraft:  # fmt: skip
    if application_id:
        get_application(db, user_id, application_id)
    draft = EmailDraft(user_id=user_id, to_address=to, subject=" ".join(subject.split())[:300], body=body,
                       application_id=application_id, generator=generator, status="draft")  # fmt: skip
    db.add(draft)
    db.flush()
    return draft


def update_draft(db: Session, user_id: uuid.UUID, draft_id: uuid.UUID, changes: dict) -> EmailDraft:
    draft = get_draft(db, user_id, draft_id, lock=True)
    if draft.status not in ("draft", "failed"):
        raise Conflict("Only unsent drafts can be edited")
    for name, value in changes.items():
        setattr(draft, name, " ".join(value.split()) if name == "subject" else value)
    draft.status = "draft"
    db.flush()
    return draft


def delete_draft(db: Session, user_id: uuid.UUID, draft_id: uuid.UUID) -> None:
    draft = get_draft(db, user_id, draft_id, lock=True)
    if draft.status == "sent":
        raise Conflict("Sent emails are kept for your records")
    db.delete(draft)
    db.flush()


def _payload(draft: EmailDraft) -> dict:
    return {"to": draft.to_address, "subject": draft.subject, "body": draft.body, "provider": draft.provider}


def request_approval(
    db: Session, user_id: uuid.UUID, draft_id: uuid.UUID, *, run_id: uuid.UUID | None = None
) -> AgentApproval:
    draft = get_draft(db, user_id, draft_id, lock=True)
    if draft.status not in ("draft", "failed"):
        raise Conflict("This email is already waiting for approval or was sent")
    connection = connection_for(db, user_id)
    draft.provider, draft.status = connection.provider, "pending_approval"
    payload = _payload(draft)
    approval = AgentApproval(
        user_id=user_id, run_id=run_id, kind=ApprovalKind.SEND_EMAIL, email_draft_id=draft.id,
        payload={**payload, "from": connection.account_email}, payload_hash=_digest(payload),
        expires_at=now() + timedelta(days=get_settings().approval_expiry_days),
    )  # fmt: skip
    db.add(approval)
    db.flush()
    notify(db, user_id, "approval", f"Approve an email to {draft.to_address}", body=draft.subject,
           link="/applications?tab=approvals", dedupe_key=f"approval:{approval.id}")  # fmt: skip
    return approval


def save_to_mailbox(db: Session, user_id: uuid.UUID, draft_id: uuid.UUID, transport=None) -> EmailDraft:
    """Put the draft in the user's own Drafts folder. Nothing is sent."""
    draft = get_draft(db, user_id, draft_id)
    with open_account(db, user_id, transport=transport) as account:
        draft.provider_message_id = account.create_draft(draft.to_address, draft.subject, draft.body)
        draft.provider = account.provider
    db.flush()
    return draft


def send_approved(db: Session, user_id: uuid.UUID, draft_id: uuid.UUID, transport=None) -> dict:
    """Send an approved email once. The approval is spent before the provider is called."""
    draft = get_draft(db, user_id, draft_id, lock=True)
    if draft.status == "sent":
        return {"outcome": "already_sent", "message_id": draft.provider_message_id}
    approval = db.scalar(
        select(AgentApproval)
        .where(AgentApproval.email_draft_id == draft.id, AgentApproval.status == ApprovalStatus.APPROVED,
               AgentApproval.user_id == user_id)
        .order_by(AgentApproval.decided_at.desc()).limit(1).with_for_update()
    )  # fmt: skip
    if approval is None:
        raise Conflict("This email has not been approved", code="approval_required")
    if approval.used_at:
        raise Conflict("This approval has already been used. Request a new one.", code="approval_used")
    if approval.expires_at < now():
        raise Conflict("The approval has expired. Request a new one.", code="approval_expired")
    if _digest(_payload(draft)) != approval.payload_hash:
        draft.status = "draft"
        db.commit()
        raise Conflict("The email changed after you approved it. Approve it again.", code="approval_stale")
    approval.used_at = now()
    to, subject, body, provider = draft.to_address, draft.subject, draft.body, draft.provider
    db.commit()
    try:
        with open_account(db, user_id, provider, transport) as account:
            message_id = account.send_mail(to, subject, body)
    except (UpstreamError, Conflict) as exc:
        draft = get_draft(db, user_id, draft_id, lock=True)
        draft.status, draft.last_error = (
            "failed",
            f"{exc.message}. Check your Sent folder before trying again.",
        )
        db.commit()
        raise
    draft = get_draft(db, user_id, draft_id, lock=True)
    draft.status, draft.provider_message_id, draft.sent_at, draft.last_error = "sent", message_id, now(), None
    db.commit()
    return {"outcome": "sent", "message_id": message_id}


class FollowUp(BaseModel):
    subject: str
    body: str = Field(description="Under 130 words, plain text, starts with a greeting, no sign-off")


def write_follow_up(
    db: Session, user_id: uuid.UUID, application_id: uuid.UUID, to: str = "", purpose: str = ""
) -> EmailDraft:
    ai.require_ai()
    app, snap = get_application(db, user_id, application_id), profiles.snapshot(db, user_id)
    thread = db.scalars(
        select(EmailMessage).where(EmailMessage.user_id == user_id, EmailMessage.application_id == app.id)
        .order_by(EmailMessage.received_at.desc()).limit(5)
    ).all()  # fmt: skip
    facts = {
        "job": app.job.title, "company": app.job.company, "status": app.status,
        "applied_on": app.submitted_at.date().isoformat() if app.submitted_at else None,
    }  # fmt: skip
    emails = "\n\n".join(
        ai.tagged("email", f"From: {m.sender}\nSubject: {m.subject}\n{m.snippet}") for m in thread
    )
    db.commit()
    draft, _ = ai.generate(
        f"{ai.as_json(facts)}\n\n{emails}\n\nWrite {purpose or 'a short, polite follow-up about this application'}.",
        FollowUp,
        system="You write short emails to recruiters for the candidate. Mention only facts given to you. Stop after the last sentence: the sign-off and name are added later.",
    )
    if made_up := unsupported(
        draft.body, f"{ai.as_json(facts)}\n{emails}", [s["name"] for s in snap["skills"]]
    ):
        raise UpstreamError(f"The draft mentioned details that are not in your data ({', '.join(made_up[:3])}), so it was discarded",
                            code="ai_unsupported_claims")  # fmt: skip
    return create_draft(
        db,
        user_id,
        to=to,
        subject=draft.subject,
        body=ai.signed(draft.body, snap["full_name"]),
        application_id=application_id,
        generator="gemini",
    )
