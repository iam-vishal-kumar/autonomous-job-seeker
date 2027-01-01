"""Record access for agents. There is no SQL, no table name and no user id in the interface: a caller picks an
entity from a fixed list and always gets rows of the user in the token."""

import uuid
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select

from app.core.errors import Invalid
from app.mcp_servers.base import create_server, tool
from app.models import (
    Application,
    ApplicationEvent,
    Certification,
    Education,
    Experience,
    Interview,
    JobMatch,
    Notification,
    Project,
    Skill,
    SkillGap,
)
from app.schemas.profile import SECTION_SCHEMAS
from app.services import profile as profiles

KEY = "database"
server = create_server(KEY)

# entity -> (model, columns an agent may see)
READABLE: dict[str, tuple[type, tuple[str, ...]]] = {
    "skills": (Skill, ("id", "name", "category", "proficiency", "years")),
    "education": (Education, ("id", "degree", "branch", "university", "graduation_date")),
    "experience": (Experience, ("id", "company", "position", "start_date", "end_date", "achievements")),
    "projects": (Project, ("id", "title", "description", "technologies")),
    "certifications": (Certification, ("id", "name", "issuer", "issue_date")),
    "job_matches": (JobMatch, ("job_id", "score", "matching_skills", "missing_skills", "explanation")),
    "skill_gaps": (SkillGap, ("skill", "job_count", "share")),
    "applications": (Application, ("id", "job_id", "status", "submitted_at")),
    "application_events": (
        ApplicationEvent,
        ("application_id", "kind", "from_status", "to_status", "detail", "created_at"),
    ),
    "interviews": (Interview, ("id", "title", "starts_at", "ends_at", "status")),
    "reminders": (Notification, ("id", "title", "due_at", "completed_at")),
}
ORDER = {"job_matches": JobMatch.score.desc(), "skill_gaps": SkillGap.job_count.desc()}
Entity = Literal["skills", "education", "experience", "projects", "certifications", "job_matches", "skill_gaps",
                 "applications", "application_events", "interviews", "reminders"]  # fmt: skip
WritableEntity = Literal["skills", "education", "experience", "projects", "certifications"]


class Records(BaseModel):
    entity: str
    total: int
    records: list[dict[str, Any]]


class RecordChange(BaseModel):
    id: uuid.UUID
    changes: dict[str, Any] = Field(description="Fields to change, same names as when creating")


@tool(server, KEY, title="Read authorised records", read_only=True)
def read_authorized_records(
    db, user, entity: Entity, limit: Annotated[int, Field(ge=1, le=100)] = 25, offset: Annotated[int, Field(ge=0)] = 0,
) -> Records:  # fmt: skip
    """Read the user's own records of one kind. Only approved fields are returned."""
    model, columns = READABLE[entity]
    conditions = [model.user_id == user.user_id]
    if entity == "reminders":
        conditions.append(Notification.kind == "reminder")
    total = db.scalar(select(func.count(model.id)).where(*conditions)) or 0
    order = ORDER.get(entity, model.created_at.desc())
    rows = db.execute(
        select(*(getattr(model, c) for c in columns))
        .where(*conditions)
        .order_by(order)
        .limit(limit)
        .offset(offset)
    )
    return Records(entity=entity, total=total, records=[dict(r) for r in rows.mappings()])


def _validate(entity: str, data: dict) -> dict:
    try:
        return SECTION_SCHEMAS[entity][0].model_validate(data).model_dump()
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
        raise Invalid(f"Invalid {entity} record: {problems}") from exc


def _visible(entity: str, item) -> dict:
    return {c: getattr(item, c) for c in READABLE[entity][1]}


@tool(server, KEY, title="Create authorised records", idempotent=False)
def create_authorized_records(
    db, user, entity: WritableEntity, records: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=20)],
) -> Records:  # fmt: skip
    """Add profile records the user has told you about. All are saved, or none if one is invalid."""
    items = [profiles.add_item(db, user.user_id, entity, _validate(entity, r)) for r in records]
    return Records(entity=entity, total=len(items), records=[_visible(entity, i) for i in items])


@tool(server, KEY, title="Update authorised records")
def update_authorized_records(
    db, user, entity: WritableEntity, updates: Annotated[list[RecordChange], Field(min_length=1, max_length=20)],
) -> Records:  # fmt: skip
    """Change the user's existing profile records. All are saved, or none if one is invalid."""
    items = []
    for update in updates:
        current = profiles.get_item(db, user.user_id, entity, update.id)
        fields = SECTION_SCHEMAS[entity][0].model_fields
        merged = {name: getattr(current, name) for name in fields} | update.changes
        clean = _validate(entity, merged)
        changes = {k: v for k, v in clean.items() if k in update.changes}
        items.append(profiles.update_item(db, user.user_id, entity, update.id, changes))
    return Records(entity=entity, total=len(items), records=[_visible(entity, i) for i in items])
