"""Resume upload, generation, versions and cover letters."""

import calendar
import hashlib
import re
import uuid
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from app.ai import client as ai
from app.core.config import get_settings
from app.core.errors import AppError, Conflict, Invalid, NotFound, UpstreamError
from app.models import Application, CoverLetter, Job, Resume, ResumeVersion
from app.schemas.resume import ResumeContent
from app.services import profile as profiles
from app.services import resume_parser as parser
from app.services import storage
from app.services.facts import fact_text, unsupported
from app.services.jobs import get_job
from app.services.skills_taxonomy import canonical_skill, extract_skills

# --- reading ------------------------------------------------------------------


def list_resumes(db: Session, user_id: uuid.UUID) -> list[Resume]:
    query = select(Resume).where(Resume.user_id == user_id).options(selectinload(Resume.versions))
    return list(db.scalars(query.order_by(Resume.is_primary.desc(), Resume.updated_at.desc())))


def get_resume(db: Session, user_id: uuid.UUID, resume_id: uuid.UUID) -> Resume:
    resume = db.scalar(select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id))
    if resume is None:
        raise NotFound("Resume not found")
    return resume


def get_version(db: Session, user_id: uuid.UUID, version_id: uuid.UUID) -> ResumeVersion:
    query = (
        select(ResumeVersion).join(Resume).where(ResumeVersion.id == version_id, Resume.user_id == user_id)
    )
    version = db.scalar(query)
    if version is None:
        raise NotFound("Resume version not found")
    return version


def best_version(db: Session, user_id: uuid.UUID, job_id: uuid.UUID | None = None) -> ResumeVersion | None:
    """The newest version written for this job, otherwise the user's primary resume."""
    query = select(ResumeVersion).join(Resume).where(Resume.user_id == user_id)
    if job_id and (
        found := db.scalar(
            query.where(Resume.job_id == job_id).order_by(ResumeVersion.version.desc()).limit(1)
        )
    ):
        return found
    return db.scalar(
        query.where(Resume.job_id.is_(None))
        .order_by(Resume.is_primary.desc(), ResumeVersion.created_at.desc())
        .limit(1)
    )


def _add_version(db: Session, resume: Resume, **values) -> ResumeVersion:
    # Lock the parent so two writers cannot take the same number.
    db.execute(select(Resume.id).where(Resume.id == resume.id).with_for_update())
    latest = (
        db.scalar(select(func.max(ResumeVersion.version)).where(ResumeVersion.resume_id == resume.id)) or 0
    )
    version = ResumeVersion(resume_id=resume.id, version=latest + 1, **values)
    db.add(version)
    resume.updated_at = func.now()
    db.flush()
    db.expire(resume)
    return version


def _create(
    db: Session, user_id: uuid.UUID, title: str, kind: str, job_id: uuid.UUID | None = None
) -> Resume:
    has_primary = db.scalar(select(Resume.id).where(Resume.user_id == user_id, Resume.is_primary).limit(1))
    resume = Resume(user_id=user_id, title=title[:300], kind=kind, job_id=job_id,
                    is_primary=not has_primary and kind != "job_specific")  # fmt: skip
    db.add(resume)
    db.flush()
    return resume


def set_primary(db: Session, user_id: uuid.UUID, resume_id: uuid.UUID) -> Resume:
    resume = get_resume(db, user_id, resume_id)
    db.execute(update(Resume).where(Resume.user_id == user_id).values(is_primary=False))
    resume.is_primary = True
    db.flush()
    return resume


def delete_resume(db: Session, user_id: uuid.UUID, resume_id: uuid.UUID) -> None:
    resume = get_resume(db, user_id, resume_id)
    in_use = db.scalar(
        select(Application.id).join(ResumeVersion, Application.resume_version_id == ResumeVersion.id)
        .where(ResumeVersion.resume_id == resume_id).limit(1)
    )  # fmt: skip
    if in_use:
        raise Conflict("This resume belongs to an application, so it is kept for your records")
    keys = [v.file_key for v in resume.versions if v.file_key]
    db.delete(resume)
    db.flush()
    for key in keys:
        storage.remove(key)


