import re
import uuid
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, UploadFile
from fastapi.responses import Response

from app.api.deps import CurrentUser, Db, Expensive
from app.core.config import get_settings
from app.core.errors import Invalid, NotFound
from app.schemas.misc import (
    EditResumeIn,
    GenerateResumeIn,
    JobRef,
    LetterIn,
    LetterOut,
    ResumeOut,
    VersionOut,
)
from app.services import resume_export, resumes, storage

router = APIRouter(prefix="/resumes", tags=["resumes"])


def _download(data: bytes, name: str, mime: str, *, inline: bool = False) -> Response:
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
    kind = "inline" if inline else "attachment"
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, no-store",
    })  # fmt: skip


@router.get("")
def list_resumes(user: CurrentUser, db: Db) -> list[ResumeOut]:
    return resumes.list_resumes(db, user.id)


@router.post("/upload", status_code=201, dependencies=[Expensive])
def upload(file: UploadFile, user: CurrentUser, db: Db) -> VersionOut:
    """Upload a PDF or DOCX. The type is checked from the content, not only the name."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise Invalid(f"The file is larger than {get_settings().max_upload_mb} MB", code="file_too_large")
    return resumes.upload_resume(db, user.id, file.filename or "resume", data)


@router.post("/generate", status_code=201, dependencies=[Expensive])
def generate(body: GenerateResumeIn, user: CurrentUser, db: Db) -> VersionOut:
    """Write a general resume, or one for a job. Works without AI, using the profile's own wording."""
    return resumes.generate_resume(db, user.id, body.job_id, use_ai=body.use_ai)


@router.get("/cover-letters", tags=["cover letters"])
def list_letters(user: CurrentUser, db: Db, job_id: uuid.UUID | None = None) -> list[LetterOut]:
    return resumes.list_cover_letters(db, user.id, job_id)


@router.post("/cover-letters", status_code=201, tags=["cover letters"])
def save_letter(body: LetterIn, user: CurrentUser, db: Db) -> LetterOut:
    """Save your own text as a new version."""
    return resumes.save_cover_letter(db, user.id, body.job_id, body.content)


@router.post("/cover-letters/generate", status_code=201, tags=["cover letters"], dependencies=[Expensive])
def generate_letter(body: JobRef, user: CurrentUser, db: Db) -> LetterOut:
    return resumes.generate_cover_letter(db, user.id, body.job_id)


@router.get("/versions/{version_id}")
def get_version(version_id: uuid.UUID, user: CurrentUser, db: Db) -> VersionOut:
    return resumes.get_version(db, user.id, version_id)


@router.get("/versions/{version_id}/export")
def export(
    version_id: uuid.UUID,
    user: CurrentUser,
    db: Db,
    format: Literal["pdf", "docx"] = "pdf",
    inline: bool = False,
):
    version = resumes.get_version(db, user.id, version_id)
    content = version.content
    if not content:
        raise Invalid("This version has no readable content to export")
    name = f"{content['contact']['name'] or 'Resume'} - {version.resume.title}.{format}"
    if format == "pdf":
        return _download(resume_export.to_pdf(content), name, "application/pdf", inline=inline)
    return _download(resume_export.to_docx(content), name, resumes.parser.DOCX_MIME)


@router.get("/versions/{version_id}/file")
def original_file(version_id: uuid.UUID, user: CurrentUser, db: Db):
    """The uploaded file, unchanged."""
    version = resumes.get_version(db, user.id, version_id)
    if not version.file_key:
        raise NotFound("This version was not uploaded")
    return _download(storage.load(version.file_key), version.file_name, version.file_mime)


@router.post("/versions/{version_id}/analyze", dependencies=[Expensive])
def analyze(version_id: uuid.UUID, user: CurrentUser, db: Db) -> VersionOut:
    """Read the uploaded file again, with Gemini when it is configured."""
    return resumes.reparse(db, user.id, version_id)


@router.post("/versions/{version_id}/import")
def import_to_profile(version_id: uuid.UUID, user: CurrentUser, db: Db) -> dict[str, int]:
    """Copy what was read into the profile. Only adds; existing entries are left alone."""
    return resumes.import_to_profile(db, user.id, version_id)


@router.get("/{resume_id}")
def get_resume(resume_id: uuid.UUID, user: CurrentUser, db: Db) -> ResumeOut:
    return resumes.get_resume(db, user.id, resume_id)


@router.post("/{resume_id}/versions", status_code=201)
def save_version(resume_id: uuid.UUID, body: EditResumeIn, user: CurrentUser, db: Db) -> VersionOut:
    return resumes.edit_resume(db, user.id, resume_id, body.content, body.note)


@router.post("/{resume_id}/primary")
def set_primary(resume_id: uuid.UUID, user: CurrentUser, db: Db) -> ResumeOut:
    return resumes.set_primary(db, user.id, resume_id)


@router.delete("/{resume_id}", status_code=204)
def delete_resume(resume_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    resumes.delete_resume(db, user.id, resume_id)
