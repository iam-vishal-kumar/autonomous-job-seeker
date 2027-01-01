import io
import zipfile

import docx
import pytest

from app.services import resume_export, resume_parser

TEXT = [
    "Ravi Kumar", "ravi.kumar@example.com | +91 98765 43210 | github.com/ravik | linkedin.com/in/ravik",
    "Skills: Python, Django, PostgreSQL, Git", "Backend Developer, Orbit Systems, 2021 - 2024", "- Built an order API used by 30 stores",
]  # fmt: skip


def docx_file(lines=TEXT) -> bytes:
    document = docx.Document()
    for line in lines:
        document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def upload(user, data, name="cv.docx", expect=201):
    return user("POST", "/resumes/upload", expect, files={"file": (name, data)})


def test_profile_update_and_completeness(user):
    before = user("GET", "/profile", 200)
    assert before["completeness"]["percent"] < 30
    user.fill_profile()
    after = user("GET", "/profile", 200)
    assert after["completeness"]["percent"] >= 90 and after["target_roles"] == ["Python Developer"]
    assert after["years_of_experience"] > 2
    cleared = user("PATCH", "/profile", 200, json={"phone": None, "target_roles": None})
    assert cleared["phone"] is None and cleared["target_roles"] == []
    assert cleared["headline"] == "Backend developer"  # fields that were not sent stay


@pytest.mark.parametrize("body", [
    {"linkedin_url": "javascript:alert(1)"}, {"phone": "abc"}, {"work_modes": ["moon"]}, {"expected_salary_min": -1},
    {"user_id": "00000000-0000-0000-0000-000000000000"},
])  # fmt: skip
def test_profile_validation(user, body):
    user("PATCH", "/profile", 422, json=body)


@pytest.mark.parametrize(("section", "body", "change"), [
    ("education", {"degree": "MSc", "university": "Delhi University"}, {"degree": "MBA"}),
    ("experience", {"company": "Acme", "position": "Dev", "start_date": "2020-01-01"}, {"position": "Lead"}),
    ("skills", {"name": "Rust"}, {"proficiency": "advanced"}),
    ("projects", {"title": "Site", "live_url": "https://example.com"}, {"technologies": ["HTML"]}),
    ("certifications", {"name": "CKA"}, {"issuer": "CNCF"}),
])  # fmt: skip
def test_sections_create_edit_delete(user, section, body, change):
    item = user("POST", f"/{section}", 201, json=body)
    edited = user("PUT", f"/{section}/{item['id']}", 200, json=body | change)
    assert all(edited[k] == v for k, v in change.items())
    assert len(user("GET", f"/{section}", 200)) == 1
    user("DELETE", f"/{section}/{item['id']}", 204)
    assert user("GET", f"/{section}", 200) == []


def test_dates_and_duplicates(user):
    user(
        "POST",
        "/experience",
        422,
        json={"company": "A", "position": "B", "start_date": "2024-01-01", "end_date": "2020-01-01"},
    )
    user("POST", "/skills", 201, json={"name": "React"})
    user("POST", "/skills", 409, json={"name": "react"})


def test_upload_docx_import_and_original(user):
    data = docx_file()
    version = upload(user, data)
    assert version["parse_status"] == "basic" and "without AI" in version["note"]
    assert version["parsed"]["email"] == "ravi.kumar@example.com"
    assert {"Python", "Django", "PostgreSQL"} <= set(version["parsed"]["skills"])
    added = user("POST", f"/resumes/versions/{version['id']}/import", 200)
    assert added["skills"] >= 4 and user("GET", "/profile", 200)["phone"]
    assert (
        user("POST", f"/resumes/versions/{version['id']}/import", 200)["skills"] == 0
    )  # repeating adds nothing
    original = user("GET", f"/resumes/versions/{version['id']}/file", 200)
    assert original.content == data and "attachment" in original.headers["content-disposition"]
    upload(user, data, expect=409)


def test_upload_rejects_bad_files(user):
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * 200_000_000)
        z.writestr("[Content_Types].xml", b"x")
    for name, data in {
        "cv.exe": b"MZ" + b"0" * 50, "cv.pdf": docx_file(), "cv.docx": b"%PDF-1.4 not a docx", "empty.pdf": b"",
        "broken.pdf": b"%PDF-1.7\ngarbage", "bomb.docx": bomb.getvalue(), "big.pdf": b"%PDF" + b"0" * (5 * 1024 * 1024 + 1),
    }.items():  # fmt: skip
        response = user.http.post("/api/v1/resumes/upload", files={"file": (name, data)})
        assert response.status_code == 422, name
    assert user("GET", "/resumes", 200) == []


def test_generate_edit_versions_and_export(seeker):
    version = seeker("POST", "/resumes/generate", 201, json={})
    assert version["generator"] == "profile" and version["content"]["experience"][0]["company"] == "Acme Labs"
    content = version["content"] | {"headline": "API developer"}
    second = seeker(
        "POST",
        f"/resumes/{version['resume_id']}/versions",
        201,
        json={"content": content, "note": "New headline"},
    )
    assert second["version"] == 2
    resume = seeker("GET", f"/resumes/{version['resume_id']}", 200)
    assert [v["version"] for v in resume["versions"]] == [2, 1]
    assert (
        seeker("GET", f"/resumes/versions/{version['id']}", 200)["content"]["headline"] == "Backend developer"
    )
    pdf = seeker("GET", f"/resumes/versions/{second['id']}/export?format=pdf", 200)
    assert pdf.content.startswith(b"%PDF") and "Asha_Verma" in pdf.headers["content-disposition"]
    read_back = resume_parser.extract_text(".pdf", pdf.content)
    assert (
        "API developer" in read_back and "Acme Labs" in read_back and "Cut response time by 40%" in read_back
    )
    word = seeker("GET", f"/resumes/versions/{second['id']}/export?format=docx", 200)
    assert "Acme Labs" in resume_parser.extract_text(".docx", word.content)
    seeker("POST", f"/resumes/{version['resume_id']}/versions", 422, json={"content": {"nonsense": 1}})
    seeker("DELETE", f"/resumes/{version['resume_id']}", 204)
    assert seeker("GET", "/resumes", 200) == []


def test_generate_needs_a_profile(user):
    user("POST", "/resumes/generate", 422, json={})


def test_export_handles_markup_and_unicode():
    content = {"contact": {"name": "Zoë <b>Ł</b> & Co", "links": []}, "headline": None, "summary": "Earned ₹5 & <script>", "skills": [],
               "experience": [], "education": [], "projects": [], "certifications": []}  # fmt: skip
    assert "<script>" in resume_parser.extract_text(".pdf", resume_export.to_pdf(content))
    assert "Zoë" in resume_parser.extract_text(".docx", resume_export.to_docx(content))


def test_ai_only_features_say_what_is_missing(seeker, job_ids):
    for path in ("/resumes/cover-letters/generate",):
        error = seeker("POST", path, 503, json={"job_id": job_ids[0]})["error"]
        assert error["code"] == "ai_not_configured" and "ANTHROPIC_API_KEY" in error["message"]
    assert (
        seeker("POST", "/interviews/mock", 503, json={"role": "Tester"})["error"]["code"]
        == "ai_not_configured"
    )


def test_user_written_cover_letter(seeker, job_ids):
    letter = seeker(
        "POST",
        "/resumes/cover-letters",
        201,
        json={"job_id": job_ids[0], "content": "Dear team, I would like to apply."},
    )
    assert letter["generator"] == "user" and letter["version"] == 1
    assert len(seeker("GET", f"/resumes/cover-letters?job_id={job_ids[0]}", 200)) == 1
