"""Job discovery, storage, de-duplication and search."""

import logging
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx
from sqlalchemy import Select, and_, func, literal_column, or_, select, text, update
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.core.security import now
from app.models import Application, Job, JobMatch, JobSource
from app.providers.base import (
    TIMEOUT,
    USER_AGENT,
    JobQuery,
    RawJob,
    default_expiry,
    fingerprint,
)
from app.providers.registry import PROVIDERS
from app.services.skills_taxonomy import extract_skills

log = logging.getLogger(__name__)
MANUAL_SOURCE = "manual"
# Must stay identical to the expression of index ix_jobs_search, or PostgreSQL cannot use it.
SEARCH_VECTOR = literal_column(
    "to_tsvector('english'::regconfig, (((jobs.title || ' '::text) || jobs.company) || ' '::text) || jobs.description)"
)

_REQUIREMENT_HEADINGS = re.compile(
    r"(?i)requirement|qualification|what you.{0,12}(bring|need|have)|who you are|about you|must.have|"
    r"you.{0,6}(have|bring)|skills|experience|your profile|looking for|ideal candidate|minimum|preferred"
)
_RESPONSIBILITY_HEADINGS = re.compile(
    r"(?i)responsibilit|what you.{0,6}(do|work)|your (role|tasks|mission|impact)|the role|duties|day.to.day|you will"
)
_YEARS = re.compile(r"(?i)(\d{1,2})\s*(?:\+|(?:-|–|to)\s*\d{1,2})?\s*\+?\s*(?:years?|yrs?)(?!\s+(?:ago|old))")
_LEVELS = (
    ("intern", r"\b(intern|internship|trainee|apprentice)\b"),
    ("entry", r"\b(junior|jr|entry[- ]level|graduate|new grad|fresher|associate)\b"),
    ("lead", r"\b(lead|principal|staff|head|director|vp|chief|manager)\b"),
    ("senior", r"\b(senior|sr|snr)\b"),
)


def split_sections(description: str) -> tuple[list[str], list[str]]:
    """Pull bullet points under requirement-like and responsibility-like headings."""
    requirements, responsibilities, current = [], [], None
    for line in description.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("- ", "• ", "* ")):
            if current is not None and len(current) < 25:
                current.append(stripped[2:].strip()[:500])
        elif len(stripped) < 90:
            if _RESPONSIBILITY_HEADINGS.search(stripped):
                current = responsibilities
            elif _REQUIREMENT_HEADINGS.search(stripped):
                current = requirements
            else:
                current = None
    return requirements, responsibilities


def infer_level(title: str, min_years: int | None) -> str | None:
    for level, pattern in _LEVELS:
        if re.search(pattern, title, re.IGNORECASE):
            return level
    if min_years is None:
        return None
    return "entry" if min_years <= 1 else "mid" if min_years <= 4 else "senior"


def infer_min_years(requirements: list[str], description: str) -> int | None:
    text = "\n".join(requirements) or description
    years = [
        int(m.group(1)) for m in _YEARS.finditer(text) if "experience" in text[m.end() : m.end() + 80].lower()
    ]
    plausible = [y for y in years if 0 < y <= 20]
    return max(plausible) if plausible and requirements else min(plausible, default=None)


def _apply(job: Job, raw: RawJob, seen: datetime) -> None:
    requirements, responsibilities = split_sections(raw.description)
    min_years = infer_min_years(requirements, raw.description)
    job.title, job.company, job.description = raw.title[:500], raw.company[:300], raw.description[:60_000]
    job.requirements, job.responsibilities = requirements, responsibilities
    job.required_skills = extract_skills("\n".join([raw.title, *requirements]) if requirements else
                                         f"{raw.title}\n{raw.description}")[:40]  # fmt: skip
    job.location, job.work_mode, job.employment_type = raw.location, raw.work_mode, raw.employment_type
    job.salary_min, job.salary_max = raw.salary_min, raw.salary_max
    job.salary_currency, job.salary_text = raw.salary_currency, raw.salary_text
    job.min_years, job.experience_level = min_years, infer_level(raw.title, min_years)
    job.apply_url, job.source_url, job.company_info = raw.apply_url, raw.source_url, raw.company_info
    job.posted_at, job.expires_at = raw.posted_at, raw.expires_at or default_expiry(raw.posted_at)
    job.fingerprint = fingerprint(raw.title, raw.company, raw.location)
    job.last_verified_at, job.is_active = seen, job.expires_at > seen


