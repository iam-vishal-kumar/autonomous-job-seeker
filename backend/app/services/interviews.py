"""Scheduled interviews, calendar sync, and mock interviews."""

import uuid
from datetime import datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import client as ai
from app.core.errors import Conflict, Invalid, NotFound
from app.core.security import now
from app.integrations.mail_calendar import open_account
from app.models import ApplicationStatus, Interview, MockInterview
from app.services import applications
from app.services import profile as profiles
from app.services.jobs import get_job
from app.services.notifications import notify


def list_interviews(
    db: Session, user_id: uuid.UUID, *, upcoming_only: bool = False, limit: int = 100
) -> list[Interview]:
    query = select(Interview).where(Interview.user_id == user_id)
    if upcoming_only:
        query = query.where(Interview.ends_at >= now(), Interview.status == "scheduled").order_by(
            Interview.starts_at
        )
    else:
        query = query.order_by(Interview.starts_at.desc())
    return list(db.scalars(query.limit(limit)))


def get_interview(db: Session, user_id: uuid.UUID, interview_id: uuid.UUID) -> Interview:
    interview = db.scalar(select(Interview).where(Interview.id == interview_id, Interview.user_id == user_id))
    if interview is None:
        raise NotFound("Interview not found")
    return interview


def _check_times(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise Invalid("The interview must end after it starts")
    if ends_at - starts_at > timedelta(hours=12):
        raise Invalid("An interview cannot be longer than 12 hours")


def create_interview(db: Session, user_id: uuid.UUID, data: dict, actor: str = "user") -> Interview:
    _check_times(data["starts_at"], data["ends_at"])
    if data.get("application_id"):
        app = applications.get_application(db, user_id, data["application_id"])
        if app.submitted_at and app.status in (
            ApplicationStatus.APPLIED,
            ApplicationStatus.ASSESSMENT,
            ApplicationStatus.SHORTLISTED,
        ):
            applications.change_status(
                db, user_id, app.id, ApplicationStatus.INTERVIEW, "Interview scheduled", actor=actor
            )
    interview = Interview(user_id=user_id, status="scheduled", **data)
    db.add(interview)
    db.flush()
    return interview


def update_interview(db: Session, user_id: uuid.UUID, interview_id: uuid.UUID, changes: dict) -> Interview:
    interview = get_interview(db, user_id, interview_id)
    _check_times(changes.get("starts_at", interview.starts_at), changes.get("ends_at", interview.ends_at))
    for name, value in changes.items():
        setattr(interview, name, value)
    if {"title", "starts_at", "ends_at", "location", "notes"} & changes.keys():
        interview.calendar_synced_at = None  # the calendar copy is out of date
    db.flush()
    return interview


def sync_to_calendar(db: Session, user_id: uuid.UUID, interview_id: uuid.UUID, transport=None) -> Interview:
    """Create or replace the calendar event. Marked as synced only once the provider returns its id."""
    interview = get_interview(db, user_id, interview_id)
    if interview.status != "scheduled":
        raise Conflict("Only scheduled interviews can be added to your calendar")
    with open_account(db, user_id, interview.calendar_provider, transport) as account:
        if interview.calendar_event_id and account.provider == "microsoft":
            account.delete_event(interview.calendar_event_id)
        # Microsoft ignores a repeated transaction id for a changed event, so vary it with the edit time.
        key = (
            interview.id
            if account.provider == "google"
            else uuid.uuid5(interview.id, interview.updated_at.isoformat())
        )
        interview.calendar_event_id = account.create_event(
            key, interview.title, interview.starts_at, interview.ends_at, interview.location, interview.notes
        )
        interview.calendar_provider, interview.calendar_synced_at = account.provider, now()
    db.flush()
    return interview


def delete_interview(db: Session, user_id: uuid.UUID, interview_id: uuid.UUID, transport=None) -> None:
    interview = get_interview(db, user_id, interview_id)
    if interview.calendar_event_id:
        with open_account(db, user_id, interview.calendar_provider, transport) as account:
            account.delete_event(interview.calendar_event_id)
    db.delete(interview)
    db.flush()


def availability(db: Session, user_id: uuid.UUID, start: datetime, end: datetime, transport=None) -> dict:
    if not start < end <= start + timedelta(days=31):
        raise Invalid("Choose a period of up to 31 days")
    with open_account(db, user_id, transport=transport) as account:
        return {
            "provider": account.provider,
            "busy": [{"start": s, "end": e} for s, e in account.busy(start, end)],
        }


def remind_upcoming(db: Session) -> int:
    """Notify about interviews in the next 24 hours, once per interview and start time."""
    query = select(Interview).where(
        Interview.status == "scheduled", Interview.starts_at.between(now(), now() + timedelta(hours=24))
    )
    return sum(
        notify(db, i.user_id, "interview", f"Interview soon: {i.title}", body=f"Starts {i.starts_at:%d %b %Y %H:%M} UTC",
               link="/resumes?tab=interviews", application_id=i.application_id,
               dedupe_key=f"interview:{i.id}:{i.starts_at:%Y%m%d%H%M}")
        for i in db.scalars(query)
    )  # fmt: skip


# --- mock interviews --------------------------------------------------------------


class Question(BaseModel):
    question: str
    category: str = Field(description="technical, behavioural, situational or motivation")
    why: str = Field(description="One sentence: what the interviewer wants to learn")


class QuestionSet(BaseModel):
    questions: list[Question]


class Evaluation(BaseModel):
    score: int = Field(description="1 (poor) to 10 (excellent)", ge=1, le=10)
    strengths: list[str]
    improvements: list[str]
    example_structure: str = Field(
        description="How to structure a better answer, without inventing facts about the candidate"
    )


class Summary(BaseModel):
    overall: str
    strengths: list[str]
    focus_areas: list[str]


def list_mock_interviews(db: Session, user_id: uuid.UUID) -> list[MockInterview]:
    return list(
        db.scalars(
            select(MockInterview)
            .where(MockInterview.user_id == user_id)
            .order_by(MockInterview.created_at.desc())
            .limit(50)
        )
    )


def get_mock(db: Session, user_id: uuid.UUID, mock_id: uuid.UUID, *, lock: bool = False) -> MockInterview:
    query = select(MockInterview).where(MockInterview.id == mock_id, MockInterview.user_id == user_id)
    mock = db.scalar(query.with_for_update().execution_options(populate_existing=True) if lock else query)
    if mock is None:
        raise NotFound("Mock interview not found")
    return mock


def start_mock(
    db: Session, user_id: uuid.UUID, *, job_id: uuid.UUID | None, role: str | None, count: int = 6
) -> MockInterview:
    ai.require_ai()
    snap = profiles.snapshot(db, user_id)
    if job_id:
        job = get_job(db, user_id, job_id)
        title, target = (
            f"{job.title} at {job.company}",
            ai.tagged("job_listing", f"{job.title}\n{job.description[:20_000]}"),
        )
    elif role:
        title, target = role, f"Target role: {role}"
    else:
        raise Invalid("Choose a job or enter a role")
    db.commit()
    answer, _ = ai.generate(
        f"<candidate>\n{ai.as_json(snap)}\n</candidate>\n\n{target}\n\nWrite {count} interview questions, from warm-up to hard.",
        QuestionSet,
        system="You are an experienced interviewer. Mix question types to suit the role and refer to the candidate's real background.",
    )
    mock = MockInterview(
        user_id=user_id,
        job_id=job_id,
        title=title[:300],
        questions=[q.model_dump() for q in answer.questions[:count]],
    )
    db.add(mock)
    db.flush()
    return mock


def answer_question(
    db: Session, user_id: uuid.UUID, mock_id: uuid.UUID, index: int, answer: str
) -> MockInterview:
    mock = get_mock(db, user_id, mock_id)
    if mock.status != "in_progress":
        raise Conflict("This mock interview is finished")
    if not 0 <= index < len(mock.questions):
        raise NotFound("Question not found")
    question, title = mock.questions[index], mock.title
    db.commit()
    evaluation, _ = ai.generate(
        f"Role: {title}\nQuestion: {question['question']}\n{ai.tagged('candidate_answer', answer)}\n\nEvaluate the answer.",
        Evaluation,
        system="You coach candidates. Be honest and specific. Judge only what was said.",
    )
    mock = get_mock(db, user_id, mock_id, lock=True)
    questions = [dict(q) for q in mock.questions]
    questions[index] |= {"answer": answer, "evaluation": evaluation.model_dump()}
    mock.questions = questions
    db.flush()
    return mock


def finish_mock(db: Session, user_id: uuid.UUID, mock_id: uuid.UUID) -> MockInterview:
    mock = get_mock(db, user_id, mock_id)
    answered = [q for q in mock.questions if q.get("answer")]
    if not answered:
        raise Invalid("Answer at least one question first")
    db.commit()
    summary, _ = ai.generate(
        f"Role: {mock.title}\n{ai.tagged('candidate_answer', ai.as_json(answered))}\n\nSummarise this practice interview.",
        Summary,
        system="You coach candidates. Be honest, specific and brief.",
    )
    mock = get_mock(db, user_id, mock_id, lock=True)
    mock.summary, mock.status = summary.model_dump(), "completed"
    db.flush()
    return mock