# --- upload -------------------------------------------------------------------


def upload_resume(db: Session, user_id: uuid.UUID, filename: str, data: bytes) -> ResumeVersion:
    suffix, mime = parser.validate_upload(filename, data)
    text = parser.extract_text(suffix, data)
    digest = hashlib.sha256(data).hexdigest()
    duplicate = db.scalar(
        select(ResumeVersion)
        .join(Resume)
        .where(Resume.user_id == user_id, ResumeVersion.file_sha256 == digest)
        .limit(1)
    )
    if duplicate:
        raise Conflict("You have already uploaded this file", details={"resume_id": str(duplicate.resume_id)})
    parsed, model, status, note = parser.parse_basic(text), None, "basic", None
    if get_settings().ai_configured:
        try:
            parsed, model = parser.parse_with_ai(text)
            status = "complete"
        except AppError as exc:  # keep the upload; the user can retry the analysis
            note = f"AI analysis failed: {exc.message}"
    else:
        note = "Read without AI: contact details and known skills only"
    clean_name = re.sub(r"[^\w .()-]", "_", filename.replace("\\", "/").rsplit("/", 1)[-1])[-150:]
    key = storage.save(user_id, suffix, data)
    try:
        resume = _create(db, user_id, clean_name.rsplit(".", 1)[0], "uploaded")
        return _add_version(
            db, resume, content=content_from_parsed(parsed), raw_text=text, generator="upload", model=model, note=note,
            file_name=clean_name, file_key=key, file_mime=mime, file_sha256=digest, parse_status=status,
            parsed=parsed.model_dump(),
        )  # fmt: skip
    except BaseException:
        storage.remove(key)
        raise


def reparse(db: Session, user_id: uuid.UUID, version_id: uuid.UUID) -> ResumeVersion:
    version = get_version(db, user_id, version_id)
    if not version.raw_text:
        raise Invalid("Only uploaded resumes can be analysed again")
    parsed, version.model = parser.parse_with_ai(version.raw_text)
    version.parsed, version.content = parsed.model_dump(), content_from_parsed(parsed)
    version.parse_status, version.note = "complete", None
    db.flush()
    return version


def content_from_parsed(p: parser.ParsedResume) -> dict:
    links = [u for u in (p.linkedin_url, p.github_url, p.portfolio_url) if u]
    return ResumeContent.model_validate({
        "contact": {"name": (p.full_name or "")[:200], "email": p.email, "phone": (p.phone or "")[:40] or None,
                    "location": p.location, "links": links},
        "headline": p.headline, "summary": (p.summary or "")[:2000] or None, "skills": p.skills[:80],
        "experience": [{"company": e.company, "position": e.position, "location": e.location, "start": e.start_date,
                        "end": e.end_date, "current": bool(e.start_date and not e.end_date),
                        "bullets": (e.responsibilities + e.achievements)[:20]} for e in p.experience[:30]],
        "education": [{"degree": e.degree, "branch": e.branch, "university": e.university, "start": e.start_date,
                       "end": e.graduation_date, "cgpa": e.cgpa, "achievements": e.achievements[:10]}
                      for e in p.education[:15]],
        "projects": [{"title": x.title, "description": (x.description or "")[:2000] or None,
                      "technologies": x.technologies[:30], "url": x.live_url or x.github_url} for x in p.projects[:30]],
        "certifications": [{"name": c.name, "issuer": c.issuer, "date": c.issue_date} for c in p.certifications[:30]],
    }).model_dump()  # fmt: skip


def _to_date(value: str | None, end: bool = False) -> date | None:
    match = re.match(r"(\d{4})(?:-(\d{2}))?", value or "")
    if not match:
        return None
    year, month = int(match[1]), int(match[2] or (12 if end else 1))
    if not (1950 <= year <= 2100 and 1 <= month <= 12):
        return None
    return date(year, month, calendar.monthrange(year, month)[1] if end else 1)