@dataclass
class DiscoveryReport:
    fetched: int = 0
    created: int = 0
    updated: int = 0
    duplicates: int = 0
    job_ids: list[uuid.UUID] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)


def ensure_sources(db: Session) -> dict[str, JobSource]:
    existing = {s.key: s for s in db.scalars(select(JobSource))}
    wanted = [(p.key, p.name, p.kind, p.homepage) for p in PROVIDERS.values()]
    for key, name, kind, homepage in [*wanted, (MANUAL_SOURCE, "Added by you", "manual", None)]:
        if key not in existing:
            existing[key] = JobSource(key=key, name=name, kind=kind, homepage=homepage, enabled=True)
            db.add(existing[key])
    db.flush()
    return existing


def store_jobs(db: Session, source: JobSource, raw_jobs: list[RawJob], report: DiscoveryReport) -> None:
    seen = now()
    raw_jobs = list({r.external_id: r for r in raw_jobs if r.title and r.company and r.apply_url}.values())
    known = {
        j.external_id: j
        for j in db.scalars(
            select(Job).where(
                Job.source_id == source.id, Job.external_id.in_([r.external_id for r in raw_jobs])
            )
        )
    }
    prints = {fingerprint(r.title, r.company, r.location) for r in raw_jobs}
    elsewhere = {
        j.fingerprint: j
        for j in db.scalars(
            select(Job).where(
                Job.fingerprint.in_(prints),
                Job.source_id != source.id,
                Job.owner_user_id.is_(None),
                Job.is_active,
            )
        )
    }
    for raw in raw_jobs:
        report.fetched += 1
        job = known.get(raw.external_id)
        if job is None:
            twin = elsewhere.get(fingerprint(raw.title, raw.company, raw.location))
            if twin is not None:
                # The same opening on a second board: remember where, keep one listing.
                links = {a["url"]: a for a in twin.alternate_sources}
                links[raw.source_url] = {"source": source.key, "url": raw.source_url}
                twin.alternate_sources = list(links.values())
                twin.last_verified_at = seen
                report.duplicates += 1
                report.job_ids.append(twin.id)
                continue
            job = Job(id=uuid.uuid4(), source_id=source.id, external_id=raw.external_id)
            db.add(job)
            report.created += 1
        else:
            report.updated += 1
        _apply(job, raw, seen)
        report.job_ids.append(job.id)
    db.flush()


def discover_jobs(db: Session, query: JobQuery, client: httpx.Client | None = None) -> DiscoveryReport:
    """Query every enabled and configured source. A failing source is recorded and does not stop the rest."""
    sources = ensure_sources(db)
    report = DiscoveryReport()
    active = []
    for provider in PROVIDERS.values():
        source, status = sources[provider.key], provider.status()
        if not source.enabled:
            report.sources.append({"source": provider.key, "status": "disabled", "count": 0})
        elif not status.configured:
            source.last_status = "not_configured"
            report.sources.append(
                {"source": provider.key, "status": "not_configured", "detail": status.message, "count": 0}
            )
        else:
            active.append(provider)
    db.commit()  # release the connection's transaction while waiting on the network

    own_client = client is None
    client = client or httpx.Client(
        timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True
    )

    def fetch(provider):
        try:
            return provider, provider.search(query, client), None
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            return provider, [], f"HTTP {code}" if code else f"{type(exc).__name__}: {str(exc)[:200]}"

    try:
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(fetch, active))
    finally:
        if own_client:
            client.close()

    for provider, raw_jobs, error in results:
        source = sources[provider.key]
        source.last_run_at, source.last_count = now(), len(raw_jobs)
        source.last_status, source.last_error = ("error", error) if error else ("ok", None)
        if error:
            log.warning("job source %s failed: %s", provider.key, error)
        store_jobs(db, source, raw_jobs, report)
        report.sources.append(
            {"source": provider.key, "status": source.last_status, "detail": error, "count": len(raw_jobs)}
        )
        db.commit()
    report.job_ids = list(dict.fromkeys(report.job_ids))
    return report


