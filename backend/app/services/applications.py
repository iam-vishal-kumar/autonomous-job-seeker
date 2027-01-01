"""Applications: drafts, approval, submission and tracking.

Rules kept here, whoever calls (API, MCP tool or agent):
- one application per user and job;
- nothing leaves the system without an approval that matches exactly what the user saw;
- "applied" means the provider confirmed it, or the user says they submitted it themselves.
"""

import hashlib
import json
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict, Invalid, NotFound
from app.core.security import now
from app.integrations import submission
from app.models import (
    AgentApproval,
    Application,
    ApplicationEvent,
    ApplicationStatus,
    ApprovalKind,
    ApprovalStatus,
    Job,
)
from app.services import profile as profiles
from app.services import resume_export, resumes
from app.services.jobs import get_job
from app.services.notifications import notify

S = ApplicationStatus
BEFORE_SUBMISSION = {S.DISCOVERED, S.SAVED, S.MATCHED, S.DRAFT}
AFTER_SUBMISSION = {S.ASSESSMENT, S.INTERVIEW, S.SHORTLISTED, S.REJECTED, S.OFFER}
FOLLOW_UP_DAYS = 7


def _event(db: Session, app: Application, kind: str, detail: str | None = None, *, actor: str = "user",
           from_status: str | None = None, to_status: str | None = None) -> None:  # fmt: skip
    db.add(ApplicationEvent(application_id=app.id, user_id=app.user_id, kind=kind, detail=detail, actor=actor,
                            from_status=from_status, to_status=to_status))  # fmt: skip


def _move(db: Session, app: Application, status: S, detail: str | None = None, actor: str = "user") -> None:
    if app.status != status:
        _event(db, app, "status", detail, actor=actor, from_status=app.status, to_status=status)
        app.status = status
        db.flush()


def get_application(
    db: Session, user_id: uuid.UUID, application_id: uuid.UUID, *, lock: bool = False
) -> Application:
    query = select(Application).where(Application.id == application_id, Application.user_id == user_id)
    app = db.scalar(query.with_for_update().execution_options(populate_existing=True) if lock else query)
    if app is None:
        raise NotFound("Application not found")
    return app


