from datetime import timedelta

import httpx
import pytest

from app.core.db import session_scope
from app.core.security import now
from app.models import Job
from app.providers import registry
from app.providers.base import JobQuery, html_to_text
from app.services import jobs, matching
from app.services.skills_taxonomy import extract_skills
from tests.fakes import PYTHON_AD, listing


def test_discovery_stores_scores_and_reports(seeker, source):
    report = seeker("POST", "/jobs/discover", 200, json={"keywords": ["python"]})
    assert report["created"] == 3 and report["sources"][0]["status"] == "ok"
    assert source.queries[0].keywords == ["python"]
    page = seeker("GET", "/jobs?sort=score", 200)
    assert page["total"] == 3 and page["items"][0]["title"] == "Python Developer"
    scores = [j["match_score"] for j in page["items"]]
    assert scores == sorted(scores, reverse=True) and scores[0] >= 70 > scores[-1]
    again = seeker("POST", "/jobs/discover", 200, json={})
    assert again["created"] == 0 and again["updated"] == 3
    assert source.queries[1].keywords == ["Python Developer"]  # falls back to the target roles


def test_job_detail_has_sections_and_explained_match(seeker, job_ids):
    seeker("POST", "/matches/refresh", 200)
    job = seeker("GET", f"/jobs/{job_ids[0]}", 200)
    assert "FastAPI or Django" in job["requirements"] and "Review code" in job["responsibilities"]
    assert job["min_years"] == 2 and job["apply_url"].startswith("https://jobs.example.com/")
    match = job["match"]
    assert "Python" in match["matching_skills"] and "Kubernetes" in match["missing_skills"]
    assert {c["name"] for c in match["components"]} and match["explanation"] and match["recommendations"]


@pytest.mark.parametrize(("query", "titles"), [
    ("q=spark", {"Python Data Engineer"}), ("location=pune", {"Python Developer"}), ("company=red", {"Senior Java Architect"}),
    ("work_mode=remote", {"Python Data Engineer"}), ("employment_type=contract", {"Python Data Engineer"}),
    ("min_score=60", {"Python Developer"}), ("q=%25", set()), ("q=';DROP TABLE jobs;--", set()),
])  # fmt: skip
def test_filters(seeker, job_ids, query, titles):
    seeker("POST", "/matches/refresh", 200)
    found = {j["title"] for j in seeker("GET", f"/jobs?{query}", 200)["items"]}
    assert titles <= found if query == "min_score=60" else found == titles


def test_pagination(seeker, job_ids):
    first, second = (seeker("GET", f"/jobs?page={n}&page_size=2", 200) for n in (1, 2))
    assert len(first["items"]) == 2 and len(second["items"]) == 1 and first["total"] == 3
    assert not {j["id"] for j in first["items"]} & {j["id"] for j in second["items"]}
    seeker("GET", "/jobs?page_size=1000", 422)


def test_same_job_from_two_sources_is_merged(user, source):
    source.jobs = [
        listing("a", "Python Developer", "Blue Harbor", PYTHON_AD, location="Pune, India"),
        listing("b", "Python developer ", "Blue Harbor Inc.", PYTHON_AD, location="Pune, India"),
    ]
    with session_scope() as db:
        report = jobs.discover_jobs(db, JobQuery())
    assert user("GET", "/jobs", 200)["total"] + report.duplicates == 2


def test_failing_source_is_reported_not_fatal(seeker, source):
    source.fail = httpx.ConnectTimeout("too slow")
    report = seeker("POST", "/jobs/discover", 200, json={"keywords": ["x"]})
    assert report["fetched"] == 0 and report["sources"][0]["status"] == "error"
    shown = seeker("GET", "/jobs/sources", 200)[0]
    assert shown["last_status"] == "error" and "ConnectTimeout" in shown["last_error"]


def test_expired_jobs_are_hidden(user, job_ids):
    with session_scope() as db:
        for job in db.query(Job):
            job.expires_at = now() - timedelta(days=1)
    with session_scope() as db:
        assert jobs.expire_jobs(db) == 3
    assert user("GET", "/jobs", 200)["total"] == 0
    assert user("GET", "/jobs?include_expired=true", 200)["total"] == 3


def test_manual_job_is_private(seeker, other):
    body = {
        "title": "Python Developer",
        "company": "Tiny Shop",
        "description": PYTHON_AD,
        "apply_url": "https://tiny.example/jobs/1",
    }
    job = seeker("POST", "/jobs", 201, json=body)
    assert job["match"]["score"] > 0
    other("GET", f"/jobs/{job['id']}", 404)
    assert other("GET", "/jobs", 200)["total"] == 0
    seeker("POST", "/jobs", 422, json=body | {"apply_url": "javascript:alert(1)"})


def test_save_and_unsave(seeker, job_ids):
    seeker("POST", f"/jobs/{job_ids[0]}/save", 200)
    seeker("POST", f"/jobs/{job_ids[0]}/save", 200)
    assert seeker("GET", "/jobs?saved_only=true", 200)["total"] == 1
    seeker("DELETE", f"/jobs/{job_ids[0]}/save", 204)
    assert seeker("GET", "/jobs?saved_only=true", 200)["total"] == 0


