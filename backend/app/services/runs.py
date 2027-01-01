"""Agent runs: starting, listing, cancelling and scheduling them."""

import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound
from app.core.security import now
from app.models import AgentApproval, AgentRun, ApprovalStatus, AutomationSchedule, RunStatus
from app.services import applications
from app.workers.queue import enqueue

ACTIVE = (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING_APPROVAL)
WORKFLOWS = {
    "job_search": "Find, score and shortlist jobs, then prepare applications",
    "application": "Prepare one application and submit it after your approval",
    "profile_analysis": "Review your profile and suggest improvements",
    "career_plan": "Analyse skill gaps and build a learning plan",
    "email_follow_up": "Read recruitment email and draft follow-ups",
    "interview_prep": "Create a mock interview for a job",
}
AI_WORKFLOWS = {"profile_analysis", "career_plan", "interview_prep"}


def create_run(db: Session, user_id: uuid.UUID, workflow: str, params: dict, *, trigger: str = "manual",
               idempotency_key: str | None = None, parent_run_id: uuid.UUID | None = None,
               schedule_id: uuid.UUID | None = None) -> tuple[AgentRun, bool]:  # fmt: skip
    """Record a run. Returns (run, created). The same idempotency key always gives the same run."""
    if trigger == "manual":
        # Serialise per user and workflow, so a double click cannot start two.
        db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"run:{user_id}:{workflow}"))))
        query = select(AgentRun).where(AgentRun.user_id == user_id, AgentRun.workflow == workflow)
        if workflow == "application":
            query = query.where(
                AgentRun.status.in_(ACTIVE), AgentRun.params["job_id"].astext == str(params.get("job_id"))
            )
        else:
            query = query.where(AgentRun.status.in_((RunStatus.QUEUED, RunStatus.RUNNING)))
        if db.scalar(query.limit(1)):
            raise Conflict("This agent is already working on that", code="run_in_progress")
    key = f"{user_id}:{idempotency_key}" if idempotency_key else uuid.uuid4().hex
    run_id = db.scalar(
        insert(AgentRun)
        .values(id=uuid.uuid4(), user_id=user_id, workflow=workflow, params=params, trigger=trigger, idempotency_key=key,
                parent_run_id=parent_run_id, schedule_id=schedule_id, status=RunStatus.QUEUED)
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(AgentRun.id)
    )  # fmt: skip
    run = db.scalar(select(AgentRun).where(AgentRun.idempotency_key == key))
    return run, run_id is not None


def start_run(db: Session, user_id: uuid.UUID, workflow: str, params: dict, **options) -> AgentRun:
    """Record a run and queue it. Commits, because the worker must be able to see the row."""
    run, created = create_run(db, user_id, workflow, params, **options)
    db.commit()
    if created:
        try:
            enqueue("run_workflow", str(run.id))
        except Exception as exc:
            run.status, run.error, run.finished_at = (
                RunStatus.FAILED,
                "Could not reach the background workers",
                now(),
            )
            db.commit()
            raise exc
    return run


