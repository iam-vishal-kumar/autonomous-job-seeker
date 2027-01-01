import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field

from app.mcp_servers.base import create_server, tool
from app.schemas.common import Output
from app.services import interviews

KEY = "calendar"
server = create_server(KEY)


class BusyPeriod(BaseModel):
    start: datetime
    end: datetime


class Availability(BaseModel):
    provider: str
    busy: list[BusyPeriod]


class InterviewEvent(Output):
    id: uuid.UUID
    title: str
    starts_at: datetime
    ends_at: datetime
    location: str | None
    status: str
    application_id: uuid.UUID | None
    calendar_provider: str | None
    calendar_synced_at: datetime | None = Field(
        description="Set only once the calendar provider confirmed the event"
    )


class InterviewList(BaseModel):
    interviews: list[InterviewEvent]


@tool(server, KEY, title="Get calendar availability", read_only=True, open_world=True)
def get_calendar_availability(db, user, start: AwareDatetime, end: AwareDatetime) -> Availability:
    """List busy periods in the user's connected calendar. Up to 31 days. Event titles are not returned."""
    return Availability(**interviews.availability(db, user.user_id, start, end))


@tool(server, KEY, title="Create interview event", idempotent=False)
def create_interview_event(
    db, user, title: Annotated[str, Field(min_length=1, max_length=300)], starts_at: AwareDatetime, ends_at: AwareDatetime,
    location: Annotated[str | None, Field(max_length=500)] = None, notes: Annotated[str | None, Field(max_length=5000)] = None,
    application_id: uuid.UUID | None = None,
) -> InterviewEvent:  # fmt: skip
    """Add an interview to CareerSync. The user adds it to their external calendar with one click; until then
    calendar_synced_at is null."""
    data = {"title": title, "starts_at": starts_at, "ends_at": ends_at, "location": location, "notes": notes,
            "application_id": application_id}  # fmt: skip
    return InterviewEvent.model_validate(interviews.create_interview(db, user.user_id, data, actor="agent"))


@tool(server, KEY, title="List interview events", read_only=True)
def list_interview_events(db, user, upcoming_only: bool = True) -> InterviewList:
    """List the user's interviews in CareerSync, earliest first. Past ones are included with upcoming_only=false."""
    rows = interviews.list_interviews(db, user.user_id, upcoming_only=upcoming_only)
    return InterviewList(interviews=[InterviewEvent.model_validate(i) for i in rows])
