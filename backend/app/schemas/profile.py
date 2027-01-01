import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.schemas.common import (
    EmploymentType,
    Input,
    Level,
    LongText,
    Output,
    Text,
    TextList,
    WebUrl,
    WorkMode,
)

Bullets = Annotated[
    list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]],
    Field(max_length=30),
]


class ProfileUpdate(Input):
    full_name: Text | None = None
    headline: Text | None = None
    summary: LongText | None = None
    career_objective: LongText | None = None
    phone: Annotated[str, StringConstraints(pattern=r"^\+?[\d ()\-.]{6,30}$")] | None = None
    location: Text | None = None
    country: Text | None = None
    linkedin_url: WebUrl | None = None
    github_url: WebUrl | None = None
    portfolio_url: WebUrl | None = None
    target_roles: TextList | None = None
    preferred_locations: TextList | None = None
    work_modes: list[WorkMode] | None = None
    employment_types: list[EmploymentType] | None = None
    preferred_industries: TextList | None = None
    experience_level: Level | None = None
    expected_salary_min: int | None = Field(default=None, ge=0, le=10**12)
    expected_salary_currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None

    def changes(self) -> dict:
        """Only the fields that were sent. Lists cannot be null in the database, so null clears them."""
        lists = {
            "target_roles",
            "preferred_locations",
            "work_modes",
            "employment_types",
            "preferred_industries",
        }
        data = self.model_dump(exclude_unset=True)
        return {k: [] if v is None and k in lists else v for k, v in data.items()}


class Completeness(Output):
    percent: int
    missing: list[str]


class ProfileOut(Output):
    full_name: str
    email: str
    headline: str | None
    summary: str | None
    career_objective: str | None
    phone: str | None
    location: str | None
    country: str | None
    linkedin_url: str | None
    github_url: str | None
    portfolio_url: str | None
    target_roles: list[str]
    preferred_locations: list[str]
    work_modes: list[str]
    employment_types: list[str]
    preferred_industries: list[str]
    experience_level: str | None
    expected_salary_min: int | None
    expected_salary_currency: str | None
    years_of_experience: float
    completeness: Completeness


class _Dated(Input):
    @model_validator(mode="after")
    def _order(self):
        start = getattr(self, "start_date", None)
        end = getattr(self, "end_date", None) or getattr(self, "graduation_date", None)
        if start and end and end < start:
            raise ValueError("the end date is before the start date")
        return self


class EducationIn(_Dated):
    degree: Text
    branch: Text | None = None
    university: Text
    start_date: date | None = None
    graduation_date: date | None = None
    cgpa: Annotated[str, StringConstraints(max_length=20)] | None = None
    achievements: Bullets = []


class ExperienceIn(_Dated):
    company: Text
    position: Text
    employment_type: EmploymentType | None = None
    location: Text | None = None
    start_date: date | None = None
    end_date: date | None = None
    responsibilities: Bullets = []
    achievements: Bullets = []


class SkillIn(Input):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    category: Annotated[str, StringConstraints(max_length=80)] | None = None
    proficiency: Literal["beginner", "intermediate", "advanced", "expert"] | None = None
    years: float | None = Field(default=None, ge=0, le=60)


class ProjectIn(Input):
    title: Text
    description: LongText | None = None
    technologies: TextList = []
    github_url: WebUrl | None = None
    live_url: WebUrl | None = None


class CertificationIn(Input):
    name: Text
    issuer: Text | None = None
    issue_date: date | None = None
    credential_url: WebUrl | None = None


class EducationOut(EducationIn, Output):
    model_config = {"from_attributes": True, "extra": "ignore"}
    id: uuid.UUID


class ExperienceOut(ExperienceIn, Output):
    model_config = {"from_attributes": True, "extra": "ignore"}
    id: uuid.UUID


class SkillOut(SkillIn, Output):
    model_config = {"from_attributes": True, "extra": "ignore"}
    id: uuid.UUID


class ProjectOut(Output):
    # Resume imports may hold partial links, so links are not re-validated on the way out.
    id: uuid.UUID
    title: str
    description: str | None
    technologies: list[str]
    github_url: str | None
    live_url: str | None


class CertificationOut(Output):
    id: uuid.UUID
    name: str
    issuer: str | None
    issue_date: date | None
    credential_url: str | None


SECTION_SCHEMAS = {
    "education": (EducationIn, EducationOut),
    "experience": (ExperienceIn, ExperienceOut),
    "skills": (SkillIn, SkillOut),
    "projects": (ProjectIn, ProjectOut),
    "certifications": (CertificationIn, CertificationOut),
}
