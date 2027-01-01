"""Database schema. Everything a user owns carries user_id and is removed with the user."""

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map = {
        str: Text,
        datetime: DateTime(timezone=True),
        list[str]: ARRAY(Text),
        dict: JSONB,
        list[dict]: JSONB,
    }


class Entity(Base):
    __abstract__ = True
    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


def owner(index: bool = True):
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=index)


def text_list():
    return mapped_column(ARRAY(Text), default=list, server_default=text("'{}'::text[]"))


def json_dict():
    return mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))


def json_list():
    return mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))


def one_of(column: str, values: type[enum.StrEnum]) -> CheckConstraint:
    allowed = ", ".join(f"'{v.value}'" for v in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=column)


class Role(enum.StrEnum):
    USER = "user"
    ADMIN = "admin"


class ApplicationStatus(enum.StrEnum):
    DISCOVERED = "discovered"
    SAVED = "saved"
    MATCHED = "matched"
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPLIED = "applied"
    ASSESSMENT = "assessment"
    INTERVIEW = "interview"
    SHORTLISTED = "shortlisted"
    REJECTED = "rejected"
    OFFER = "offer"
    WITHDRAWN = "withdrawn"


class RunStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ApprovalStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class ApprovalKind(enum.StrEnum):
    SUBMIT_APPLICATION = "submit_application"
    SEND_EMAIL = "send_email"


# --- identity -----------------------------------------------------------------


class User(Entity):
    __tablename__ = "users"
    __table_args__ = (one_of("role", Role), CheckConstraint("email = lower(email)", name="email_lowercase"))

    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str]
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default=Role.USER, server_default="user")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    last_login_at: Mapped[datetime | None]

    profile: Mapped["UserProfile"] = relationship(back_populates="user", cascade="all, delete-orphan")


class RefreshToken(Entity):
    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = owner()
    family_id: Mapped[uuid.UUID] = mapped_column(index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    user_agent: Mapped[str | None] = mapped_column(String(300))


class OAuthConnection(Entity):
    __tablename__ = "oauth_connections"
    __table_args__ = (UniqueConstraint("user_id", "provider"),)

    user_id: Mapped[uuid.UUID] = owner(index=False)
    provider: Mapped[str] = mapped_column(String(20))
    account_email: Mapped[str | None]
    scopes: Mapped[list[str]] = text_list()
    access_token_encrypted: Mapped[str]
    refresh_token_encrypted: Mapped[str | None]
    expires_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(20), default="connected", server_default="connected")
    last_error: Mapped[str | None]


# --- candidate ----------------------------------------------------------------


class UserProfile(Entity):
    __tablename__ = "user_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    headline: Mapped[str | None]
    summary: Mapped[str | None]
    career_objective: Mapped[str | None]
    phone: Mapped[str | None] = mapped_column(String(40))
    location: Mapped[str | None]
    country: Mapped[str | None]
    linkedin_url: Mapped[str | None]
    github_url: Mapped[str | None]
    portfolio_url: Mapped[str | None]
    # Job preferences
    target_roles: Mapped[list[str]] = text_list()
    preferred_locations: Mapped[list[str]] = text_list()
    work_modes: Mapped[list[str]] = text_list()
    employment_types: Mapped[list[str]] = text_list()
    preferred_industries: Mapped[list[str]] = text_list()
    experience_level: Mapped[str | None] = mapped_column(String(20))
    expected_salary_min: Mapped[int | None] = mapped_column(BigInteger)
    expected_salary_currency: Mapped[str | None] = mapped_column(String(3))

    user: Mapped[User] = relationship(back_populates="profile")


class Education(Entity):
    __tablename__ = "educations"

    user_id: Mapped[uuid.UUID] = owner()
    degree: Mapped[str]
    branch: Mapped[str | None]
    university: Mapped[str]
    start_date: Mapped[date | None] = mapped_column(Date)
    graduation_date: Mapped[date | None] = mapped_column(Date)
    cgpa: Mapped[str | None] = mapped_column(String(20))
    achievements: Mapped[list[str]] = text_list()


class Experience(Entity):
    __tablename__ = "experiences"

    user_id: Mapped[uuid.UUID] = owner()
    company: Mapped[str]
    position: Mapped[str]
    employment_type: Mapped[str | None] = mapped_column(String(30))
    location: Mapped[str | None]
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    responsibilities: Mapped[list[str]] = text_list()
    achievements: Mapped[list[str]] = text_list()


class Skill(Entity):
    __tablename__ = "skills"
    __table_args__ = (Index("uq_skills_user_id_name", "user_id", text("lower(name)"), unique=True),)

    user_id: Mapped[uuid.UUID] = owner(index=False)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str | None] = mapped_column(String(80))
    proficiency: Mapped[str | None] = mapped_column(String(20))
    years: Mapped[float | None] = mapped_column(Float)


