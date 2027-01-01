import base64
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.core.errors import NotFound
from app.mcp_servers.base import create_server, tool
from app.schemas.resume import ResumeContent
from app.services import resume_export, resumes

KEY = "resume"
server = create_server(KEY)


class ResumeResult(BaseModel):
    resume_id: uuid.UUID
    version_id: uuid.UUID
    version: int
    title: str
    kind: str
    generator: str = Field(description="profile (no AI), claude, user or upload")
    note: str | None
    content: ResumeContent


def _out(version) -> ResumeResult:
    return ResumeResult(resume_id=version.resume_id, version_id=version.id, version=version.version, title=version.resume.title,
                        kind=version.resume.kind, generator=version.generator, note=version.note, content=version.content)  # fmt: skip


@tool(server, KEY, title="Get resume", read_only=True)
def get_resume(
    db, user,
    version_id: Annotated[uuid.UUID | None, Field(description="A specific version. Omit for the best one available.")] = None,
    job_id: Annotated[uuid.UUID | None, Field(description="Prefer the resume written for this job")] = None,
) -> ResumeResult:  # fmt: skip
    """Get a resume: the given version, the newest one for a job, or the user's primary resume."""
    version = (
        resumes.get_version(db, user.user_id, version_id)
        if version_id
        else resumes.best_version(db, user.user_id, job_id)
    )
    if version is None:
        raise NotFound("The user has no resume yet. Use generate_resume.")
    return _out(version)


@tool(server, KEY, title="Generate resume", idempotent=False)
def generate_resume(
    db, user,
    job_id: Annotated[uuid.UUID | None, Field(description="Tailor to this job. Omit for a general resume.")] = None,
) -> ResumeResult:  # fmt: skip
    """Write a new resume version from the user's profile. Employers, titles, dates and degrees are copied from
    the profile, and rewritten text that mentions unsupported numbers or skills is discarded."""
    return _out(resumes.generate_resume(db, user.user_id, job_id))


@tool(server, KEY, title="Update resume", idempotent=False)
def update_resume(
    db, user, resume_id: uuid.UUID, content: ResumeContent,
    note: Annotated[str | None, Field(description="What changed", max_length=300)] = None,
) -> ResumeResult:  # fmt: skip
    """Save edited content as a new version. Earlier versions stay available."""
    return _out(resumes.edit_resume(db, user.user_id, resume_id, content, note))


class ExportedFile(BaseModel):
    file_name: str
    mime_type: str
    size_bytes: int
    base64: str


@tool(server, KEY, title="Export resume", read_only=True)
def export_resume(db, user, version_id: uuid.UUID, format: Literal["pdf", "docx"] = "pdf") -> ExportedFile:
    """Render a resume version as an ATS-friendly PDF or Word file, returned as base64."""
    version = resumes.get_version(db, user.user_id, version_id)
    data = (
        resume_export.to_pdf(version.content) if format == "pdf" else resume_export.to_docx(version.content)
    )
    mime = "application/pdf" if format == "pdf" else resumes.parser.DOCX_MIME
    return ExportedFile(file_name=f"resume-v{version.version}.{format}", mime_type=mime, size_bytes=len(data),
                        base64=base64.b64encode(data).decode())  # fmt: skip
