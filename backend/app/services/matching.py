"""Transparent job matching.

Every component is a fraction from 0 to 1 with a fixed weight. A component we have no data for is left
out and the other weights are scaled up, so missing data neither helps nor hurts. The result says how
well a listing fits the profile. It is not a probability of being hired.
"""

import re
import uuid
from collections import Counter

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Job, JobMatch, SkillGap
from app.services import profile as profiles
from app.services.jobs import visible_to
from app.services.skills_taxonomy import canonical_skill, extract_skills

VERSION = "rules-1"
WEIGHTS = {"skills": 45, "role": 15, "experience": 15, "location": 10, "projects": 5, "employment_type": 5,
           "education": 5}  # fmt: skip
# Best score possible when a listing names fewer than four known skills.
LOW_EVIDENCE_CAP = 65
LEVEL_YEARS = {"intern": 0, "entry": 0, "mid": 2, "senior": 5, "lead": 7}
_FILLER = {"the", "and", "of", "for", "a", "an", "in", "m", "f", "d", "w", "x", "ii", "iii", "i"}
_DEGREES = (
    (4, r"\b(ph\.?d|doctorate|doctoral)\b"),
    (3, r"\b(master'?s?|m\.?tech|m\.?sc|mba|m\.?s\.?(?= degree| in)|mca|m\.e\.)"),
    (2, r"\b(bachelor'?s?|b\.?tech|b\.?sc|b\.?e\.|b\.?a\.?(?= degree| in)|bca|b\.?com|undergraduate degree|b\.?s\.?(?= degree| in|/))"),
    (1, r"\b(diploma|associate'?s? degree)\b"),
)  # fmt: skip


def degree_level(text: str, lowest: bool = False) -> int:
    levels = [level for level, pattern in _DEGREES if re.search(pattern, text, re.IGNORECASE)]
    return (min(levels) if lowest else max(levels)) if levels else 0


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9+#.]+", text.lower())) - _FILLER


def candidate_skills(snap: dict) -> set[str]:
    listed = {canonical_skill(s["name"]) for s in snap["skills"]}
    used = {canonical_skill(t) for p in snap["projects"] for t in p["technologies"]}
    return listed | used


def score_job(snap: dict, job: Job) -> dict:
    owned = {s.lower() for s in candidate_skills(snap)}
    wanted = job.required_skills
    matching = [s for s in wanted if s.lower() in owned]
    missing = [s for s in wanted if s.lower() not in owned]
    parts: dict[str, tuple[float, str] | None] = dict.fromkeys(WEIGHTS)

    if wanted and owned:
        # Listings name many tools in passing: covering ten of them counts as full coverage.
        target = min(len(wanted), 10)
        parts["skills"] = (
            min(1.0, len(matching) / target),
            f"You have {len(matching)} of {len(wanted)} skills found in the listing",
        )
    elif wanted:
        parts["skills"] = 0.0, "Your profile has no skills yet"

    if snap["target_roles"]:
        title = _words(job.title)
        best = max(snap["target_roles"], key=lambda r: len(_words(r) & title) / max(1, len(_words(r))))
        overlap = len(_words(best) & title) / max(1, len(_words(best)))
        parts["role"] = overlap, f"Title compared with your target role “{best}”"

    needed = job.min_years if job.min_years is not None else LEVEL_YEARS.get(job.experience_level or "")
    have = snap["years_of_experience"]
    if needed is not None:
        if have >= needed:
            junior = job.experience_level in ("intern", "entry") and have >= 4
            parts["experience"] = (0.6, f"You have {have:g} years, more than this junior role expects") if junior else (
                1.0, f"You have {have:g} years; about {needed} expected")  # fmt: skip
        else:
            parts["experience"] = (
                max(0.0, 1 - (needed - have) / max(needed, 2)),
                f"You have {have:g} years; about {needed} expected",
            )

    parts["location"] = _location(snap, job)

    if wanted and snap["projects"]:
        shown = {canonical_skill(t).lower() for p in snap["projects"] for t in p["technologies"]}
        shown |= {s.lower() for p in snap["projects"] for s in extract_skills(p["description"] or "")}
        proven = [s for s in wanted if s.lower() in shown]
        parts["projects"] = (
            min(1.0, len(proven) / min(len(wanted), 5)),
            f"Your projects show {len(proven)} of the requested skills",
        )

    if snap["employment_types"] and job.employment_type:
        ok = job.employment_type in snap["employment_types"]
        label = job.employment_type.replace("_", "-")
        parts["employment_type"] = (
            (1.0, f"{label} is what you want") if ok else (0.0, f"{label} is not in your preferences")
        )

    asked = degree_level("\n".join(job.requirements) or job.description, lowest=True)
    if asked:
        mine = max((degree_level(e["degree"]) for e in snap["education"]), default=0)
        parts["education"] = (1.0, "Your degree meets the stated level") if mine >= asked else (
            0.3 if mine else 0.0, "The listing asks for a higher degree than your profile shows")  # fmt: skip

    known = {name: value for name, value in parts.items() if value is not None}
    # A listing that names only one to three skills says little, so skills count for less there.
    weights = WEIGHTS | {"skills": round(WEIGHTS["skills"] * min(1, len(wanted) / 4))}
    total = sum(weights[n] for n in known)
    score = round(100 * sum(weights[n] * value[0] for n, value in known.items()) / total) if total else 0
    if len(wanted) < 4:
        score = min(score, LOW_EVIDENCE_CAP)
    components = [
        {
            "name": name,
            "weight": weights[name],
            "score": round(known[name][0] * 100) if name in known else None,
            "detail": known[name][1] if name in known else "Not enough information to compare",
        }
        for name in WEIGHTS
    ]
    return {
        "score": score,
        "components": components,
        "matching_skills": matching,
        "missing_skills": missing,
        "explanation": _explain(score, matching, missing, components, len(wanted)),
        "recommendations": _recommend(missing, components, snap),
    }