class Project(Entity):
    __tablename__ = "projects"

    user_id: Mapped[uuid.UUID] = owner()
    title: Mapped[str]
    description: Mapped[str | None]
    technologies: Mapped[list[str]] = text_list()
    github_url: Mapped[str | None]
    live_url: Mapped[str | None]


class Certification(Entity):
    __tablename__ = "certifications"

    user_id: Mapped[uuid.UUID] = owner()
    name: Mapped[str]
    issuer: Mapped[str | None]
    issue_date: Mapped[date | None] = mapped_column(Date)
    credential_url: Mapped[str | None]


# --- jobs ---------------------------------------------------------------------


class JobSource(Entity):
    __tablename__ = "job_sources"

    key: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str]
    kind: Mapped[str] = mapped_column(String(40))
    homepage: Mapped[str | None]
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    last_run_at: Mapped[datetime | None]
    last_status: Mapped[str | None] = mapped_column(String(30))
    last_error: Mapped[str | None]
    last_count: Mapped[int | None]


class Job(Entity):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id"),
        Index("ix_jobs_active_posted", "is_active", "posted_at"),
        Index("ix_jobs_required_skills", "required_skills", postgresql_using="gin"),
        Index(
            "ix_jobs_search",
            text(
                "to_tsvector('english'::regconfig, (((title || ' '::text) || company) || ' '::text) || description)"
            ),
            postgresql_using="gin",
        ),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_sources.id", ondelete="RESTRICT"))
    # Set for jobs a user typed in; those are visible to that user only.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    external_id: Mapped[str] = mapped_column(String(300))
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str]
    company: Mapped[str] = mapped_column(Text, index=True)
    company_info: Mapped[dict] = json_dict()
    description: Mapped[str]
    requirements: Mapped[list[str]] = text_list()
    responsibilities: Mapped[list[str]] = text_list()
    location: Mapped[str | None]
    work_mode: Mapped[str | None] = mapped_column(String(20))
    employment_type: Mapped[str | None] = mapped_column(String(30))
    salary_min: Mapped[int | None] = mapped_column(BigInteger)
    salary_max: Mapped[int | None] = mapped_column(BigInteger)
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    salary_text: Mapped[str | None]
    required_skills: Mapped[list[str]] = text_list()
    experience_level: Mapped[str | None] = mapped_column(String(20))
    min_years: Mapped[int | None]
    apply_url: Mapped[str]
    source_url: Mapped[str]
    alternate_sources: Mapped[list[dict]] = json_list()
    posted_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    last_verified_at: Mapped[datetime]
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))

    source: Mapped[JobSource] = relationship(lazy="joined")


class JobMatch(Entity):
    __tablename__ = "job_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        Index("ix_job_matches_user_score", "user_id", "score"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
    )

    user_id: Mapped[uuid.UUID] = owner(index=False)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    score: Mapped[int]
    components: Mapped[list[dict]] = json_list()
    matching_skills: Mapped[list[str]] = text_list()
    missing_skills: Mapped[list[str]] = text_list()
    explanation: Mapped[str]
    recommendations: Mapped[list[str]] = text_list()
    algorithm_version: Mapped[str] = mapped_column(String(20))
    ai_analysis: Mapped[dict | None] = mapped_column(JSONB)
    ai_model: Mapped[str | None] = mapped_column(String(60))

    job: Mapped[Job] = relationship()


class SkillGap(Entity):
    __tablename__ = "skill_gaps"
    __table_args__ = (UniqueConstraint("user_id", "skill"),)

    user_id: Mapped[uuid.UUID] = owner(index=False)
    skill: Mapped[str] = mapped_column(String(120))
    job_count: Mapped[int]
    share: Mapped[float]


# --- documents ----------------------------------------------------------------


class Resume(Entity):
    __tablename__ = "resumes"

    user_id: Mapped[uuid.UUID] = owner()
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), index=True)
    title: Mapped[str]
    kind: Mapped[str] = mapped_column(String(20))  # uploaded | general | job_specific
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))

    versions: Mapped[list["ResumeVersion"]] = relationship(
        back_populates="resume", cascade="all, delete-orphan", order_by="ResumeVersion.version.desc()"
    )


class ResumeVersion(Entity):
    __tablename__ = "resume_versions"
    __table_args__ = (UniqueConstraint("resume_id", "version"),)

    resume_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"))
    version: Mapped[int]
    content: Mapped[dict] = json_dict()
    raw_text: Mapped[str | None]
    generator: Mapped[str] = mapped_column(String(20))  # upload | profile | gemini | user
    model: Mapped[str | None] = mapped_column(String(60))
    note: Mapped[str | None]
    file_name: Mapped[str | None]
    file_key: Mapped[str | None]
    file_mime: Mapped[str | None]
    file_sha256: Mapped[str | None] = mapped_column(String(64))
    parse_status: Mapped[str | None] = mapped_column(String(20))
    parsed: Mapped[dict | None] = mapped_column(JSONB)

    resume: Mapped[Resume] = relationship(back_populates="versions")


