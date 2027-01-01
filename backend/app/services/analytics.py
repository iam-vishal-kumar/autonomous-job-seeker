"""Dashboard numbers. Every value is a query on the user's own rows."""

import uuid
from datetime import timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.security import now
from app.models import (
    AgentApproval,
    AgentRun,
    AgentTask,
    Application,
    ApplicationEvent,
    ApplicationStatus,
    Interview,
    Job,
    JobMatch,
    SkillGap,
)
from app.services.jobs import visible_to

RELEVANT_SCORE = 60


def summary(db: Session, user_id: uuid.UUID) -> dict:
    counts = dict(
        db.execute(
            select(Application.status, func.count())
            .where(Application.user_id == user_id)
            .group_by(Application.status)
        ).all()
    )

    def reached(status: ApplicationStatus) -> int:
        """Applications that are, or once were, in this status."""
        query = select(func.count(func.distinct(ApplicationEvent.application_id))).where(
            ApplicationEvent.user_id == user_id, ApplicationEvent.to_status == status
        )
        return db.scalar(query) or 0

    def count(model, *conditions) -> int:
        return db.scalar(select(func.count(model.id)).where(*conditions)) or 0

    return {
        "jobs_discovered": count(Job, visible_to(user_id), Job.is_active),
        "relevant_matches": db.scalar(
            select(func.count(JobMatch.id)).join(Job).where(JobMatch.user_id == user_id, Job.is_active, JobMatch.score >= RELEVANT_SCORE)
        ) or 0,
        "saved_jobs": counts.get(ApplicationStatus.SAVED, 0),
        "applications_submitted": count(Application, Application.user_id == user_id, Application.submitted_at.is_not(None)),
        "pending_approvals": count(AgentApproval, AgentApproval.user_id == user_id, AgentApproval.status == "pending"),
        "interviews_scheduled": count(Interview, Interview.user_id == user_id, Interview.status == "scheduled", Interview.ends_at >= now()),
        "offers_received": reached(ApplicationStatus.OFFER),
        "rejected": counts.get(ApplicationStatus.REJECTED, 0),
        "pipeline": [{"status": s.value, "count": counts.get(s.value, 0)} for s in ApplicationStatus],
    }  # fmt: skip


def _daily(db: Session, column, days: int, *conditions) -> dict:
    day = func.date(func.timezone("UTC", column))
    since = now() - timedelta(days=days - 1)
    rows = db.execute(
        select(day, func.count())
        .where(*conditions, column >= since.replace(hour=0, minute=0, second=0, microsecond=0))
        .group_by(day)
    )
    return dict(rows.all())


def charts(db: Session, user_id: uuid.UUID, days: int = 30) -> dict:
    dates = [(now() - timedelta(days=n)).date() for n in range(days - 1, -1, -1)]
    submitted = _daily(db, Application.submitted_at, days, Application.user_id == user_id)
    tasks = _daily(db, AgentTask.created_at, days, AgentTask.user_id == user_id)
    bucket = case((JobMatch.score >= 80, "80-100"), (JobMatch.score >= 60, "60-79"), (JobMatch.score >= 40, "40-59"),
                  (JobMatch.score >= 20, "20-39"), else_="0-19")  # fmt: skip
    spread = dict(db.execute(select(bucket, func.count()).join(Job, Job.id == JobMatch.job_id)
                             .where(JobMatch.user_id == user_id, Job.is_active).group_by(bucket)).all())  # fmt: skip
    gaps = db.scalars(
        select(SkillGap).where(SkillGap.user_id == user_id).order_by(SkillGap.job_count.desc()).limit(10)
    )
    return {
        "applications_over_time": [{"date": d, "count": submitted.get(d, 0)} for d in dates],
        "agent_activity": [{"date": d, "count": tasks.get(d, 0)} for d in dates],
        "match_distribution": [
            {"range": r, "count": spread.get(r, 0)} for r in ("0-19", "20-39", "40-59", "60-79", "80-100")
        ],
        "skill_gaps": [{"skill": g.skill, "job_count": g.job_count, "share": g.share} for g in gaps],
    }


def recent_activity(db: Session, user_id: uuid.UUID, limit: int = 12) -> list[AgentTask]:
    query = (
        select(AgentTask)
        .join(AgentRun)
        .where(AgentTask.user_id == user_id)
        .order_by(AgentTask.created_at.desc())
    )
    return list(db.scalars(query.limit(limit)))
