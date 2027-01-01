import uuid

from fastapi import APIRouter

from app.api.deps import CurrentUser, Db
from app.schemas.profile import SECTION_SCHEMAS, ProfileOut, ProfileUpdate
from app.services import profile as profiles

router = APIRouter(tags=["profile"])


def _profile(db, user) -> ProfileOut:
    snap = profiles.snapshot(db, user.id)
    return ProfileOut.model_validate({**snap, "completeness": profiles.completeness(snap)})


@router.get("/profile")
def get_profile(user: CurrentUser, db: Db) -> ProfileOut:
    return _profile(db, user)


@router.patch("/profile")
def update_profile(body: ProfileUpdate, user: CurrentUser, db: Db) -> ProfileOut:
    """Changes only the fields that are sent. Send null to clear one."""
    profiles.update_profile(db, user.id, body.changes())
    return _profile(db, user)


def _add_section(section: str, schema_in, schema_out) -> None:
    """education, experience, skills, projects and certifications all work the same way."""
    label = section.rstrip("s")

    @router.get(f"/{section}", name=f"list_{section}", response_model=list[schema_out], tags=[section])
    def list_items(user: CurrentUser, db: Db):
        return profiles.list_section(db, user.id, section)

    @router.post(
        f"/{section}", name=f"add_{label}", response_model=schema_out, status_code=201, tags=[section]
    )
    def add_item(body: schema_in, user: CurrentUser, db: Db):
        return profiles.add_item(db, user.id, section, body.model_dump())

    @router.put(f"/{section}/{{item_id}}", name=f"replace_{label}", response_model=schema_out, tags=[section])
    def replace_item(item_id: uuid.UUID, body: schema_in, user: CurrentUser, db: Db):
        return profiles.update_item(db, user.id, section, item_id, body.model_dump())

    @router.delete(f"/{section}/{{item_id}}", name=f"delete_{label}", status_code=204, tags=[section])
    def delete_item(item_id: uuid.UUID, user: CurrentUser, db: Db):
        profiles.delete_item(db, user.id, section, item_id)


for _section, (_in, _out) in SECTION_SCHEMAS.items():
    _add_section(_section, _in, _out)
