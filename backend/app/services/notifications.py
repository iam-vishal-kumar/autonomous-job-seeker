import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.core.security import now
from app.models import Notification


def notify(db: Session, user_id: uuid.UUID, kind: str, title: str, *, body: str | None = None, link: str | None = None,
           application_id: uuid.UUID | None = None, due_at: datetime | None = None, dedupe_key: str | None = None) -> bool:  # fmt: skip
    """Add a notification, or a reminder when due_at is in the future. A repeated dedupe_key is ignored."""
    result = db.execute(
        insert(Notification)
        .values(id=uuid.uuid4(), user_id=user_id, kind=kind, title=title[:300], body=body, link=link,
                application_id=application_id, due_at=due_at or now(), dedupe_key=dedupe_key)
        .on_conflict_do_nothing(index_elements=["user_id", "dedupe_key"])
        .returning(Notification.id)
    )  # fmt: skip
    return result.first() is not None


def list_notifications(db: Session, user_id: uuid.UUID, *, unread_only=False, page=1, page_size=20):
    conditions = [Notification.user_id == user_id, Notification.due_at <= now()]
    if unread_only:
        conditions.append(Notification.read_at.is_(None))
    total = db.scalar(select(func.count(Notification.id)).where(*conditions)) or 0
    query = select(Notification).where(*conditions).order_by(Notification.due_at.desc())
    return list(db.scalars(query.limit(page_size).offset((page - 1) * page_size))), total


def upcoming(db: Session, user_id: uuid.UUID, limit: int = 20) -> list[Notification]:
    """Open reminders: overdue ones first, then the next ones due."""
    return list(db.scalars(
        select(Notification)
        .where(Notification.user_id == user_id, Notification.kind == "reminder", Notification.completed_at.is_(None))
        .order_by(Notification.due_at).limit(limit)
    ))  # fmt: skip


def mark_read(db: Session, user_id: uuid.UUID, notification_id: uuid.UUID | None = None) -> int:
    query = update(Notification).where(
        Notification.user_id == user_id, Notification.read_at.is_(None), Notification.due_at <= now()
    )
    if notification_id:
        query = query.where(Notification.id == notification_id)
    return db.execute(query.values(read_at=now())).rowcount


def complete_reminder(db: Session, user_id: uuid.UUID, notification_id: uuid.UUID) -> None:
    result = db.execute(
        update(Notification)
        .where(
            Notification.id == notification_id,
            Notification.user_id == user_id,
            Notification.kind == "reminder",
        )
        .values(completed_at=now(), read_at=func.coalesce(Notification.read_at, now()))
    )
    if not result.rowcount:
        raise NotFound("Reminder not found")
