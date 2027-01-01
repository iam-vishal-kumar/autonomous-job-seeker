import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.mcp_servers.base import create_server, tool
from app.models import ApplicationStatus
from app.providers.base import JobQuery
from app.schemas.jobs import JobDetail, JobSummary, job_out
from app.services import applications, jobs

KEY = "job-search"
server = create_server(KEY)


class JobList(BaseModel):
    total: int
    jobs: list[JobSummary]
    has_more: bool = False


class SearchResult(JobList):
    discovery: dict | None = Field(
        default=None, description="What the live sources returned, when refresh was requested"
    )
    discovered_job_ids: list[uuid.UUID] = []


@tool(server, KEY, title="Search jobs", open_world=True)
def search_jobs(
    db,
    user,
    query: Annotated[
        str | None, Field(description="Words to look for in title, company and description", max_length=200)
    ] = None,
    keywords: Annotated[
        list[str], Field(description="Roles to look for on live sources (used with refresh)", max_length=5)
    ] = [],  # noqa: B006
    locations: Annotated[
        list[str], Field(description="Places to look for on live sources", max_length=5)
    ] = [],  # noqa: B006
    location: Annotated[
        str | None, Field(description="Only jobs whose location contains this", max_length=100)
    ] = None,
    work_mode: Literal["remote", "hybrid", "onsite"] | None = None,
    min_score: Annotated[int | None, Field(description="Lowest match score (0-100)", ge=0, le=100)] = None,
    sort: Literal["newest", "score", "salary", "company"] = "newest",
    refresh: Annotated[
        bool, Field(description="Query live job sources first. Slow: use once, not per question.")
    ] = False,
    page: Annotated[int, Field(ge=1)] = 1,
    limit: Annotated[int, Field(ge=1, le=50)] = 20,
) -> SearchResult:
    """Search job listings stored in CareerSync, optionally after fetching new ones from the configured sources.

    With refresh=true the listings are fetched, normalised, de-duplicated and saved, and `discovery` reports
    the result per source. Descriptions are left out here; use get_job_details for one job.
    """
    discovery, found = None, []
    if refresh:
        report = jobs.discover_jobs(
            db, JobQuery(keywords=keywords, locations=locations, remote_only=work_mode == "remote")
        )
        discovery = {"fetched": report.fetched, "created": report.created, "updated": report.updated,
                     "duplicates": report.duplicates, "sources": report.sources}  # fmt: skip
        found = report.job_ids
    filters = jobs.JobFilters(
        q=query,
        location=location,
        work_mode=work_mode,
        min_score=min_score,
        sort=sort,
        page=page,
        page_size=limit,
    )
    rows, total = jobs.search_jobs(db, user.user_id, filters)
    return SearchResult(total=total, jobs=[job_out(*row) for row in rows], has_more=total > page * limit,
                        discovery=discovery, discovered_job_ids=found)  # fmt: skip


@tool(server, KEY, title="Get job details", read_only=True)
def get_job_details(db, user, job_id: uuid.UUID) -> JobDetail:
    """Get one job in full: description, requirements, responsibilities, source links and the user's match."""
    job = jobs.get_job(db, user.user_id, job_id)
    from app.services.matches import get_match

    return job_out(
        job, get_match(db, user.user_id, job_id), applications.for_job(db, user.user_id, job_id), detail=True
    )


class SavedJob(BaseModel):
    application_id: uuid.UUID
    status: str
    newly_saved: bool


@tool(server, KEY, title="Save job")
def save_job(db, user, job_id: uuid.UUID) -> SavedJob:
    """Add a job to the user's saved jobs. Saving it again changes nothing."""
    app, created = applications.save_job(db, user.user_id, job_id, actor="agent")
    return SavedJob(application_id=app.id, status=app.status, newly_saved=created)


@tool(server, KEY, title="List saved jobs", read_only=True)
def get_saved_jobs(
    db, user, page: Annotated[int, Field(ge=1)] = 1, limit: Annotated[int, Field(ge=1, le=50)] = 20
) -> JobList:
    """List jobs the user saved and has not applied to yet, newest first."""
    rows, total = applications.list_applications(
        db, user.user_id, statuses=[ApplicationStatus.SAVED, ApplicationStatus.DISCOVERED, ApplicationStatus.MATCHED],
        page=page, page_size=limit)  # fmt: skip
    return JobList(total=total, jobs=[job_out(a.job, None, a) for a in rows], has_more=total > page * limit)
