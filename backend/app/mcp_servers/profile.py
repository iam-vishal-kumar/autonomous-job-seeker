from pydantic import BaseModel

from app.mcp_servers.base import create_server, tool
from app.schemas.profile import (
    CertificationOut,
    EducationOut,
    ExperienceOut,
    ProfileOut,
    ProfileUpdate,
    ProjectOut,
    SkillOut,
)
from app.services import profile as profiles

KEY = "profile"
server = create_server(KEY)


class CandidateProfile(ProfileOut):
    education: list[EducationOut]
    experience: list[ExperienceOut]
    skills: list[SkillOut]
    projects: list[ProjectOut]
    certifications: list[CertificationOut]


class SkillList(BaseModel):
    skills: list[SkillOut]


class ExperienceList(BaseModel):
    years_of_experience: float
    experience: list[ExperienceOut]


@tool(server, KEY, title="Get candidate profile", read_only=True)
def get_candidate_profile(db, user) -> CandidateProfile:
    """Get everything the user has entered: contact details, preferences, education, experience, skills,
    projects and certifications, plus how complete the profile is."""
    snap = profiles.snapshot(db, user.user_id)
    return CandidateProfile.model_validate({**snap, "completeness": profiles.completeness(snap)})


@tool(server, KEY, title="Update candidate profile")
def update_candidate_profile(db, user, changes: ProfileUpdate) -> ProfileOut:
    """Change contact details, summary or job preferences. Only the fields you send are changed.
    Record only what the user has said about themselves."""
    profiles.update_profile(db, user.user_id, changes.changes())
    snap = profiles.snapshot(db, user.user_id)
    return ProfileOut.model_validate({**snap, "completeness": profiles.completeness(snap)})


@tool(server, KEY, title="Get candidate skills", read_only=True)
def get_candidate_skills(db, user) -> SkillList:
    """List the user's skills with category, proficiency and years."""
    return SkillList(
        skills=[SkillOut.model_validate(s) for s in profiles.list_section(db, user.user_id, "skills")]
    )


@tool(server, KEY, title="Get candidate experience", read_only=True)
def get_candidate_experience(db, user) -> ExperienceList:
    """List the user's jobs and internships, and total years worked (overlaps counted once, internships excluded)."""
    items = profiles.list_section(db, user.user_id, "experience")
    return ExperienceList(years_of_experience=profiles.years_of_experience(items),
                          experience=[ExperienceOut.model_validate(e) for e in items])  # fmt: skip
