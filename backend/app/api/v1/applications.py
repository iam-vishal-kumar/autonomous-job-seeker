import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, Db, PageNumber, PageSize
from app.integrations import submission
from app.models import ApplicationStatus
from app.schemas.applications import (
    ApplicationDetail,
    ApplicationSummary,
    ApprovalOut,
    ConfirmIn,
    DecisionIn,
    DraftIn,
    DraftUpdate,
    NoteIn,
    ReadinessOut,
    ReminderIn,
    StatusIn,
    application_out,
)
from app.schemas.common import Page
from app.services import applications, approvals
from app.workers.queue import enqueue

router = APIRouter(prefix="/applications", tags=["applications"])
approval_router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("")
def list_applications(
    user: CurrentUser, db: Db, q: Annotated[str | None, Query(max_length=200)] = None,
    status: Annotated[list[ApplicationStatus] | None, Query()] = None, page: PageNumber = 1, page_size: PageSize = 20,
) -> Page[ApplicationSummary]:  # fmt: skip
    rows, total = applications.list_applications(
        db, user.id, q=q, statuses=status, page=page, page_size=page_size
    )
    return Page(items=[application_out(a) for a in rows], total=total, page=page, page_size=page_size)


@router.post("", status_code=201)
def create_draft(body: DraftIn, user: CurrentUser, db: Db) -> ApplicationDetail:
    """Prepare an application. Nothing is sent. There is one application per job."""
    app = applications.create_draft(db, user.id, body.job_id, resume_version_id=body.resume_version_id,
                                    cover_letter_id=body.cover_letter_id)  # fmt: skip
    return application_out(app, detail=True)


@router.get("/{application_id}")
def get_application(application_id: uuid.UUID, user: CurrentUser, db: Db) -> ApplicationDetail:
    return application_out(applications.get_application(db, user.id, application_id), detail=True)


@router.patch("/{application_id}")
def update_draft(
    application_id: uuid.UUID, body: DraftUpdate, user: CurrentUser, db: Db
) -> ApplicationDetail:
    app = applications.update_draft(db, user.id, application_id, body.model_dump(exclude_unset=True))
    return application_out(app, detail=True)


@router.get("/{application_id}/readiness")
def readiness(application_id: uuid.UUID, user: CurrentUser, db: Db) -> ReadinessOut:
    """What is still missing, and the employer's own questions where the provider publishes them."""
    app = applications.get_application(db, user.id, application_id)
    found = applications.problems(db, app)
    questions = (
        submission.required_questions(app.job) if app.submission_method == submission.GREENHOUSE else []
    )
    return ReadinessOut(
        ready=not found, problems=found, questions=questions, submission_method=app.submission_method
    )


@router.post("/{application_id}/request-approval", status_code=201)
def request_approval(application_id: uuid.UUID, user: CurrentUser, db: Db) -> ApprovalOut:
    return applications.request_approval(db, user.id, application_id)


@router.post("/{application_id}/confirm-submitted")
def confirm_submitted(
    application_id: uuid.UUID, body: ConfirmIn, user: CurrentUser, db: Db
) -> ApplicationDetail:
    """You applied on the employer's site yourself. Recorded as confirmed by you, not by a provider."""
    app = applications.confirm_manual(db, user.id, application_id, body.reference, body.submitted_at)
    return application_out(app, detail=True)


@router.post("/{application_id}/status")
def change_status(application_id: uuid.UUID, body: StatusIn, user: CurrentUser, db: Db) -> ApplicationDetail:
    return application_out(
        applications.change_status(db, user.id, application_id, body.status, body.note), detail=True
    )


@router.post("/{application_id}/notes", status_code=201)
def add_note(application_id: uuid.UUID, body: NoteIn, user: CurrentUser, db: Db) -> ApplicationDetail:
    return application_out(applications.add_note(db, user.id, application_id, body.text), detail=True)


@router.post("/{application_id}/reminders", status_code=201)
def add_reminder(application_id: uuid.UUID, body: ReminderIn, user: CurrentUser, db: Db) -> ApplicationDetail:
    app = applications.get_application(db, user.id, application_id)
    applications.add_reminder(db, app, body.due_at, body.title)
    db.refresh(app)
    return application_out(app, detail=True)


@approval_router.get("")
def list_approvals(
    user: CurrentUser, db: Db, status: str | None = None, page: PageNumber = 1, page_size: PageSize = 20
) -> Page[ApprovalOut]:
    rows, total = approvals.list_approvals(db, user.id, status, page, page_size)
    return Page(items=rows, total=total, page=page, page_size=page_size)


def _decide(db, user, approval_id, approve, note) -> ApprovalOut:
    approval = approvals.decide(db, user.id, approval_id, approve, note)
    result = ApprovalOut.model_validate(approval)
    db.commit()  # the worker must see the decision
    enqueue("execute_approval", str(approval_id))
    return result


@approval_router.post("/{approval_id}/approve")
def approve(approval_id: uuid.UUID, user: CurrentUser, db: Db, body: DecisionIn | None = None) -> ApprovalOut:
    """Allow exactly what the request shows, once."""
    return _decide(db, user, approval_id, True, body.note if body else None)


@approval_router.post("/{approval_id}/reject")
def reject(approval_id: uuid.UUID, user: CurrentUser, db: Db, body: DecisionIn | None = None) -> ApprovalOut:
    return _decide(db, user, approval_id, False, body.note if body else None)
