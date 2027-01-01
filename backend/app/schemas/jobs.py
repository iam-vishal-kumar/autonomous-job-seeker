import uuid
from datetime import datetime

from pydantic import Field

from app.models import Application, Job, JobMatch
from app.schemas.common import EmploymentType, Input, Output, Text, WebUrl, WorkMode


class MatchOut(Output):
    score: int
    components: list[dict]
    matching_skills: list[str]
    missing_skills: list[str]
    explanation: str
    recommendations: list[str]
    ai_analysis: dict | None
    updated_at: datetime


class JobSummary(Output):
    id: uuid.UUID
    title: str
    company: str
    location: str | None
    work_mode: str | None
    employment_type: str | None
    experience_level: str | None
    min_years: int | None
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    salary_text: str | None
    required_skills: list[str]
    apply_url: str
    source_url: str
    posted_at: datetime | None
    expires_at: datetime | None
    last_verified_at: datetime
    is_active: bool
    source: str
    source_name: str
    match_score: int | None = None
    application_id: uuid.UUID | None = None
    application_status: str | None = None


class JobDetail(JobSummary):
    description: str
    requirements: list[str]
    responsibilities: list[str]
    company_info: dict
    alternate_sources: list[dict]
    match: MatchOut | None = None


def job_out(
    job: Job, match: JobMatch | None = None, app: Application | None = None, *, detail: bool = False
) -> JobSummary:
    model = JobDetail if detail else JobSummary
    data = {
        name: getattr(job, name)
        for name in model.model_fields
        if hasattr(job, name) and name not in ("source", "match")
    }
    data |= {
        "source": job.source.key, "source_name": job.source.name, "match_score": match.score if match else None,
        "application_id": app.id if app else None, "application_status": app.status if app else None,
    }  # fmt: skip
    if detail:
        data["match"] = MatchOut.model_validate(match) if match else None
    return model(**data)


class DiscoverIn(Input):
    keywords: list[Text] = Field(default=[], max_length=5)
    locations: list[Text] = Field(default=[], max_length=5)
    remote_only: bool = False


class DiscoverOut(Output):
    fetched: int
    created: int
    updated: int
    duplicates: int
    sources: list[dict]


class ManualJobIn(Input):
    title: Text
    company: Text
    description: str = Field(min_length=20, max_length=60_000)
    apply_url: WebUrl
    location: Text | None = None
    work_mode: WorkMode | None = None
    employment_type: EmploymentType | None = None