def test_score_falls_with_missing_skills_and_never_claims_a_chance():
    snap = {"skills": [{"name": s, "proficiency": None} for s in ("Python", "FastAPI", "PostgreSQL", "Docker")], "experience": [],
            "projects": [], "education": [], "certifications": [], "years_of_experience": 3, "target_roles": ["Python Developer"],
            "preferred_locations": [], "work_modes": [], "employment_types": [], "experience_level": None, "location": None,
            "expected_salary_min": None, "expected_salary_currency": None, "headline": None, "summary": None, "country": None}  # fmt: skip

    def score(skills):
        job = Job(title="Python Developer", company="X", description="", required_skills=skills, requirements=[], responsibilities=[],
                  min_years=2, work_mode=None, location=None, employment_type=None, experience_level=None)  # fmt: skip
        return matching.score_job(snap, job)

    good, poor = (
        score(["Python", "FastAPI", "PostgreSQL", "Docker"]),
        score(["Java", "Oracle", "Kafka", "Spring Boot"]),
    )
    assert good["score"] > poor["score"] + 30 and poor["matching_skills"] == []
    assert "chance" not in good["explanation"].lower() and "probab" not in good["explanation"].lower()


def test_skill_extraction_avoids_ordinary_words():
    found = extract_skills(
        "Go the extra mile. We excel at R&D, and C-level reporting. You know Python, C++ and Node.js."
    )
    assert {"Python", "C++", "Node.js"} <= set(found) and not {"Go", "R", "C", "Excel"} & set(found)


def test_listing_markup_becomes_plain_text():
    text = html_to_text(
        "&lt;p&gt;Hi&lt;script&gt;alert(1)&lt;/script&gt;&lt;/p&gt;&lt;ul&gt;&lt;li&gt;One&lt;/li&gt;&lt;/ul&gt;"
    )
    assert text == "Hi\n\n- One" or text == "Hi\n- One"
    assert "<" not in text


PAYLOADS = {
    "remotive": (registry.Remotive, {"jobs": [{
        "id": 7, "title": "Python Dev", "company_name": "R Co", "description": "<p>Python</p>", "url": "https://remotive.com/7",
        "candidate_required_location": "Worldwide", "job_type": "full_time", "salary": "$90k - $120k", "publication_date": "2026-12-01T10:00:00"}]}),
    "arbeitnow": (registry.Arbeitnow, {"data": [{
        "slug": "py-1", "title": "Python Dev", "company_name": "A Co", "description": "<p>Python</p>", "url": "https://arbeitnow.com/1",
        "location": "Berlin", "remote": True, "job_types": ["Full Time"], "created_at": 1790000000}]}),
    "greenhouse": (registry.Greenhouse, {"jobs": [{
        "id": 9, "title": "Python Dev", "company_name": "G Co", "content": "&lt;p&gt;Python&lt;/p&gt;", "absolute_url": "https://gh.example/9",
        "location": {"name": "Remote - India"}, "first_published": "2026-12-01T10:00:00Z", "departments": [{"name": "Eng"}]}]}),
    "lever": (registry.Lever, [{
        "id": "x", "text": "Python Dev", "descriptionPlain": "Python", "hostedUrl": "https://jobs.lever.co/x", "createdAt": 1790000000000,
        "categories": {"location": "London", "commitment": "Full-time"}, "workplaceType": "hybrid", "lists": [{"text": "Needs", "content": "<li>SQL</li>"}]}]),
    "ashby": (registry.Ashby, {"jobs": [{
        "id": "y", "title": "Python Dev", "descriptionPlain": "Python", "jobUrl": "https://jobs.ashbyhq.com/y", "location": "Paris",
        "employmentType": "FullTime", "isRemote": True, "publishedAt": "2026-12-01T10:00:00Z"}]}),
    "adzuna": (registry.Adzuna, {"results": [{
        "id": 3, "title": "Python Dev", "company": {"display_name": "Z Co"}, "description": "Python", "redirect_url": "https://adzuna.example/3",
        "location": {"display_name": "Mumbai"}, "salary_min": 100, "salary_is_predicted": "1", "created": "2026-12-01T10:00:00Z"}]}),
    "usajobs": (registry.UsaJobs, {"SearchResult": {"SearchResultItems": [{"MatchedObjectId": 5, "MatchedObjectDescriptor": {
        "PositionTitle": "Python Dev", "OrganizationName": "Agency", "PositionURI": "https://usajobs.example/5", "PositionLocationDisplay": "DC",
        "QualificationSummary": "Python", "PositionRemuneration": [{"MinimumRange": "90000", "MaximumRange": "120000", "RateIntervalCode": "PA"}]}}]}}),
}  # fmt: skip


@pytest.mark.parametrize("key", PAYLOADS)
def test_adapters_read_their_source_format(key):
    adapter, payload = PAYLOADS[key]
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))
    job = adapter().search(JobQuery(keywords=["python"]), http)[0]
    assert (
        job.title == "Python Dev"
        and job.company
        and job.apply_url.startswith("https://")
        and "Python" in job.description
    )
    if key == "remotive":
        assert (job.salary_min, job.salary_max, job.salary_currency) == (90_000, 120_000, "USD")
    if key == "adzuna":
        assert job.salary_min is None  # Adzuna's own estimate must not look like the employer's figure
    if key == "usajobs":
        assert job.salary_max == 120_000


@pytest.mark.parametrize("adapter", [registry.Adzuna, registry.UsaJobs])
def test_keyed_sources_say_what_they_need(adapter):
    status = adapter().status()
    assert not status.configured and "Needs" in status.message


@pytest.mark.live
@pytest.mark.parametrize(
    "adapter", [registry.Remotive, registry.Arbeitnow, registry.Greenhouse, registry.Lever, registry.Ashby]
)
def test_live_sources(adapter):
    with httpx.Client(timeout=20, follow_redirects=True) as http:
        assert adapter().search(JobQuery(), http)[0].apply_url.startswith("https://")