def get_run(db: Session, user_id: uuid.UUID, run_id: uuid.UUID) -> AgentRun:
    run = db.scalar(
        select(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    if run is None:
        raise NotFound("Agent run not found")
    return run


def list_runs(
    db: Session,
    user_id: uuid.UUID,
    *,
    workflow: str | None = None,
    status: str | None = None,
    page=1,
    page_size=20,
):
    conditions = [AgentRun.user_id == user_id]
    if workflow:
        conditions.append(AgentRun.workflow == workflow)
    if status:
        conditions.append(AgentRun.status == status)
    total = db.scalar(select(func.count(AgentRun.id)).where(*conditions)) or 0
    query = select(AgentRun).where(*conditions).order_by(AgentRun.created_at.desc())
    return list(db.scalars(query.limit(page_size).offset((page - 1) * page_size))), total


def cancel_run(db: Session, user_id: uuid.UUID, run_id: uuid.UUID) -> AgentRun:
    """Stop before the next step. A step that is already running finishes first."""
    run = get_run(db, user_id, run_id)
    if run.status not in ACTIVE:
        raise Conflict("This run has already finished")
    for approval in db.scalars(
        select(AgentApproval).where(
            AgentApproval.run_id == run.id, AgentApproval.status == ApprovalStatus.PENDING
        )
    ):
        approval.status, approval.decided_at, approval.decision_note = (
            ApprovalStatus.REJECTED,
            now(),
            "Run cancelled",
        )
        applications.after_rejection(db, approval, "Run cancelled")
    run.status, run.finished_at = RunStatus.CANCELLED, now()
    db.flush()
    return run


def retry_run(db: Session, user_id: uuid.UUID, run_id: uuid.UUID) -> AgentRun:
    """Continue a failed run from its last completed step."""
    claimed = db.execute(
        update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.user_id == user_id, AgentRun.status == RunStatus.FAILED)
        .values(status=RunStatus.QUEUED, error=None, finished_at=None)
    ).rowcount
    run = get_run(db, user_id, run_id)
    if not claimed:
        raise Conflict("Only failed runs can be retried")
    db.commit()
    enqueue("run_workflow", str(run.id))
    return run


# --- schedules --------------------------------------------------------------------


def next_occurrence(schedule: AutomationSchedule, after: datetime) -> datetime | None:
    """The next local wall-clock time, which stays right across daylight-saving changes."""
    if schedule.frequency == "manual" or not schedule.enabled:
        return None
    local = after.astimezone(ZoneInfo(schedule.timezone))
    for days in range(9):
        candidate = (local + timedelta(days=days)).replace(
            hour=schedule.hour, minute=0, second=0, microsecond=0
        )
        if candidate > local and (schedule.frequency == "daily" or candidate.weekday() == schedule.weekday):
            return candidate.astimezone(ZoneInfo("UTC"))
    return None


def schedule_params(schedule: AutomationSchedule) -> dict:
    return {
        "keywords": schedule.keywords + schedule.categories,
        "locations": schedule.locations,
        "min_match_score": schedule.min_match_score,
        "max_applications": schedule.max_applications_per_day,
        "prepare_applications": schedule.prepare_applications,
    }


def get_schedule(db: Session, user_id: uuid.UUID, schedule_id: uuid.UUID) -> AutomationSchedule:
    schedule = db.scalar(
        select(AutomationSchedule).where(
            AutomationSchedule.id == schedule_id, AutomationSchedule.user_id == user_id
        )
    )
    if schedule is None:
        raise NotFound("Automation not found")
    return schedule


def claim_due_schedules(db: Session) -> list[AgentRun]:
    """Create runs for schedules whose time has come. Safe with several schedulers running at once."""
    due = db.scalars(
        select(AutomationSchedule)
        .where(AutomationSchedule.enabled, AutomationSchedule.next_run_at <= now())
        .with_for_update(skip_locked=True).limit(100)
    )  # fmt: skip
    runs = []
    for schedule in due:
        run, created = create_run(
            db, schedule.user_id, "job_search", schedule_params(schedule), trigger="schedule", schedule_id=schedule.id,
            idempotency_key=f"schedule:{schedule.id}:{schedule.next_run_at.isoformat()}",
        )  # fmt: skip
        if created:
            runs.append(run)
        schedule.last_run_at = now()
        schedule.next_run_at = next_occurrence(schedule, now())
    db.flush()
    return runs


def applications_started_today(db: Session, user_id: uuid.UUID) -> int:
    midnight = now().replace(hour=0, minute=0, second=0, microsecond=0)
    query = select(func.count(AgentRun.id)).where(
        AgentRun.user_id == user_id, AgentRun.workflow == "application", AgentRun.trigger == "agent",
        AgentRun.created_at >= midnight,
    )  # fmt: skip
    return db.scalar(query) or 0
