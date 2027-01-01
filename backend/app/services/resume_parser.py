"""Turns an uploaded PDF or DOCX into text, then into structured data."""

import io
import re
import zipfile

import docx
import pypdf
from pydantic import BaseModel, Field

from app.ai import client as ai
from app.core.config import get_settings
from app.core.errors import Invalid
from app.services.facts import appears_in
from app.services.skills_taxonomy import canonical_skill, extract_skills

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_PAGES = 30
MAX_TEXT = 100_000


def validate_upload(filename: str, data: bytes) -> tuple[str, str]:
    """Check size, extension and the real file signature. Returns (suffix, mime)."""
    limit = get_settings().max_upload_mb
    if not data:
        raise Invalid("The file is empty")
    if len(data) > limit * 1024 * 1024:
        raise Invalid(f"The file is larger than {limit} MB")
    name = filename.lower()
    if name.endswith(".pdf"):
        if not data.startswith(b"%PDF-"):
            raise Invalid("This file is not a valid PDF")
        return ".pdf", PDF_MIME
    if name.endswith(".docx"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "word/document.xml" not in archive.namelist():
                    raise Invalid("This file is not a valid Word document")
                if sum(i.file_size for i in archive.infolist()) > 60 * 1024 * 1024:
                    raise Invalid("This document expands to an unreasonable size")
        except zipfile.BadZipFile as exc:
            raise Invalid("This file is not a valid Word document") from exc
        return ".docx", DOCX_MIME
    raise Invalid("Upload a PDF or DOCX file")


def extract_text(suffix: str, data: bytes) -> str:
    try:
        text = _pdf_text(data) if suffix == ".pdf" else _docx_text(data)
    except Invalid:
        raise
    except Exception as exc:  # both libraries raise many types on damaged files
        raise Invalid("The file could not be read. It may be damaged.") from exc
    text = re.sub(r"[ \t]+", " ", text.replace("\x00", ""))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 40:
        raise Invalid("No readable text found. A scanned resume must be converted to text (OCR) first.")
    return text[:MAX_TEXT]


def _pdf_text(data: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise Invalid("The PDF is password protected")
    if len(reader.pages) > MAX_PAGES:
        raise Invalid(f"The PDF has more than {MAX_PAGES} pages")
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_text(data: bytes) -> str:
    document = docx.Document(io.BytesIO(data))
    lines = []
    for block in document.iter_inner_content():
        if hasattr(block, "rows"):
            for row in block.rows:
                cells = list(dict.fromkeys(c.text.strip() for c in row.cells if c.text.strip()))
                lines.append(" | ".join(cells))
        else:
            is_bullet = "list" in (block.style.name or "").lower()
            lines.append(f"- {block.text}" if is_bullet and block.text.strip() else block.text)
    return "\n".join(lines)


class ParsedEducation(BaseModel):
    degree: str
    branch: str | None = None
    university: str
    start_date: str | None = Field(default=None, description="YYYY-MM if stated")
    graduation_date: str | None = Field(default=None, description="YYYY-MM if stated")
    cgpa: str | None = None
    achievements: list[str] = []


class ParsedExperience(BaseModel):
    company: str
    position: str
    employment_type: str | None = Field(
        default=None, description="full_time, part_time, contract or internship, if clear"
    )
    location: str | None = None
    start_date: str | None = Field(default=None, description="YYYY-MM if stated")
    end_date: str | None = Field(default=None, description="YYYY-MM if stated; null when current")
    responsibilities: list[str] = []
    achievements: list[str] = []


class ParsedProject(BaseModel):
    title: str
    description: str | None = None
    technologies: list[str] = []
    github_url: str | None = None
    live_url: str | None = None


class ParsedCertification(BaseModel):
    name: str
    issuer: str | None = None
    issue_date: str | None = Field(default=None, description="YYYY-MM if stated")


class ParsedResume(BaseModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    headline: str | None = None
    summary: str | None = None
    skills: list[str] = []
    education: list[ParsedEducation] = []
    experience: list[ParsedExperience] = []
    projects: list[ParsedProject] = []
    certifications: list[ParsedCertification] = []


def parse_basic(text: str) -> ParsedResume:
    """What can be read reliably without AI: contact details, links and known skills."""

    def first(pattern: str) -> str | None:
        match = re.search(pattern, text, re.IGNORECASE)
        return match.group().rstrip(".,;)") if match else None

    def link(pattern: str) -> str | None:
        found = first(pattern)
        return found if not found or found.startswith("http") else f"https://{found}"

    return ParsedResume(
        email=first(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
        phone=first(r"(?<![\d/])\+?\d[\d ()-]{8,16}\d(?!\d)"),
        linkedin_url=link(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w%-]+"),
        github_url=link(r"(?:https?://)?(?:www\.)?github\.com/[\w-]+"),
        skills=extract_skills(text),
    )


def parse_with_ai(text: str) -> tuple[ParsedResume, str]:
    basic = parse_basic(text)
    shared = text
    for found in (basic.phone, basic.linkedin_url, basic.github_url):
        if found:  # contact details are read here and not sent
            shared = shared.replace(found.removeprefix("https://"), "(hidden)")
    parsed, model = ai.generate(
        f"{ai.tagged('resume_text', shared)}\n\nExtract this resume into the given structure.",
        ParsedResume,
        system="You extract resumes. Copy wording from the resume. Leave a field null or a list empty when the resume "
        "does not state it. Only list a skill the resume names. Do not infer skills from job titles.",
    )
    parsed = parsed.model_copy(
        update={f: getattr(basic, f) for f in ("email", "phone", "linkedin_url", "github_url")}
    )
    return keep_supported(parsed, text), model


def keep_supported(parsed: ParsedResume, text: str) -> ParsedResume:
    """Drop anything whose key facts are not in the resume text."""

    def ok(value: str | None) -> bool:
        return value is None or appears_in(value, text)

    known = {s.lower() for s in extract_skills(text)}
    clean = parsed.model_copy(deep=True)
    clean.skills = list(
        dict.fromkeys(
            canonical_skill(s) for s in parsed.skills if ok(s) or canonical_skill(s).lower() in known
        )
    )
    clean.experience = [e for e in clean.experience if ok(e.company) and ok(e.position)]
    clean.education = [e for e in clean.education if ok(e.university)]
    clean.projects = [p for p in clean.projects if ok(p.title)]
    clean.certifications = [c for c in clean.certifications if ok(c.name)]
    for name in ("full_name", "email", "phone"):
        if not ok(getattr(clean, name)):
            setattr(clean, name, None)
    for name in ("linkedin_url", "github_url", "portfolio_url"):
        url = getattr(clean, name)
        if url and not ok(re.sub(r"^https?://(www\.)?", "", url)):
            setattr(clean, name, None)
    return clean