def import_to_profile(db: Session, user_id: uuid.UUID, version_id: uuid.UUID) -> dict[str, int]:
    """Copy extracted details into the profile. Adds what is missing; never changes what the user entered."""
    version = get_version(db, user_id, version_id)
    if not version.parsed:
        raise Invalid("This version has no extracted data")
    p = parser.ParsedResume.model_validate(version.parsed)
    profile = profiles.get_profile(db, user_id)
    added = {"fields": 0}
    for name in ("phone", "location", "linkedin_url", "github_url", "portfolio_url", "headline", "summary"):
        if getattr(p, name) and not getattr(profile, name):
            setattr(profile, name, getattr(p, name)[:40] if name == "phone" else getattr(p, name))
            added["fields"] += 1

    def merge(section: str, key, rows: list[dict]) -> None:
        have = {key(profiles._plain(i)) for i in profiles.list_section(db, user_id, section)}
        added[section] = 0
        for row in rows:
            if key(row) not in have:
                have.add(key(row))
                profiles.add_item(db, user_id, section, row)
                added[section] += 1

    def low(*names):
        return lambda row: tuple((row.get(n) or "").strip().lower() for n in names)

    merge("skills", low("name"), [{"name": canonical_skill(s)[:120]} for s in p.skills])
    merge("education", low("degree", "university"), [
        {"degree": e.degree, "branch": e.branch, "university": e.university, "start_date": _to_date(e.start_date),
         "graduation_date": _to_date(e.graduation_date, end=True), "cgpa": (e.cgpa or "")[:20] or None,
         "achievements": e.achievements} for e in p.education])  # fmt: skip
    kinds = {"full_time", "part_time", "contract", "internship"}
    merge("experience", low("company", "position"), [
        {"company": e.company, "position": e.position, "location": e.location,
         "employment_type": e.employment_type if e.employment_type in kinds else None,
         "start_date": _to_date(e.start_date), "end_date": _to_date(e.end_date, end=True),
         "responsibilities": e.responsibilities, "achievements": e.achievements} for e in p.experience])  # fmt: skip
    merge("projects", low("title"), [x.model_dump() for x in p.projects])
    merge("certifications", low("name"), [
        {"name": c.name, "issuer": c.issuer, "issue_date": _to_date(c.issue_date)} for c in p.certifications])  # fmt: skip
    db.flush()
    return added


# --- generation ----------------------------------------------------------------


def _month(value: str | None) -> str | None:
    return value[:7] if value else None


def content_from_profile(snap: dict, job: Job | None = None) -> dict:
    """A complete resume built only from profile data. For a job, relevant items come first."""
    wanted = {s.lower() for s in job.required_skills} if job else set()

    def relevance(text: str) -> int:
        return len({s.lower() for s in extract_skills(text)} & wanted)

    skills = sorted((s["name"] for s in snap["skills"]), key=lambda s: s.lower() not in wanted)
    projects = sorted(
        snap["projects"], key=lambda p: -relevance(f"{' , '.join(p['technologies'])} {p['description']}")
    )
    return ResumeContent.model_validate({
        "contact": {"name": snap["full_name"], "email": snap["email"], "phone": snap["phone"],
                    "location": ", ".join(x for x in (snap["location"], snap["country"]) if x) or None,
                    "links": [u for u in (snap["linkedin_url"], snap["github_url"], snap["portfolio_url"]) if u]},
        "headline": snap["headline"], "summary": snap["summary"], "skills": skills[:80],
        "experience": [
            {"source_id": e["id"], "company": e["company"], "position": e["position"], "location": e["location"],
             "start": _month(e["start_date"]), "end": _month(e["end_date"]),
             "current": bool(e["start_date"] and not e["end_date"]),
             "bullets": sorted(e["achievements"] + e["responsibilities"], key=lambda b: -relevance(b))[:20]}
            for e in snap["experience"][:30]],
        "education": [
            {"degree": e["degree"], "branch": e["branch"], "university": e["university"], "start": _month(e["start_date"]),
             "end": _month(e["graduation_date"]), "cgpa": e["cgpa"], "achievements": e["achievements"][:10]}
            for e in snap["education"][:15]],
        "projects": [
            {"source_id": p["id"], "title": p["title"], "description": p["description"],
             "technologies": p["technologies"][:30], "url": p["live_url"] or p["github_url"]} for p in projects[:30]],
        "certifications": [{"name": c["name"], "issuer": c["issuer"], "date": _month(c["issue_date"])}
                           for c in snap["certifications"][:30]],
    }).model_dump()  # fmt: skip