def _location(snap: dict, job: Job) -> tuple[float, str] | None:
    modes, places = snap["work_modes"], snap["preferred_locations"] or [p for p in (snap["location"],) if p]
    if not modes and not places:
        return None
    if job.work_mode == "remote":
        if not modes or "remote" in modes:
            return 1.0, "Remote, which suits you. Check the listing for country limits"
        return 0.3, "Remote, but you prefer to work on site"
    if not job.location:
        return None
    here = any(p.lower() in job.location.lower() or job.location.lower() in p.lower() for p in places)
    if here:
        ok = not modes or job.work_mode is None or job.work_mode in modes
        return (
            (1.0, f"{job.location} is one of your locations")
            if ok
            else (0.6, f"Right place, but {job.work_mode}")
        )
    if modes == ["remote"]:
        return 0.0, "Not remote"
    if not places:
        return None
    return 0.0, f"{job.location} is not one of your locations"


def _explain(score: int, matching: list, missing: list, components: list, wanted: int) -> str:
    level = "Strong" if score >= 75 else "Good" if score >= 60 else "Partial" if score >= 40 else "Weak"
    text = f"{level} fit with your profile."
    if matching:
        text += f" You already have {', '.join(matching[:5])}."
    if missing:
        text += f" The listing also mentions {', '.join(missing[:5])}."
    if wanted < 4:
        text += " The listing names few recognisable skills, so read it before relying on this score."
    low = [
        c["detail"]
        for c in components
        if c["name"] != "skills" and c["score"] is not None and c["score"] < 40
    ]
    return text + (f" Watch out: {low[0]}." if low else "")


def _recommend(missing: list, components: list, snap: dict) -> list[str]:
    tips = []
    if missing:
        tips.append(
            f"If you have used {', '.join(missing[:3])}, add it to your profile. Otherwise plan to learn it."
        )
    scores = {c["name"]: c["score"] for c in components}
    if scores["projects"] is not None and scores["projects"] < 40:
        tips.append("Add a project that uses the main skills of this role.")
    if not snap["projects"]:
        tips.append("Add projects to your profile so they can count as evidence.")
    if scores["experience"] is not None and scores["experience"] < 60:
        tips.append("The role expects more experience. Lead with your most relevant results.")
    return tips


def match_jobs(db: Session, user_id: uuid.UUID, job_ids: list[uuid.UUID] | None = None) -> list[JobMatch]:
    """Score jobs for a user (all active ones by default) and refresh their skill gaps."""
    snap = profiles.snapshot(db, user_id)
    query = select(Job).where(visible_to(user_id), Job.is_active)
    if job_ids is not None:
        query = query.where(Job.id.in_(job_ids))
    rows = [
        {
            "id": uuid.uuid4(),
            "user_id": user_id,
            "job_id": job.id,
            "algorithm_version": VERSION,
            **score_job(snap, job),
        }
        for job in db.scalars(query)
    ]
    for start in range(0, len(rows), 500):
        statement = insert(JobMatch).values(rows[start : start + 500])
        updated = {c: statement.excluded[c] for c in (
            "score", "components", "matching_skills", "missing_skills", "explanation", "recommendations",
            "algorithm_version")}  # fmt: skip
        db.execute(statement.on_conflict_do_update(index_elements=["user_id", "job_id"], set_=updated))
    refresh_skill_gaps(db, user_id)
    db.flush()
    if not rows:
        return []
    ids = [r["job_id"] for r in rows]
    query = select(JobMatch).where(JobMatch.user_id == user_id, JobMatch.job_id.in_(ids))
    return list(db.scalars(query.order_by(JobMatch.score.desc()).execution_options(populate_existing=True)))


def refresh_skill_gaps(db: Session, user_id: uuid.UUID, sample: int = 50) -> list[SkillGap]:
    """The skills most often missing among the user's best-matching live jobs."""
    top = db.scalars(
        select(JobMatch).join(Job).where(JobMatch.user_id == user_id, Job.is_active)
        .order_by(JobMatch.score.desc()).limit(sample)
    ).all()  # fmt: skip
    counts = Counter(skill for match in top for skill in match.missing_skills)
    db.execute(delete(SkillGap).where(SkillGap.user_id == user_id))
    gaps = [
        SkillGap(user_id=user_id, skill=skill, job_count=count, share=round(count / len(top), 3))
        for skill, count in counts.most_common(15)
    ]
    db.add_all(gaps)
    return gaps
