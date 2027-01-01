import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AwareDatetime, EmailStr, Field, StringConstraints

from app.models import Application, ApplicationStatus
from app.schemas.common import Input, LongText, Output, Text


class EventOut(Output):
    id: uuid.UUID
    kind: str
    from_status: str | None
    to_status: str | None
    detail: str | None
    actor: str
    created_at: datetime


class ApplicationSummary(Output):
    id: uuid.UUID
    job_id: uuid.UUID
    job_title: str
    company: str
    location: str | None
    apply_url: str
    job_active: bool
    status: str
    submission_method: str | None
    submitted_at: datetime | None
    confirmed_by: str | None
    created_at: datetime
    updated_at: datetime


class ApplicationDetail(ApplicationSummary):
    form_data: dict
    resume_version_id: uuid.UUID | None
    resume_label: str | None
    cover_letter_id: uuid.UUID | None
    cover_letter: str | None
    submission_reference: str | None
    company_info: dict
    events: list[EventOut]


def application_out(app: Application, *, detail: bool = False) -> ApplicationSummary:
    job = app.job
    data = {
        "id": app.id, "job_id": app.job_id, "job_title": job.title, "company": job.company, "location": job.location,
        "apply_url": job.apply_url, "job_active": job.is_active, "status": app.status,
        "submission_method": app.submission_method, "submitted_at": app.submitted_at, "confirmed_by": app.confirmed_by,
        "created_at": app.created_at, "updated_at": app.updated_at,
    }  # fmt: skip
    if not detail:
        return ApplicationSummary(**data)
    version = app.resume_version
    return ApplicationDetail(
        **data, form_data=app.form_data, resume_version_id=app.resume_version_id,
        resume_label=f"{version.resume.title} (v{version.version})" if version else None,
        cover_letter_id=app.cover_letter_id, cover_letter=app.cover_letter.content if app.cover_letter else None,
        submission_reference=app.submission_reference, company_info=job.company_info,
        events=[EventOut.model_validate(e) for e in app.events],
    )  # fmt: skip


class DraftIn(Input):
    job_id: uuid.UUID
    resume_version_id: uuid.UUID | None = None
    cover_letter_id: uuid.UUID | None = None


class FormData(Input):
    full_name: Text | None = None
    email: EmailStr | None = None
    phone: Annotated[str, StringConstraints(max_length=40)] | None = None
    location: Text | None = None
    linkedin_url: Annotated[str, StringConstraints(max_length=500)] | None = None
    github_url: Annotated[str, StringConstraints(max_length=500)] | None = None
    portfolio_url: Annotated[str, StringConstraints(max_length=500)] | None = None
    answers: (
        dict[
            Annotated[str, StringConstraints(max_length=80)],
            Annotated[str, StringConstraints(max_length=5000)],
        ]
        | None
    ) = Field(default=None, max_length=60)


class DraftUpdate(Input):
    resume_version_id: uuid.UUID | None = None
    cover_letter_id: uuid.UUID | None = None
    form_data: FormData | None = None


class StatusIn(Input):
    status: ApplicationStatus
    note: LongText | None = None


class NoteIn(Input):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class ReminderIn(Input):
    title: Text
    due_at: AwareDatetime


class ConfirmIn(Input):
    reference: Text | None = None
    submitted_at: AwareDatetime | None = None


class ReadinessOut(Output):
    ready: bool
    problems: list[str]
    questions: list[dict]
    submission_method: str | None


class ApprovalOut(Output):
    id: uuid.UUID
    kind: str
    status: str
    run_id: uuid.UUID | None
    application_id: uuid.UUID | None
    email_draft_id: uuid.UUID | None
    payload: dict
    expires_at: datetime
    decided_at: datetime | None
    used_at: datetime | None
    decision_note: str | None
    created_at: datetime


class DecisionIn(Input):
    note: LongText | None = None
