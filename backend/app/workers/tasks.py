"""Background jobs. Every task can safely run twice."""

import logging
import uuid
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError

from app.agents import runner
from app.core.db import session_scope
from app.core.errors import AppError, UpstreamError
from app.core.redis import LockNotAcquired, distributed_lock
from app.core.security import now
from app.models import (
    AgentApproval,
    AgentRun,
    ApprovalStatus,
    McpToolAuditLog,
    Notification,
    OAuthConnection,
    RefreshToken,
    RunStatus,
)
from app.providers.base import JobQuery
from app.services import applications, approvals, emails, interviews, jobs, matching, resumes, runs
from app.services.notifications import notify
from app.workers.celery_app import celery_app
from app.workers.queue import enqueue

log = logging.getLogger(__name__)
TRANSIENT = {
    "autoretry_for": (OperationalError,),
    "retry_backoff": 5,
    "retry_backoff_max": 300,
    "max_retries": 5,
}


def _task(name: str, **options):
    return celery_app.task(name=f"careersync.{name}", **{**TRANSIENT, **options})


# --- agent runs --------------------------------------------------------------------


@_task("run_workflow", bind=True, max_retries=60)
def run_workflow(self, run_id: str) -> str | None:
    """Start or continue a run. Temporary failures continue from the last finished step, with growing pauses."""
    try:
        return runner.execute_run(uuid.UUID(run_id))
    except LockNotAcquired as exc:
        raise self.retry(countdown=10, exc=exc) from exc
    except runner.RunFailed as exc:
        if exc.retry:
            raise self.retry(countdown=30 * 2 ** min(self.request.retries, 4), exc=exc) from exc
        if exc.expected:
            return RunStatus.FAILED  # the user sees the reason on the run; nothing is broken
        raise


@_task("execute_approval", bind=True, max_retries=60)
def execute_approval(self, approval_id: str) -> str | None:
    """Act on a decision: continue the run that asked, or send what the user approved directly."""
    with session_scope() as db:
        approval = db.get(AgentApproval, uuid.UUID(approval_id))
        if approval is None or approval.status == ApprovalStatus.PENDING:
            return None
        run = db.get(AgentRun, approval.run_id) if approval.run_id else None
        continue_run = run is not None and run.status in (RunStatus.WAITING_APPROVAL, RunStatus.RUNNING)
        run_id, user_id, kind = approval.run_id, approval.user_id, approval.kind
        target = approval.application_id or approval.email_draft_id
        if not continue_run and (
            approval.status != ApprovalStatus.APPROVED or approval.used_at or target is None
        ):
            return None
    if continue_run:
        return (
            run_workflow.apply(args=[str(run_id)], throw=True).get()
            if self.request.is_eager
            else _continue(str(run_id))
        )
    try:
        with session_scope() as db:
            send = applications.submit_approved if kind == "submit_application" else emails.send_approved
            return send(db, user_id, target)["outcome"]
    except AppError as exc:
        with session_scope() as db:
            notify(db, user_id, "action", "An approved action did not go through", body=exc.message,
                   link="/applications?tab=approvals", dedupe_key=f"approval-failed:{approval_id}")  # fmt: skip
        return "failed"


def _continue(run_id: str) -> str:
    enqueue("run_workflow", run_id)
    return "resumed"


@_task("start_due_automations")
def start_due_automations() -> int:
    with session_scope() as db:
        started = [str(run.id) for run in runs.claim_due_schedules(db)]
    for run_id in started:
        enqueue("run_workflow", run_id)
    return len(started)


@_task("sweep_runs")
def sweep_runs() -> int:
    """Pick up runs that were left behind: queued but lost, stuck in a dead worker, or decided but not continued."""
    with session_scope() as db:
        pending = select(AgentApproval.run_id).where(
            AgentApproval.status == ApprovalStatus.PENDING, AgentApproval.run_id.is_not(None)
        )
        left = list(db.scalars(select(AgentRun.id).where(
            ((AgentRun.status == RunStatus.QUEUED) & (AgentRun.updated_at < now() - timedelta(minutes=15)))
            | ((AgentRun.status == RunStatus.RUNNING) & (AgentRun.updated_at < now() - timedelta(minutes=65)))
            | ((AgentRun.status == RunStatus.WAITING_APPROVAL) & AgentRun.id.not_in(pending)
               & (AgentRun.updated_at < now() - timedelta(minutes=5)))
        ).limit(100)))  # fmt: skip
    for run_id in left:
        enqueue("run_workflow", str(run_id))
    return len(left)


