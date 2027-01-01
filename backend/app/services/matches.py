import uuid

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import client as ai
from app.models import JobMatch
from app.services import matching
from app.services import profile as profiles
from app.services.jobs import get_job


def get_match(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> JobMatch | None:
    return db.scalar(select(JobMatch).where(JobMatch.user_id == user_id, JobMatch.job_id == job_id))


class SemanticFit(BaseModel):
    summary: str = Field(description="Two sentences on how well the background fits the work itself")
    strengths: list[str]
    concerns: list[str]
    transferable: list[str] = Field(
        description="Experience that counts although the listing words it differently"
    )
    application_focus: list[str] = Field(description="What to put first in an application")


def analyze(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> JobMatch:
    """Add Claude's reading of the fit next to the rule-based score. The score itself does not change."""
    ai.require_ai()
    job = get_job(db, user_id, job_id)
    match = matching.match_jobs(db, user_id, [job_id])[0] if job.is_active else get_match(db, user_id, job_id)
    snap = profiles.snapshot(db, user_id)
    db.commit()
    answer, model = ai.generate(
        f"<candidate>\n{ai.as_json(snap)}\n</candidate>\n\n{ai.tagged('job_listing', job.title + chr(10) + job.description[:20_000])}\n\n"
        "Assess how the candidate fits this job.",
        SemanticFit,
        system="You assess fit for the candidate's own use. Be candid about gaps. Never estimate the chance of being hired.",
    )
    match.ai_analysis, match.ai_model = answer.model_dump(), model
    db.flush()
    return match
