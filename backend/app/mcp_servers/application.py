import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.mcp_servers.base import create_server, tool
from app.schemas.applications import ApplicationDetail, ApplicationSummary, application_out
from app.services import applications

KEY = "application"
server = create_server(KEY)


class ApplicationList(BaseModel):
    total: int
    applications: list[ApplicationSummary]
    has_more: bool


class ApprovalRequested(BaseModel):
    approval_id: uuid.UUID
    status: str
    expires_at: datetime
    message: str = "The user must approve this in CareerSync. No tool can approve it."


class SubmissionResult(BaseModel):
    outcome: Literal["submitted", "needs_user", "already_submitted"]
    reference: str | None = None
    submission_url: str | None = None


@tool(server, KEY, title="Create application draft")
def create_application_draft(
    db, user, job_id: uuid.UUID,
    resume_version_id: Annotated[uuid.UUID | None, Field(description="Omit to use the best resume for the job")] = None,
    cover_letter_id: uuid.UUID | None = None,
) -> ApplicationDetail:  # fmt: skip
    """Prepare an application: resume, cover letter and form fields. Nothing is sent. There is one application
    per job, so calling this again updates the same draft."""
    app = applications.create_draft(db, user.user_id, job_id, resume_version_id=resume_version_id,
                                    cover_letter_id=cover_letter_id, actor="agent")  # fmt: skip
    return application_out(app, detail=True)


@tool(server, KEY, title="Get application", read_only=True)
def get_application(db, user, application_id: uuid.UUID) -> ApplicationDetail:
    """Get one application with its documents, form fields and full history."""
    return application_out(applications.get_application(db, user.user_id, application_id), detail=True)


@tool(server, KEY, title="List applications", read_only=True)
def list_applications(
    db, user,
    status: Annotated[str | None, Field(description="For example draft, pending_approval, applied, interview")] = None,
    page: Annotated[int, Field(ge=1)] = 1, limit: Annotated[int, Field(ge=1, le=50)] = 20,
) -> ApplicationList:  # fmt: skip
    """List the user's applications, most recently changed first."""
    rows, total = applications.list_applications(
        db, user.user_id, statuses=[status] if status else None, page=page, page_size=limit
    )
    return ApplicationList(
        total=total, applications=[application_out(a) for a in rows], has_more=total > page * limit
    )


@tool(server, KEY, title="Request application approval", idempotent=False)
def request_application_approval(db, user, application_id: uuid.UUID) -> ApprovalRequested:
    """Ask the user to approve submitting this exact application. Fails with the open problems if it is not ready."""
    approval = applications.request_approval(
        db, user.user_id, application_id, run_id=user.run_id, actor="agent"
    )
    return ApprovalRequested(approval_id=approval.id, status=approval.status, expires_at=approval.expires_at)


@tool(server, KEY, title="Submit approved application", idempotent=False, open_world=True, destructive=True)
def submit_approved_application(db, user, application_id: uuid.UUID) -> SubmissionResult:
    """Submit an application the user has approved. Refuses without a matching, unused approval.

    `submitted` means the provider confirmed it. `needs_user` means the employer has no supported interface, so the
    user must finish on submission_url and confirm in CareerSync."""
    return SubmissionResult(**applications.submit_approved(db, user.user_id, application_id))


@tool(server, KEY, title="Update application status")
def update_application_status(
    db, user, application_id: uuid.UUID,
    status: Literal["saved", "draft", "assessment", "interview", "shortlisted", "rejected", "offer", "withdrawn"],
    note: Annotated[str | None, Field(max_length=2000)] = None,
) -> ApplicationSummary:  # fmt: skip
    """Move an application to another stage. "applied" is not available here, because only a provider or the user
    can confirm a submission."""
    return application_out(
        applications.change_status(db, user.user_id, application_id, status, note, actor="agent")
    )