@_task("expire_approvals")
def expire_approvals() -> int:
    with session_scope() as db:
        expired = [str(a.id) for a in approvals.expire_old(db) if a.run_id]
    for approval_id in expired:
        enqueue("execute_approval", approval_id)
    return len(expired)


# --- jobs, matching, resumes ----------------------------------------------------------


@_task("discover_jobs", autoretry_for=(OperationalError, UpstreamError), max_retries=3)
def discover_jobs(user_id: str, query: dict) -> dict:
    """Refresh listings for one search, then score them for the user."""
    try:
        with distributed_lock(f"discover:{user_id}", 600), session_scope() as db:
            report = jobs.discover_jobs(db, JobQuery(**query))
            matching.match_jobs(db, uuid.UUID(user_id), report.job_ids)
            return {"fetched": report.fetched, "created": report.created, "updated": report.updated,
                    "duplicates": report.duplicates, "sources": report.sources}  # fmt: skip
    except LockNotAcquired:
        return {"skipped": "already running"}


@_task("match_jobs")
def match_jobs(user_id: str) -> int:
    """Score all active jobs again, for example after the profile changed."""
    try:
        with distributed_lock(f"match:{user_id}", 300), session_scope() as db:
            return len(matching.match_jobs(db, uuid.UUID(user_id)))
    except LockNotAcquired:
        return 0


@_task("generate_resume", autoretry_for=(OperationalError, UpstreamError), max_retries=2)
def generate_resume(user_id: str, job_id: str | None = None) -> str:
    with session_scope() as db:
        version = resumes.generate_resume(db, uuid.UUID(user_id), uuid.UUID(job_id) if job_id else None)
        notify(db, uuid.UUID(user_id), "agent", f"Resume ready: {version.resume.title}", link="/resumes",
               dedupe_key=f"resume:{version.id}")  # fmt: skip
        return str(version.id)


@_task("expire_jobs")
def expire_jobs() -> int:
    with session_scope() as db:
        return jobs.expire_jobs(db)


# --- email and interviews ----------------------------------------------------------------


@_task("sync_mailboxes")
def sync_mailboxes() -> int:
    with session_scope() as db:
        connected = list(
            db.scalars(
                select(OAuthConnection.user_id).where(OAuthConnection.status == "connected").distinct()
            )
        )
    for user_id in connected:
        enqueue("sync_mailbox", str(user_id))
    return len(connected)


@_task("sync_mailbox", autoretry_for=(OperationalError, UpstreamError), max_retries=3)
def sync_mailbox(user_id: str) -> dict:
    try:
        with distributed_lock(f"mail:{user_id}", 300), session_scope() as db:
            return emails.sync_messages(db, uuid.UUID(user_id))
    except LockNotAcquired:
        return {"skipped": "already running"}
    except UpstreamError:
        raise
    except AppError as exc:
        return {"skipped": exc.message}


@_task("interview_reminders")
def interview_reminders() -> int:
    with session_scope() as db:
        return interviews.remind_upcoming(db)


# --- housekeeping -----------------------------------------------------------------------------


@_task("delete_old_data")
def delete_old_data() -> dict:
    """Delete only bookkeeping rows: dead tokens, old audit entries and read notifications."""
    with session_scope() as db:
        return {
            "refresh_tokens": db.execute(delete(RefreshToken).where(RefreshToken.expires_at < now() - timedelta(days=7))).rowcount,
            "mcp_audit": db.execute(delete(McpToolAuditLog).where(McpToolAuditLog.created_at < now() - timedelta(days=180))).rowcount,
            "notifications": db.execute(delete(Notification).where(
                Notification.read_at < now() - timedelta(days=90), Notification.kind != "reminder")).rowcount,
        }  # fmt: skip