class CoverLetter(Entity):
    __tablename__ = "cover_letters"
    __table_args__ = (UniqueConstraint("user_id", "job_id", "version"),)

    user_id: Mapped[uuid.UUID] = owner(index=False)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    version: Mapped[int]
    content: Mapped[str]
    requirements_referenced: Mapped[list[str]] = text_list()
    generator: Mapped[str] = mapped_column(String(20))
    model: Mapped[str | None] = mapped_column(String(60))


# --- applications -------------------------------------------------------------


class Application(Entity):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),  # one application per job
        Index("ix_applications_user_status", "user_id", "status"),
        one_of("status", ApplicationStatus),
    )

    user_id: Mapped[uuid.UUID] = owner(index=False)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="RESTRICT"), index=True)
    status: Mapped[str] = mapped_column(String(30), default=ApplicationStatus.SAVED)
    resume_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL")
    )
    cover_letter_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cover_letters.id", ondelete="SET NULL")
    )
    form_data: Mapped[dict] = json_dict()
    submission_method: Mapped[str | None] = mapped_column(String(30))
    submission_reference: Mapped[str | None]
    confirmed_by: Mapped[str | None] = mapped_column(String(20))  # provider | user
    submitted_at: Mapped[datetime | None]

    job: Mapped[Job] = relationship()
    resume_version: Mapped[ResumeVersion | None] = relationship()
    cover_letter: Mapped[CoverLetter | None] = relationship()
    events: Mapped[list["ApplicationEvent"]] = relationship(
        cascade="all, delete-orphan", order_by="ApplicationEvent.created_at"
    )


class ApplicationEvent(Entity):
    __tablename__ = "application_events"

    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = owner()
    kind: Mapped[str] = mapped_column(String(30))  # status | note | reminder | document | approval
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str | None] = mapped_column(String(30))
    detail: Mapped[str | None]
    actor: Mapped[str] = mapped_column(String(20), default="user", server_default="user")


# --- agents -------------------------------------------------------------------


class AgentRun(Entity):
    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_agent_runs_user_created", "user_id", "created_at"),
        one_of("status", RunStatus),
    )

    user_id: Mapped[uuid.UUID] = owner(index=False)
    workflow: Mapped[str] = mapped_column(String(40))
    trigger: Mapped[str] = mapped_column(String(20), default="manual")
    status: Mapped[str] = mapped_column(String(30), default=RunStatus.QUEUED, index=True)
    parent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("automation_schedules.id", ondelete="SET NULL")
    )
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    params: Mapped[dict] = json_dict()
    result: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None]
    current_node: Mapped[str | None] = mapped_column(String(60))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    tasks: Mapped[list["AgentTask"]] = relationship(
        cascade="all, delete-orphan", order_by="AgentTask.created_at"
    )


class AgentTask(Entity):
    __tablename__ = "agent_tasks"

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = owner()
    agent: Mapped[str] = mapped_column(String(40))
    node: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20))  # running | completed | failed | waiting | skipped
    summary: Mapped[str | None]
    error: Mapped[str | None]
    duration_ms: Mapped[int | None]
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class AgentApproval(Entity):
    __tablename__ = "agent_approvals"
    __table_args__ = (
        Index("ix_agent_approvals_user_status", "user_id", "status"),
        one_of("status", ApprovalStatus),
        one_of("kind", ApprovalKind),
        # At most one open request per application or email.
        Index(
            "uq_agent_approvals_open_application",
            "application_id",
            unique=True,
            postgresql_where=text("status = 'pending' AND application_id IS NOT NULL"),
        ),
        Index(
            "uq_agent_approvals_open_email",
            "email_draft_id",
            unique=True,
            postgresql_where=text("status = 'pending' AND email_draft_id IS NOT NULL"),
        ),
    )

    user_id: Mapped[uuid.UUID] = owner(index=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default=ApprovalStatus.PENDING)
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE")
    )
    email_draft_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("email_drafts.id", ondelete="CASCADE")
    )
    # Exactly what the user was shown. The hash is checked again before acting on it.
    payload: Mapped[dict] = json_dict()
    payload_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime]
    decided_at: Mapped[datetime | None]
    used_at: Mapped[datetime | None]
    decision_note: Mapped[str | None]


class McpServerRecord(Entity):
    __tablename__ = "mcp_servers"

    key: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str]
    description: Mapped[str]
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    tools: Mapped[list[dict]] = json_list()
    last_status: Mapped[str | None] = mapped_column(String(20))
    last_error: Mapped[str | None]
    last_checked_at: Mapped[datetime | None]


