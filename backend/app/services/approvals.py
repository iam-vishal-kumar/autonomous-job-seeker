"""Deciding on approval requests. Only a signed-in user reaches this; no MCP tool or agent can."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound
from app.core.security import now
from app.models import AgentApproval, ApprovalKind, ApprovalStatus, EmailDraft
from app.services import applications


def list_approvals(
    db: Session, user_id: uuid.UUID, status: str | None = None, page: int = 1, page_size: int = 20
):
    conditions = [AgentApproval.user_id == user_id]
    if status:
        conditions.append(AgentApproval.status == status)
    total = db.scalar(select(func.count(AgentApproval.id)).where(*conditions)) or 0
    query = select(AgentApproval).where(*conditions).order_by(AgentApproval.created_at.desc())
    return list(db.scalars(query.limit(page_size).offset((page - 1) * page_size))), total


def _close(db: Session, approval: AgentApproval, status: ApprovalStatus, note: str | None) -> None:
    approval.status, approval.decided_at, approval.decision_note = status, now(), note
    if status == ApprovalStatus.APPROVED:
        return
    reason = "You rejected this" if status == ApprovalStatus.REJECTED else "The approval request expired"
    if approval.kind == ApprovalKind.SUBMIT_APPLICATION:
        applications.after_rejection(db, approval, f"{reason}{': ' + note if note else ''}")
    elif approval.email_draft_id:
        draft = db.get(EmailDraft, approval.email_draft_id)
        if draft.status == "pending_approval":
            draft.status = "draft"


def decide(
    db: Session, user_id: uuid.UUID, approval_id: uuid.UUID, approve: bool, note: str | None = None
) -> AgentApproval:
    """Record the decision. The caller commits, then queues `execute_approval`."""
    approval = db.scalar(
        select(AgentApproval)
        .where(AgentApproval.id == approval_id, AgentApproval.user_id == user_id)
        .with_for_update()
    )
    if approval is None:
        raise NotFound("Approval request not found")
    if approval.status != ApprovalStatus.PENDING:
        raise Conflict(f"This request was already {approval.status}")
    if approval.expires_at < now():
        _close(db, approval, ApprovalStatus.EXPIRED, None)
        db.commit()
        raise Conflict("This request has expired. Request approval again.")
    _close(db, approval, ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED, note)
    db.flush()
    return approval


def expire_old(db: Session) -> list[AgentApproval]:
    query = select(AgentApproval).where(
        AgentApproval.status == ApprovalStatus.PENDING, AgentApproval.expires_at < now()
    )
    expired = list(db.scalars(query.with_for_update(skip_locked=True)))
    for approval in expired:
        _close(db, approval, ApprovalStatus.EXPIRED, None)
    db.flush()
    return expired
