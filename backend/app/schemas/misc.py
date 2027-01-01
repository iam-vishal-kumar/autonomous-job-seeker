"""Schemas for resumes, agents, MCP, automation, email, interviews, analytics and notifications."""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal
from zoneinfo import available_timezones

from pydantic import AfterValidator, AwareDatetime, EmailStr, Field, StringConstraints

from app.schemas.common import Input, LongText, Output, Record, Text, TextList
from app.schemas.resume import ResumeContent

# --- resumes ---------------------------------------------------------------------


class VersionSummary(Record):
    version: int
    generator: str
    model: str | None
    note: str | None
    file_name: str | None
    parse_status: str | None


class VersionOut(VersionSummary):
    resume_id: uuid.UUID
    content: dict
    raw_text: str | None
    parsed: dict | None


class ResumeOut(Record):
    title: str
    kind: str
    is_primary: bool
    job_id: uuid.UUID | None
    updated_at: datetime
    versions: list[VersionSummary]


class GenerateResumeIn(Input):
    job_id: uuid.UUID | None = None
    use_ai: bool = True


class EditResumeIn(Input):
    content: ResumeContent
    note: Annotated[str, StringConstraints(max_length=300)] | None = None


class LetterOut(Record):
    job_id: uuid.UUID
    version: int
    content: str
    requirements_referenced: list[str]
    generator: str
    model: str | None


class LetterIn(Input):
    job_id: uuid.UUID
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=10_000)]


class JobRef(Input):
    job_id: uuid.UUID


# --- agents ----------------------------------------------------------------------


class RunParams(Input):
    job_id: uuid.UUID | None = None
    resume_version_id: uuid.UUID | None = None
    keywords: Annotated[TextList, Field(max_length=5)] = []
    locations: Annotated[TextList, Field(max_length=5)] = []
    min_match_score: int | None = Field(default=None, ge=0, le=100)
    max_applications: int | None = Field(default=None, ge=0, le=25)
    prepare_applications: bool | None = None


class RunIn(Input):
    workflow: Literal[
        "job_search", "application", "profile_analysis", "career_plan", "email_follow_up", "interview_prep"
    ]
    params: RunParams = RunParams()


class RunOut(Record):
    workflow: str
    trigger: str
    status: str
    parent_run_id: uuid.UUID | None
    params: dict
    result: dict | None
    error: str | None
    current_node: str | None
    attempts: int
    started_at: datetime | None
    finished_at: datetime | None


class TaskOut(Record):
    run_id: uuid.UUID
    agent: str
    node: str
    status: str
    summary: str | None
    error: str | None
    duration_ms: int | None
    input_tokens: int
    output_tokens: int


class RunDetail(RunOut):
    tasks: list[TaskOut]


class AgentOut(Output):
    key: str
    name: str
    description: str
    tools: list[str]
    last_status: str | None
    last_used_at: datetime | None
    completed: int
    failed: int


class AgentCenter(Output):
    ai_configured: bool
    model: str
    agents: list[AgentOut]
    workflows: list[dict]


# --- MCP -------------------------------------------------------------------------


class McpServerOut(Output):
    key: str
    name: str
    description: str
    enabled: bool
    transport: str
    tools: list[dict]
    scopes: list[str]
    last_status: str | None
    last_error: str | None
    last_checked_at: datetime | None


class McpTokenIn(Input):
    server: Annotated[str, StringConstraints(max_length=40)]
    scopes: list[Annotated[str, StringConstraints(max_length=40)]] = Field(min_length=1, max_length=10)


class McpTokenOut(Output):
    token: str
    server: str
    scopes: list[str]
    expires_at: datetime
    url: str


class AuditOut(Record):
    server: str
    tool: str
    status: str
    run_id: uuid.UUID | None
    arguments: dict
    error: str | None
    duration_ms: int


class EnabledIn(Input):
    enabled: bool


# --- automation -------------------------------------------------------------------


def _timezone(value: str) -> str:
    if value not in available_timezones():
        raise ValueError("unknown time zone")
    return value