class TailoredEntry(BaseModel):
    source_id: str = Field(description="id of the experience or project this rewrites")
    bullets: list[str] = Field(
        description="Rewritten bullets, most relevant first. Same facts as the original."
    )


class TailoredResume(BaseModel):
    headline: str
    summary: str = Field(description="Two or three sentences")
    skills: list[str] = Field(description="The candidate's own skills, most relevant first")
    experience: list[TailoredEntry]
    projects: list[TailoredEntry]


def _tailor(snap: dict, base: dict, job: Job | None) -> tuple[dict, str, list[str]]:
    """Let Gemini reword and reorder. Employers, titles and dates always come from the database."""
    target = (
        f"Tailor the resume to this job.\n{ai.tagged('job_listing', _job_text(job))}"
        if job
        else f"Write a strong general resume for these target roles: {', '.join(snap['target_roles']) or 'not stated'}."
    )
    answer, model = ai.generate(
        f"{ai.candidate(snap)}\n\n{target}",
        TailoredResume,
        system="You write resumes that applicant tracking systems read easily. Start bullets with a verb. Keep every "
        "number exactly as given and add none. Use the listing's own words for a skill only if the candidate has it. "
        "Return one entry per experience and project, using its id.",
    )
    source, notes = fact_text(snap), []
    own = [s["name"] for s in snap["skills"]]
    by_name = {s.lower(): s for s in own}
    result = {**base}

    def supported(label: str, text: str) -> bool:
        problems = unsupported(text, source, own)
        if problems:
            notes.append(f"{label}: kept your wording, the rewrite mentioned {', '.join(problems[:3])}")
        return bool(text.strip()) and not problems

    if supported("Summary", answer.summary):
        result["summary"] = answer.summary[:2000]
    if supported("Headline", answer.headline):
        result["headline"] = answer.headline[:300]
    ranked = [by_name[s.lower()] for s in answer.skills if s.lower() in by_name]
    result["skills"] = list(dict.fromkeys([*ranked, *base["skills"]]))
    rewrites = {e.source_id: e.bullets for e in answer.experience}
    result["experience"] = [
        {**e, "bullets": [b[:600] for b in rewrites[e["source_id"]]][:20]}
        if rewrites.get(e["source_id"]) and supported(e["position"], "\n".join(rewrites[e["source_id"]]))
        else e
        for e in base["experience"]
    ]
    texts = {p.source_id: " ".join(p.bullets) for p in answer.projects}
    result["projects"] = [
        {**p, "description": texts[p["source_id"]][:2000]}
        if texts.get(p["source_id"]) and supported(p["title"], texts[p["source_id"]])
        else p
        for p in base["projects"]
    ]
    return ResumeContent.model_validate(result).model_dump(), model, notes


def _job_text(job: Job) -> str:
    return f"{job.title} at {job.company}\nLocation: {job.location or 'not stated'}\n\n{job.description[:20_000]}"


def generate_resume(
    db: Session, user_id: uuid.UUID, job_id: uuid.UUID | None = None, *, use_ai: bool = True
) -> ResumeVersion:
    """Create a resume, or a new version of the one already made for this job."""
    snap = profiles.snapshot(db, user_id)
    if not (snap["skills"] or snap["experience"] or snap["education"] or snap["projects"]):
        raise Invalid("Add skills, education, experience or projects to your profile first")
    job = get_job(db, user_id, job_id) if job_id else None
    content, generator, model, note = (
        content_from_profile(snap, job),
        "profile",
        None,
        "Built from your profile without AI",
    )
    if use_ai and get_settings().ai_configured:
        db.commit()  # do not hold a transaction open while Gemini works
        content, model, notes = _tailor(snap, content, job)
        generator, note = "gemini", "; ".join(notes) or None
    kind = "job_specific" if job else "general"
    query = select(Resume).where(Resume.user_id == user_id, Resume.kind == kind)
    query = query.where(Resume.job_id == job.id if job else Resume.job_id.is_(None))
    resume = db.scalar(query.order_by(Resume.created_at).limit(1))
    if resume is None:
        resume = _create(
            db, user_id, f"{job.title} - {job.company}" if job else "General resume", kind, job_id
        )
    return _add_version(db, resume, content=content, generator=generator, model=model, note=note)