def expire_jobs(db: Session) -> int:
    """Hide lapsed listings. Rows stay, because applications refer to them."""
    result = db.execute(update(Job).where(Job.is_active, Job.expires_at < now()).values(is_active=False))
    return result.rowcount


def visible_to(user_id: uuid.UUID):
    return or_(Job.owner_user_id.is_(None), Job.owner_user_id == user_id)


def get_job(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> Job:
    job = db.scalar(select(Job).where(Job.id == job_id, visible_to(user_id)))
    if job is None:
        raise NotFound("Job not found")
    return job


def add_manual_job(db: Session, user_id: uuid.UUID, data: dict) -> Job:
    source = ensure_sources(db)[MANUAL_SOURCE]
    url = data["apply_url"]
    existing = db.scalar(select(Job).where(Job.owner_user_id == user_id, Job.apply_url == url))
    job = existing or Job(
        id=uuid.uuid4(), source_id=source.id, owner_user_id=user_id, external_id=uuid.uuid4().hex
    )
    raw = RawJob(external_id=job.external_id, source_url=url, posted_at=now(), **data)
    _apply(job, raw, now())
    db.add(job)
    db.flush()
    return job


@dataclass
class JobFilters:
    q: str | None = None
    location: str | None = None
    company: str | None = None
    work_mode: str | None = None
    employment_type: str | None = None
    experience_level: str | None = None
    salary_min: int | None = None
    salary_currency: str | None = None
    source: str | None = None
    posted_within_days: int | None = None
    min_score: int | None = None
    saved_only: bool = False
    include_expired: bool = False
    sort: str = "newest"  # newest | score | salary | company
    page: int = 1
    page_size: int = 20


def search_jobs(db: Session, user_id: uuid.UUID, f: JobFilters) -> tuple[list[tuple], int]:
    """Returns ((job, match | None, application | None), ...) and the total count."""
    conditions = [visible_to(user_id)]
    if not f.include_expired and not f.saved_only:
        conditions.append(Job.is_active)
    if f.q:
        conditions.append(SEARCH_VECTOR.op("@@")(func.websearch_to_tsquery(text("'english'"), f.q)))
    if f.location:
        conditions.append(Job.location.icontains(f.location, autoescape=True))
    if f.company:
        conditions.append(Job.company.icontains(f.company, autoescape=True))
    if f.work_mode:
        conditions.append(Job.work_mode == f.work_mode)
    if f.employment_type:
        conditions.append(Job.employment_type == f.employment_type)
    if f.experience_level:
        conditions.append(Job.experience_level == f.experience_level)
    if f.salary_min:
        conditions.append(func.coalesce(Job.salary_max, Job.salary_min) >= f.salary_min)
    if f.salary_currency:
        conditions.append(Job.salary_currency == f.salary_currency.upper())
    if f.source:
        conditions.append(Job.source.has(JobSource.key == f.source))
    if f.posted_within_days:
        conditions.append(Job.posted_at >= now() - timedelta(days=f.posted_within_days))
    if f.min_score is not None:
        conditions.append(JobMatch.score >= f.min_score)
    if f.saved_only:
        conditions.append(Application.id.is_not(None))

    base: Select = (
        select(Job, JobMatch, Application)
        .outerjoin(JobMatch, and_(JobMatch.job_id == Job.id, JobMatch.user_id == user_id))
        .outerjoin(Application, and_(Application.job_id == Job.id, Application.user_id == user_id))
        .where(*conditions)
    )
    total = db.scalar(select(func.count()).select_from(base.with_only_columns(Job.id).subquery()))
    order = {
        "score": [JobMatch.score.desc().nulls_last()],
        "salary": [func.coalesce(Job.salary_max, Job.salary_min).desc().nulls_last()],
        "company": [Job.company.asc()],
    }.get(f.sort, [])
    rows = db.execute(
        base.order_by(*order, Job.posted_at.desc().nulls_last(), Job.id)
        .limit(f.page_size)
        .offset((f.page - 1) * f.page_size)
    ).all()
    return [tuple(r) for r in rows], total or 0