def for_job(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> Application | None:
    return db.scalar(select(Application).where(Application.user_id == user_id, Application.job_id == job_id))


def save_job(
    db: Session, user_id: uuid.UUID, job_id: uuid.UUID, *, status: S = S.SAVED, actor: str = "user"
) -> tuple[Application, bool]:
    """Start tracking a job. Safe to repeat: the existing application is returned."""
    get_job(db, user_id, job_id)
    created = db.scalar(
        insert(Application)
        .values(id=uuid.uuid4(), user_id=user_id, job_id=job_id, status=status)
        .on_conflict_do_nothing(index_elements=["user_id", "job_id"])
        .returning(Application.id)
    )
    app = for_job(db, user_id, job_id)
    if created:
        _event(db, app, "status", "Started tracking", actor=actor, to_status=status)
        db.flush()
    return app, bool(created)


def unsave_job(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> None:
    app = for_job(db, user_id, job_id)
    if app is None:
        return
    if app.status not in (S.SAVED, S.DISCOVERED, S.MATCHED):
        raise Conflict("This application is already in progress. Withdraw it instead.")
    db.delete(app)
    db.flush()


def list_applications(db: Session, user_id: uuid.UUID, *, q: str | None = None, statuses: list[str] | None = None,
                      sort: str = "updated", page: int = 1, page_size: int = 50) -> tuple[list[Application], int]:  # fmt: skip
    conditions = [Application.user_id == user_id]
    if statuses:
        conditions.append(Application.status.in_(statuses))
    if q:
        conditions.append(
            or_(Job.title.icontains(q, autoescape=True), Job.company.icontains(q, autoescape=True))
        )
    query = select(Application).join(Job).where(*conditions)
    total = (
        db.scalar(select(func.count()).select_from(query.with_only_columns(Application.id).subquery())) or 0
    )
    order = {"company": Job.company.asc(), "submitted": Application.submitted_at.desc().nulls_last()}.get(
        sort, Application.updated_at.desc()
    )
    rows = db.scalars(query.order_by(order, Application.id).limit(page_size).offset((page - 1) * page_size))
    return list(rows), total


def create_draft(db: Session, user_id: uuid.UUID, job_id: uuid.UUID, *, resume_version_id: uuid.UUID | None = None,
                 cover_letter_id: uuid.UUID | None = None, actor: str = "user") -> Application:  # fmt: skip
    """Gather the resume, letter and form fields for a job. Refuses if it was already submitted."""
    app, _ = save_job(db, user_id, job_id, status=S.DRAFT, actor=actor)
    app = get_application(db, user_id, app.id, lock=True)
    _require_editable(app)
    if resume_version_id:
        app.resume_version_id = resumes.get_version(db, user_id, resume_version_id).id
    elif app.resume_version_id is None and (best := resumes.best_version(db, user_id, job_id)):
        app.resume_version_id = best.id
    if cover_letter_id:
        letter = resumes.get_cover_letter(db, user_id, cover_letter_id)
        if letter.job_id != job_id:
            raise Invalid("That cover letter was written for another job")
        app.cover_letter_id = letter.id
    snap = profiles.snapshot(db, user_id)
    app.form_data = {
        "full_name": snap["full_name"], "email": snap["email"], "phone": snap["phone"], "location": snap["location"],
        "linkedin_url": snap["linkedin_url"], "github_url": snap["github_url"], "portfolio_url": snap["portfolio_url"],
        "answers": {}, **app.form_data,
    }  # fmt: skip
    app.submission_method = submission.method_for(app.job)
    _move(db, app, S.DRAFT, "Application prepared", actor)
    db.flush()
    return app


def _require_editable(app: Application) -> None:
    if app.submitted_at:
        raise Conflict("You have already applied for this job")
    if app.status == S.PENDING_APPROVAL:
        raise Conflict("This application is waiting for your approval. Approve or reject it first.")
    if app.status == S.WITHDRAWN:
        raise Conflict("This application was withdrawn")


def update_draft(db: Session, user_id: uuid.UUID, application_id: uuid.UUID, changes: dict) -> Application:
    app = get_application(db, user_id, application_id, lock=True)
    _require_editable(app)
    if changes.get("resume_version_id"):
        app.resume_version_id = resumes.get_version(db, user_id, changes["resume_version_id"]).id
    if "cover_letter_id" in changes:
        letter_id = changes["cover_letter_id"]
        if letter_id and resumes.get_cover_letter(db, user_id, letter_id).job_id != app.job_id:
            raise Invalid("That cover letter was written for another job")
        app.cover_letter_id = letter_id
    if changes.get("form_data"):
        app.form_data = {**app.form_data, **changes["form_data"]}
    db.flush()
    return app


def problems(db: Session, app: Application, *, check_provider: bool = True) -> list[str]:
    """What still stops this application from being submitted."""
    found = []
    if not app.job.is_active:
        found.append("The listing has expired")
    if app.resume_version is None:
        found.append("No resume is attached")
    form = app.form_data
    if not form.get("full_name") or not form.get("email"):
        found.append("Your name and email are required")
    if app.submission_method == submission.GREENHOUSE and check_provider:
        for question in submission.required_questions(app.job):
            if not str((form.get("answers") or {}).get(question["name"], "")).strip():
                found.append(f"Answer required: {question['label']}")
    return found


def approval_payload(app: Application) -> dict:
    """Exactly what the user is asked to approve. Changing any of it afterwards voids the approval."""
    version = app.resume_version
    return {
        "company": app.job.company,
        "job_title": app.job.title,
        "job_id": str(app.job_id),
        "resume": {"version_id": str(version.id), "title": version.resume.title, "version": version.version}
        if version
        else None,
        "resume_sha256": _digest(version.content) if version else None,
        "cover_letter": app.cover_letter.content if app.cover_letter else None,
        "fields": app.form_data,
        "submission_method": app.submission_method,
        "submission_url": app.job.apply_url,
    }


def _digest(data) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def request_approval(db: Session, user_id: uuid.UUID, application_id: uuid.UUID, *, run_id: uuid.UUID | None = None,
                     actor: str = "user") -> AgentApproval:  # fmt: skip
    app = get_application(db, user_id, application_id, lock=True)
    _require_editable(app)
    if blockers := problems(db, app):
        raise Invalid("This application is not ready: " + "; ".join(blockers), details={"problems": blockers})
    payload = approval_payload(app)
    approval = AgentApproval(
        user_id=user_id, run_id=run_id, kind=ApprovalKind.SUBMIT_APPLICATION, application_id=app.id, payload=payload,
        payload_hash=_digest(payload), expires_at=now() + timedelta(days=get_settings().approval_expiry_days),
    )  # fmt: skip
    db.add(approval)
    _move(db, app, S.PENDING_APPROVAL, "Waiting for your approval", actor)
    db.flush()
    notify(db, user_id, "approval", f"Approve your application to {app.job.company}", body=app.job.title,
           link="/applications?tab=approvals", application_id=app.id, dedupe_key=f"approval:{approval.id}")  # fmt: skip
    return approval


def after_rejection(db: Session, approval: AgentApproval, reason: str) -> None:
    app = get_application(db, approval.user_id, approval.application_id, lock=True)
    if app.status == S.PENDING_APPROVAL:
        _move(db, app, S.DRAFT, reason)


def submit_approved(db: Session, user_id: uuid.UUID, application_id: uuid.UUID) -> dict:
    """Submit an approved application. An approval is used once, and is marked used before anything is sent,
    so a crash or a retry can never send the same application twice."""
    app = get_application(db, user_id, application_id, lock=True)
    if app.submitted_at:
        return {"outcome": "already_submitted", "reference": app.submission_reference}
    approval = db.scalar(
        select(AgentApproval)
        .where(AgentApproval.application_id == app.id, AgentApproval.user_id == user_id,
               AgentApproval.status == ApprovalStatus.APPROVED)
        .order_by(AgentApproval.decided_at.desc()).limit(1).with_for_update()
    )  # fmt: skip
    if approval is None:
        raise Conflict("This application has not been approved", code="approval_required")
    if approval.used_at:
        raise Conflict("This approval has already been used. Request a new one.", code="approval_used")
    if approval.expires_at < now():
        raise Conflict("The approval has expired. Request a new one.", code="approval_expired")
    if _digest(approval_payload(app)) != approval.payload_hash:
        _move(db, app, S.DRAFT, "Changed after approval", "system")
        db.commit()
        raise Conflict(
            "The application changed after you approved it. Review and approve it again.",
            code="approval_stale",
        )
    approval.used_at = now()

    if app.submission_method != submission.GREENHOUSE:
        _move(db, app, S.DRAFT, "Approved. Finish it on the employer's site, then confirm here.", "system")
        notify(db, user_id, "action", f"Submit your application to {app.job.company}", application_id=app.id,
               body="This employer only accepts applications on its own site. Everything you need is ready.",
               link=f"/applications?open={app.id}", dedupe_key=f"finish:{approval.id}")  # fmt: skip
        db.commit()
        return {"outcome": "needs_user", "submission_url": app.job.apply_url}

    pdf = resume_export.to_pdf(app.resume_version.content)
    letter = app.cover_letter.content if app.cover_letter else None
    db.commit()
    try:
        receipt = submission.submit(app.job, app.form_data, pdf, letter)
    except submission.SubmissionRejected as exc:
        app = get_application(db, user_id, application_id, lock=True)
        _move(db, app, S.DRAFT, exc.message, "system")
        db.commit()
        raise
    except submission.SubmissionUnknown as exc:
        app = get_application(db, user_id, application_id, lock=True)
        _event(db, app, "note", exc.message, actor="system")
        _move(db, app, S.DRAFT, "Outcome unknown", "system")
        db.commit()
        raise
    app = get_application(db, user_id, application_id, lock=True)
    _mark_applied(db, app, "provider", receipt.reference, "agent")
    db.commit()
    return {"outcome": "submitted", "reference": receipt.reference}


def confirm_manual(db: Session, user_id: uuid.UUID, application_id: uuid.UUID, reference: str | None,
                   submitted_at: datetime | None = None) -> Application:  # fmt: skip
    """The user says they submitted it on the employer's own site."""
    app = get_application(db, user_id, application_id, lock=True)
    if app.submitted_at:
        raise Conflict("This application is already marked as submitted")
    if app.status == S.WITHDRAWN:
        raise Conflict("This application was withdrawn")
    if submitted_at and submitted_at > now() + timedelta(minutes=5):
        raise Invalid("The submission date is in the future")
    db.execute(
        update(AgentApproval)
        .where(AgentApproval.application_id == app.id, AgentApproval.status == ApprovalStatus.PENDING)
        .values(status=ApprovalStatus.EXPIRED, decided_at=now(), decision_note="You submitted it yourself")
    )
    app.submission_method = submission.MANUAL
    _mark_applied(db, app, "user", reference, "user", submitted_at)
    return app


def _mark_applied(db: Session, app: Application, confirmed_by: str, reference: str | None, actor: str,
                  when: datetime | None = None) -> None:  # fmt: skip
    app.submitted_at, app.confirmed_by, app.submission_reference = when or now(), confirmed_by, reference
    detail = (
        "Confirmed by the provider" if confirmed_by == "provider" else "You confirmed that you submitted it"
    )
    _move(db, app, S.APPLIED, detail, actor)
    add_reminder(db, app, now() + timedelta(days=FOLLOW_UP_DAYS), f"Follow up with {app.job.company}",
                 dedupe_key=f"followup:{app.id}", actor="system")  # fmt: skip


def change_status(db: Session, user_id: uuid.UUID, application_id: uuid.UUID, status: str, note: str | None = None, *,
                  actor: str = "user") -> Application:  # fmt: skip
    app = get_application(db, user_id, application_id, lock=True)
    target = S(status)
    if target == app.status:
        return app
    if target == S.APPLIED and not app.submitted_at:
        raise Conflict("Confirm that you submitted this application first", code="confirmation_required")
    if target == S.PENDING_APPROVAL:
        raise Conflict("Use “Request approval” for this")
    if target in AFTER_SUBMISSION and not app.submitted_at:
        raise Conflict("Confirm that you submitted this application first", code="confirmation_required")
    if target in BEFORE_SUBMISSION and app.submitted_at:
        raise Conflict("This application was already submitted")
    if app.status == S.PENDING_APPROVAL and target != S.WITHDRAWN:
        raise Conflict("This application is waiting for your approval. Approve or reject it first.")
    if target == S.WITHDRAWN:
        db.execute(
            update(AgentApproval)
            .where(AgentApproval.application_id == app.id, AgentApproval.status == ApprovalStatus.PENDING)
            .values(status=ApprovalStatus.REJECTED, decided_at=now(), decision_note="Application withdrawn")
        )
    _move(db, app, target, note, actor)
    return app


def add_note(db: Session, user_id: uuid.UUID, application_id: uuid.UUID, text: str) -> Application:
    app = get_application(db, user_id, application_id)
    _event(db, app, "note", text)
    db.flush()
    db.expire(app, ["events"])
    return app


def add_reminder(db: Session, app: Application, due_at: datetime, title: str, *, dedupe_key: str | None = None,
                 actor: str = "user") -> None:  # fmt: skip
    created = notify(db, app.user_id, "reminder", title, body=app.job.title, link=f"/applications?open={app.id}",
                     application_id=app.id, due_at=due_at, dedupe_key=dedupe_key)  # fmt: skip
    if created:
        _event(db, app, "reminder", f"{title} on {due_at:%d %b %Y}", actor=actor)
        db.flush()