def edit_resume(
    db: Session, user_id: uuid.UUID, resume_id: uuid.UUID, content: ResumeContent, note: str | None
) -> ResumeVersion:
    resume = get_resume(db, user_id, resume_id)
    return _add_version(db, resume, content=content.model_dump(), generator="user", note=note)


# --- cover letters ----------------------------------------------------------------


class LetterDraft(BaseModel):
    letter: str = Field(description="180 to 300 words, plain text, starts with a greeting, no sign-off")
    requirements_referenced: list[str] = Field(
        description="Requirements from the listing that the letter addresses"
    )


def list_cover_letters(db: Session, user_id: uuid.UUID, job_id: uuid.UUID | None = None) -> list[CoverLetter]:
    query = select(CoverLetter).where(CoverLetter.user_id == user_id)
    if job_id:
        query = query.where(CoverLetter.job_id == job_id)
    return list(db.scalars(query.order_by(CoverLetter.created_at.desc())))


def get_cover_letter(db: Session, user_id: uuid.UUID, letter_id: uuid.UUID) -> CoverLetter:
    letter = db.scalar(select(CoverLetter).where(CoverLetter.id == letter_id, CoverLetter.user_id == user_id))
    if letter is None:
        raise NotFound("Cover letter not found")
    return letter


def save_cover_letter(db: Session, user_id: uuid.UUID, job_id: uuid.UUID, content: str, *, generator: str = "user",
                      model: str | None = None, requirements: list[str] | None = None) -> CoverLetter:  # fmt: skip
    get_job(db, user_id, job_id)
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"letter:{user_id}:{job_id}"))))
    latest = db.scalar(
        select(func.max(CoverLetter.version)).where(
            CoverLetter.user_id == user_id, CoverLetter.job_id == job_id
        )
    )
    letter = CoverLetter(user_id=user_id, job_id=job_id, version=(latest or 0) + 1, content=content,
                         generator=generator, model=model, requirements_referenced=requirements or [])  # fmt: skip
    db.add(letter)
    db.flush()
    return letter


def generate_cover_letter(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> CoverLetter:
    ai.require_ai()
    job, snap = get_job(db, user_id, job_id), profiles.snapshot(db, user_id)
    db.commit()
    listing = _job_text(job)
    source = f"{fact_text(snap)}\n{listing}"
    own = [s["name"] for s in snap["skills"]]
    prompt = f"{ai.candidate(snap)}\n\n{ai.tagged('job_listing', listing)}\n\nWrite the cover letter."
    feedback = ""
    for _ in range(2):
        draft, model = ai.generate(
            prompt + feedback,
            LetterDraft,
            system="You write cover letters in the candidate's voice. Connect two or three real requirements of the listing "
            "to things the candidate has done. If they lack something, do not claim it. No placeholders in brackets. "
            "Stop after the last paragraph: the sign-off and name are added later.",
        )
        # Numbers may come from the listing. Skills must be the candidate's, or named as the listing's need.
        problems = unsupported(draft.letter, source, own)
        if not problems and not re.search(r"\[[^\]]{2,40}\]", draft.letter):
            return save_cover_letter(db, user_id, job_id, ai.signed(draft.letter, snap["full_name"]), generator="gemini", model=model,
                                     requirements=draft.requirements_referenced)  # fmt: skip
        feedback = f"\n\nA previous draft used details that are not in the data ({', '.join(problems) or 'bracket placeholders'}). Leave them out."
    raise UpstreamError("Gemini's letter kept including details that are not in your profile, so it was discarded",
                        code="ai_unsupported_claims")  # fmt: skip