class McpToolAuditLog(Entity):
    __tablename__ = "mcp_tool_audit_logs"
    __table_args__ = (Index("ix_mcp_tool_audit_logs_user_created", "user_id", "created_at"),)

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    server: Mapped[str] = mapped_column(String(40))
    tool: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20))  # ok | denied | error
    arguments: Mapped[dict] = json_dict()
    error: Mapped[str | None]
    duration_ms: Mapped[int]


class AutomationSchedule(Entity):
    __tablename__ = "automation_schedules"
    __table_args__ = (
        Index("ix_automation_schedules_due", "enabled", "next_run_at"),
        CheckConstraint("frequency IN ('manual', 'daily', 'weekly')", name="frequency"),
        CheckConstraint("hour BETWEEN 0 AND 23", name="hour"),
        CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday"),
        CheckConstraint("min_match_score BETWEEN 0 AND 100", name="min_match_score"),
        CheckConstraint("max_applications_per_day BETWEEN 0 AND 25", name="max_applications"),
    )

    user_id: Mapped[uuid.UUID] = owner()
    name: Mapped[str]
    frequency: Mapped[str] = mapped_column(String(10))
    hour: Mapped[int] = mapped_column(Integer, default=9)
    weekday: Mapped[int] = mapped_column(Integer, default=0)
    timezone: Mapped[str] = mapped_column(String(60), default="UTC")
    keywords: Mapped[list[str]] = text_list()
    locations: Mapped[list[str]] = text_list()
    categories: Mapped[list[str]] = text_list()
    min_match_score: Mapped[int] = mapped_column(Integer, default=60)
    max_applications_per_day: Mapped[int] = mapped_column(Integer, default=3)
    prepare_applications: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[datetime | None]
    last_run_at: Mapped[datetime | None]


class DeadLetterTask(Entity):
    """A background task that used up its retries."""

    __tablename__ = "dead_letter_tasks"

    task_id: Mapped[str] = mapped_column(String(100), index=True)
    task_name: Mapped[str]
    arguments: Mapped[dict] = json_dict()
    error: Mapped[str]
    retries: Mapped[int]
    resolved_at: Mapped[datetime | None]


# --- email, interviews, notifications -------------------------------------------


class EmailDraft(Entity):
    __tablename__ = "email_drafts"

    user_id: Mapped[uuid.UUID] = owner()
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), index=True
    )
    provider: Mapped[str | None] = mapped_column(String(20))
    to_address: Mapped[str]
    subject: Mapped[str]
    body: Mapped[str]
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|pending_approval|sent|failed
    generator: Mapped[str] = mapped_column(String(20), default="user")
    provider_message_id: Mapped[str | None]
    sent_at: Mapped[datetime | None]
    last_error: Mapped[str | None]


class EmailMessage(Entity):
    """A recruitment email read, with permission, from a connected mailbox."""

    __tablename__ = "email_messages"
    __table_args__ = (UniqueConstraint("user_id", "provider", "provider_message_id"),)

    user_id: Mapped[uuid.UUID] = owner(index=False)
    provider: Mapped[str] = mapped_column(String(20))
    provider_message_id: Mapped[str]
    sender: Mapped[str]
    subject: Mapped[str]
    snippet: Mapped[str]
    received_at: Mapped[datetime] = mapped_column(index=True)
    category: Mapped[str] = mapped_column(String(30))
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL")
    )


class Interview(Entity):
    __tablename__ = "interviews"
    __table_args__ = (
        Index("ix_interviews_user_starts", "user_id", "starts_at"),
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
    )

    user_id: Mapped[uuid.UUID] = owner(index=False)
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE")
    )
    title: Mapped[str]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    location: Mapped[str | None]
    notes: Mapped[str | None]
    status: Mapped[str] = mapped_column(String(20), default="scheduled", server_default="scheduled")
    calendar_provider: Mapped[str | None] = mapped_column(String(20))
    calendar_event_id: Mapped[str | None]
    calendar_synced_at: Mapped[datetime | None]


class MockInterview(Entity):
    __tablename__ = "mock_interviews"

    user_id: Mapped[uuid.UUID] = owner()
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    title: Mapped[str]
    status: Mapped[str] = mapped_column(String(20), default="in_progress")
    questions: Mapped[list[dict]] = json_list()  # {question, category, why, answer?, evaluation?}
    summary: Mapped[dict | None] = mapped_column(JSONB)


class Notification(Entity):
    """In-app notifications and reminders. A reminder is one with a future `due_at`."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key"),
        Index("ix_notifications_user_due", "user_id", "due_at"),
    )

    user_id: Mapped[uuid.UUID] = owner(index=False)
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str]
    body: Mapped[str | None]
    link: Mapped[str | None]
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE")
    )
    due_at: Mapped[datetime] = mapped_column(server_default=func.now())
    read_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
