from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResumeContact(_Strict):
    name: str = Field(max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=200)
    links: list[str] = Field(default=[], max_length=6)


class ResumeExperience(_Strict):
    source_id: str | None = None
    company: str = Field(max_length=300)
    position: str = Field(max_length=300)
    location: str | None = Field(default=None, max_length=200)
    start: str | None = Field(default=None, max_length=20)
    end: str | None = Field(default=None, max_length=20)
    current: bool = False
    bullets: list[str] = Field(default=[], max_length=20)


class ResumeEducation(_Strict):
    degree: str = Field(max_length=300)
    branch: str | None = Field(default=None, max_length=300)
    university: str = Field(max_length=300)
    start: str | None = Field(default=None, max_length=20)
    end: str | None = Field(default=None, max_length=20)
    cgpa: str | None = Field(default=None, max_length=20)
    achievements: list[str] = Field(default=[], max_length=10)


class ResumeProject(_Strict):
    source_id: str | None = None
    title: str = Field(max_length=300)
    description: str | None = Field(default=None, max_length=2000)
    technologies: list[str] = Field(default=[], max_length=30)
    url: str | None = Field(default=None, max_length=500)


class ResumeCertification(_Strict):
    name: str = Field(max_length=300)
    issuer: str | None = Field(default=None, max_length=300)
    date: str | None = Field(default=None, max_length=20)


class ResumeContent(_Strict):
    contact: ResumeContact
    headline: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=2000)
    skills: list[str] = Field(default=[], max_length=80)
    experience: list[ResumeExperience] = Field(default=[], max_length=30)
    education: list[ResumeEducation] = Field(default=[], max_length=15)
    projects: list[ResumeProject] = Field(default=[], max_length=30)
    certifications: list[ResumeCertification] = Field(default=[], max_length=30)