class ScheduleIn(Input):
    name: Text
    frequency: Literal["manual", "daily", "weekly"]
    hour: int = Field(default=9, ge=0, le=23)
    weekday: int = Field(default=0, ge=0, le=6)
    timezone: Annotated[str, AfterValidator(_timezone)] = "UTC"
    keywords: Annotated[TextList, Field(max_length=5)] = []
    locations: Annotated[TextList, Field(max_length=5)] = []
    categories: Annotated[TextList, Field(max_length=5)] = []
    min_match_score: int = Field(default=60, ge=0, le=100)
    max_applications_per_day: int = Field(default=3, ge=0, le=25)
    prepare_applications: bool = True
    enabled: bool = True


class ScheduleOut(ScheduleIn, Output):
    model_config = {"from_attributes": True, "extra": "ignore"}
    id: uuid.UUID
    created_at: datetime
    next_run_at: datetime | None
    last_run_at: datetime | None


# --- email ------------------------------------------------------------------------


class EmailMessageOut(Record):
    provider: str
    sender: str
    subject: str
    snippet: str
    received_at: datetime
    category: str
    application_id: uuid.UUID | None


class EmailDraftOut(Record):
    application_id: uuid.UUID | None
    provider: str | None
    to_address: str
    subject: str
    body: str
    status: str
    generator: str
    provider_message_id: str | None
    sent_at: datetime | None
    last_error: str | None


class EmailDraftIn(Input):
    to_address: EmailStr | Literal[""] = ""
    subject: Text
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)]
    application_id: uuid.UUID | None = None


class EmailDraftUpdate(Input):
    to_address: EmailStr | None = None
    subject: Text | None = None
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)] | None = (
        None
    )


class FollowUpIn(Input):
    application_id: uuid.UUID
    to_address: EmailStr | Literal[""] = ""
    purpose: Annotated[str, StringConstraints(max_length=300)] = ""


class ConnectionOut(Output):
    key: str
    name: str
    configured: bool
    connected: bool
    account_email: str | None
    status: str | None
    last_error: str | None
    setup: str | None


# --- interviews -------------------------------------------------------------------


class InterviewIn(Input):
    title: Text
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    location: Text | None = None
    notes: LongText | None = None
    application_id: uuid.UUID | None = None


class InterviewUpdate(Input):
    title: Text | None = None
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    location: Text | None = None
    notes: LongText | None = None
    status: Literal["scheduled", "completed", "cancelled"] | None = None


class InterviewOut(Record):
    title: str
    starts_at: datetime
    ends_at: datetime
    location: str | None
    notes: str | None
    status: str
    application_id: uuid.UUID | None
    calendar_provider: str | None
    calendar_synced_at: datetime | None


class MockIn(Input):
    job_id: uuid.UUID | None = None
    role: Text | None = None
    questions: int = Field(default=6, ge=3, le=10)


class AnswerIn(Input):
    question: int = Field(ge=0, le=20)
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]


class MockOut(Record):
    title: str
    status: str
    job_id: uuid.UUID | None
    questions: list[dict[str, Any]]
    summary: dict | None


# --- dashboard and notifications ------------------------------------------------------


class SummaryOut(Output):
    jobs_discovered: int
    relevant_matches: int
    saved_jobs: int
    applications_submitted: int
    pending_approvals: int
    interviews_scheduled: int
    offers_received: int
    rejected: int
    pipeline: list[dict]


class DayCount(Output):
    date: date
    count: int


class ChartsOut(Output):
    applications_over_time: list[DayCount]
    agent_activity: list[DayCount]
    match_distribution: list[dict]
    skill_gaps: list[dict]


class NotificationOut(Record):
    kind: str
    title: str
    body: str | None
    link: str | None
    application_id: uuid.UUID | None
    due_at: datetime
    read_at: datetime | None
    completed_at: datetime | None


class NotificationPage(Output):
    items: list[NotificationOut]
    total: int
    unread: int
    page: int
    page_size: int
