import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import Admin, CurrentUser, Db, Expensive, PageNumber, PageSize
from app.core.errors import NotFound
from app.models import JobSource
from app.providers.base import JobQuery
from app.providers.registry import PROVIDERS
from app.schemas.applications import ApplicationSummary, application_out
from app.schemas.common import EmploymentType, Level, Page, WorkMode
from app.schemas.jobs import DiscoverIn, DiscoverOut, JobDetail, JobSummary, ManualJobIn, MatchOut, job_out
from app.schemas.misc import EnabledIn
from app.services import applications, jobs, matches, matching
from app.services import profile as profiles

router = APIRouter(prefix="/jobs", tags=["jobs"])
match_router = APIRouter(prefix="/matches", tags=["matches"])


@router.get("")
def search(
    user: CurrentUser, db: Db,
    q: Annotated[str | None, Query(max_length=200)] = None,
    location: Annotated[str | None, Query(max_length=100)] = None,
    company: Annotated[str | None, Query(max_length=100)] = None,
    work_mode: WorkMode | None = None, employment_type: EmploymentType | None = None, experience_level: Level | None = None,
    salary_min: Annotated[int | None, Query(ge=0, le=10**12)] = None,
    salary_currency: Annotated[str | None, Query(pattern="^[A-Z]{3}$")] = None,
    source: Annotated[str | None, Query(max_length=40)] = None,
    posted_within_days: Annotated[int | None, Query(ge=1, le=365)] = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    saved_only: bool = False, include_expired: bool = False,
    sort: Literal["newest", "score", "salary", "company"] = "newest",
    page: PageNumber = 1, page_size: PageSize = 20,
) -> Page[JobSummary]:  # fmt: skip
    filters = jobs.JobFilters(
        q=q, location=location, company=company, work_mode=work_mode, employment_type=employment_type,
        experience_level=experience_level, salary_min=salary_min, salary_currency=salary_currency, source=source,
        posted_within_days=posted_within_days, min_score=min_score, saved_only=saved_only, include_expired=include_expired,
        sort=sort, page=page, page_size=page_size)  # fmt: skip
    rows, total = jobs.search_jobs(db, user.id, filters)
    return Page(items=[job_out(*row) for row in rows], total=total, page=page, page_size=page_size)


@router.post("", status_code=201)
def add_job(body: ManualJobIn, user: CurrentUser, db: Db) -> JobDetail:
    """Add a listing you found yourself. Only you can see it."""
    job = jobs.add_manual_job(db, user.id, body.model_dump())
    found = matching.match_jobs(db, user.id, [job.id])
    return job_out(job, found[0] if found else None, detail=True)


@router.post("/discover", dependencies=[Expensive])
def discover(body: DiscoverIn, user: CurrentUser, db: Db) -> DiscoverOut:
    """Fetch live listings now and score them. Without keywords, your target roles are used."""
    keywords = body.keywords or profiles.get_profile(db, user.id).target_roles[:5]
    query = JobQuery(keywords=keywords, locations=body.locations, remote_only=body.remote_only)
    report = jobs.discover_jobs(db, query)
    matching.match_jobs(db, user.id, report.job_ids)
    return DiscoverOut.model_validate(report)


@router.get("/sources")
def list_sources(_: CurrentUser, db: Db) -> list[dict]:
    """Where listings come from, and which sources still need credentials."""
    saved = jobs.ensure_sources(db)
    result = []
    for key, provider in PROVIDERS.items():
        source, status = saved[key], provider.status()
        result.append({
            "key": key, "name": source.name, "enabled": source.enabled, "configured": status.configured,
            "message": status.message, "last_status": source.last_status, "last_error": source.last_error,
            "last_run_at": source.last_run_at, "last_count": source.last_count,
        })  # fmt: skip
    return result


@router.patch("/sources/{key}", status_code=204)
def toggle_source(key: str, body: EnabledIn, _: Admin, db: Db) -> None:
    source = db.scalar(select(JobSource).where(JobSource.key == key))
    if source is None:
        raise NotFound("Source not found")
    source.enabled = body.enabled


@router.get("/{job_id}")
def get_job(job_id: uuid.UUID, user: CurrentUser, db: Db) -> JobDetail:
    job = jobs.get_job(db, user.id, job_id)
    return job_out(
        job, matches.get_match(db, user.id, job_id), applications.for_job(db, user.id, job_id), detail=True
    )


@router.post("/{job_id}/save")
def save(job_id: uuid.UUID, user: CurrentUser, db: Db) -> ApplicationSummary:
    app, _ = applications.save_job(db, user.id, job_id)
    return application_out(app)


@router.delete("/{job_id}/save", status_code=204)
def unsave(job_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    applications.unsave_job(db, user.id, job_id)


@match_router.post("/refresh")
def refresh_matches(user: CurrentUser, db: Db) -> dict[str, int]:
    """Score every active job against the current profile."""
    return {"scored": len(matching.match_jobs(db, user.id))}


@match_router.get("/{job_id}")
def get_match(job_id: uuid.UUID, user: CurrentUser, db: Db) -> MatchOut:
    jobs.get_job(db, user.id, job_id)
    match = matches.get_match(db, user.id, job_id)
    if match is None:
        found = matching.match_jobs(db, user.id, [job_id])
        if not found:
            raise NotFound("This job is no longer active, so it was not scored")
        match = found[0]
    return match


@match_router.post("/{job_id}/analyze", dependencies=[Expensive])
def analyze(job_id: uuid.UUID, user: CurrentUser, db: Db) -> MatchOut:
    """Ask Gemini how the background fits the work. Shown next to the score, which it does not change."""
    return matches.analyze(db, user.id, job_id)
