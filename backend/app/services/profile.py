"""Candidate profile: reading, editing, and the snapshot that matching, resumes and agents work from."""

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound
from app.models import Certification, Education, Experience, Project, Skill, User, UserProfile
from app.services.skills_taxonomy import canonical_skill

SECTIONS = {
    "education": Education,
    "experience": Experience,
    "skills": Skill,
    "projects": Project,
    "certifications": Certification,
}
_ORDER = {
    Education: Education.graduation_date.desc().nulls_first(),
    Experience: Experience.start_date.desc().nulls_last(),
    Skill: Skill.created_at.asc(),
    Project: Project.created_at.asc(),
    Certification: Certification.issue_date.desc().nulls_last(),
}
_HIDDEN = {"id", "user_id", "created_at", "updated_at"}


def get_profile(db: Session, user_id: uuid.UUID) -> UserProfile:
    profile = db.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
    if profile is None:
        profile = UserProfile(user_id=user_id)
        db.add(profile)
        db.flush()
    return profile


def update_profile(db: Session, user_id: uuid.UUID, changes: dict) -> UserProfile:
    profile = get_profile(db, user_id)
    if full_name := changes.pop("full_name", None):
        db.get_one(User, user_id).full_name = full_name
    for name, value in changes.items():
        setattr(profile, name, value)
    db.flush()
    return profile


def list_section(db: Session, user_id: uuid.UUID, section: str) -> list:
    model = SECTIONS[section]
    return list(db.scalars(select(model).where(model.user_id == user_id).order_by(_ORDER[model], model.id)))


def _check_skill_name(db: Session, user_id: uuid.UUID, data: dict, ignore: uuid.UUID | None = None) -> None:
    if not data.get("name"):
        return
    data["name"] = canonical_skill(data["name"])
    clash = select(Skill.id).where(Skill.user_id == user_id, func.lower(Skill.name) == data["name"].lower())
    found = db.scalar(clash)
    if found and found != ignore:
        raise Conflict(f"{data['name']} is already in your skills")


def add_item(db: Session, user_id: uuid.UUID, section: str, data: dict):
    if section == "skills":
        _check_skill_name(db, user_id, data)
    item = SECTIONS[section](user_id=user_id, **data)
    db.add(item)
    db.flush()
    return item


def get_item(db: Session, user_id: uuid.UUID, section: str, item_id: uuid.UUID):
    model = SECTIONS[section]
    item = db.scalar(select(model).where(model.id == item_id, model.user_id == user_id))
    if item is None:
        raise NotFound(f"That {section} entry does not exist")
    return item


def update_item(db: Session, user_id: uuid.UUID, section: str, item_id: uuid.UUID, changes: dict):
    item = get_item(db, user_id, section, item_id)
    if section == "skills":
        _check_skill_name(db, user_id, changes, ignore=item_id)
    for name, value in changes.items():
        setattr(item, name, value)
    db.flush()
    return item


def delete_item(db: Session, user_id: uuid.UUID, section: str, item_id: uuid.UUID) -> None:
    db.delete(get_item(db, user_id, section, item_id))
    db.flush()


def _plain(item) -> dict:
    data = {}
    for column in item.__table__.columns:
        if column.name not in _HIDDEN:
            value = getattr(item, column.name)
            data[column.name] = value.isoformat() if isinstance(value, date) else value
    return data


def years_of_experience(experiences: list[Experience], today: date | None = None) -> float:
    """Total time worked, counting overlapping jobs once and leaving internships out."""
    today = today or date.today()
    spans = sorted(
        (e.start_date, e.end_date or today)
        for e in experiences
        if e.start_date and e.start_date <= (e.end_date or today) and e.employment_type != "internship"
    )
    days, reached = 0, date.min
    for start, end in spans:
        start = max(start, reached)
        if end > start:
            days += (end - start).days
            reached = end
    return round(days / 365.25, 1)


def snapshot(db: Session, user_id: uuid.UUID) -> dict:
    """Everything the user has told us about themselves, as plain JSON-safe data."""
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    sections = {name: list_section(db, user_id, name) for name in SECTIONS}
    return {
        "full_name": user.full_name,
        "email": user.email,
        **_plain(get_profile(db, user_id)),
        "years_of_experience": years_of_experience(sections["experience"]),
        **{name: [{"id": str(i.id), **_plain(i)} for i in items] for name, items in sections.items()},
    }


def completeness(snap: dict) -> dict:
    checks = {
        "Phone number": bool(snap["phone"]),
        "Location": bool(snap["location"]),
        "Professional summary": bool(snap["summary"]),
        "Target roles": bool(snap["target_roles"]),
        "At least 5 skills": len(snap["skills"]) >= 5,
        "Education": bool(snap["education"]),
        "Experience or projects": bool(snap["experience"] or snap["projects"]),
        "Work preferences": bool(snap["work_modes"] or snap["preferred_locations"]),
    }
    done = sum(checks.values())
    return {"percent": round(100 * done / len(checks)), "missing": [k for k, ok in checks.items() if not ok]}
