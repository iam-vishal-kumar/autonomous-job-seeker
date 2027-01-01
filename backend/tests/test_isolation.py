"""One user must never see or change another user's data. Foreign ids look like missing ones."""

import pytest

from app.models import Base

SHARED = {"users", "job_sources", "jobs", "mcp_servers", "dead_letter_tasks", "resume_versions"}


@pytest.fixture
def owned(seeker, job_ids, claude):
    """One of everything, owned by `seeker`."""
    version = seeker("POST", "/resumes/generate", 201, json={"use_ai": False})
    app = seeker("POST", "/applications", 201, json={"job_id": job_ids[0]})
    approval = seeker("POST", f"/applications/{app['id']}/request-approval", 201)
    draft = seeker(
        "POST", "/email/drafts", 201, json={"to_address": "hr@example.com", "subject": "Hi", "body": "Hello"}
    )
    interview = seeker("POST", "/interviews", 201, json={
        "title": "Call", "starts_at": "2030-01-01T09:00:00Z", "ends_at": "2030-01-01T10:00:00Z"})  # fmt: skip
    schedule = seeker("POST", "/automation", 201, json={"name": "Daily", "frequency": "daily"})
    mock = seeker("POST", "/interviews/mock", 201, json={"role": "Tester"})
    return {"version": version["id"], "resume": version["resume_id"], "app": app["id"], "approval": approval["id"], "draft": draft["id"],
            "interview": interview["id"], "schedule": schedule["id"], "mock": mock["id"],
            "notification": seeker("GET", "/notifications", 200)["items"][0]["id"],
            "skill": seeker("GET", "/skills", 200)[0]["id"]}  # fmt: skip


def test_other_users_get_not_found(other, owned):
    o = owned
    content = {"content": {"contact": {"name": "Mallory"}}}
    interview = {"title": "Stolen"}
    schedule = {"name": "x", "frequency": "daily"}
    for method, path, body in [
        ("GET", f"/resumes/{o['resume']}", None), ("DELETE", f"/resumes/{o['resume']}", None),
        ("POST", f"/resumes/{o['resume']}/versions", content), ("GET", f"/resumes/versions/{o['version']}", None),
        ("GET", f"/resumes/versions/{o['version']}/export", None), ("GET", f"/resumes/versions/{o['version']}/file", None),
        ("GET", f"/applications/{o['app']}", None), ("PATCH", f"/applications/{o['app']}", {"form_data": {}}),
        ("POST", f"/applications/{o['app']}/status", {"status": "withdrawn"}), ("POST", f"/applications/{o['app']}/notes", {"text": "x"}),
        ("POST", f"/applications/{o['app']}/request-approval", None), ("POST", f"/applications/{o['app']}/confirm-submitted", {}),
        ("POST", f"/approvals/{o['approval']}/approve", None), ("POST", f"/approvals/{o['approval']}/reject", None),
        ("PATCH", f"/email/drafts/{o['draft']}", {"body": "x"}), ("DELETE", f"/email/drafts/{o['draft']}", None),
        ("POST", f"/email/drafts/{o['draft']}/request-approval", None), ("PATCH", f"/interviews/{o['interview']}", interview),
        ("DELETE", f"/interviews/{o['interview']}", None), ("PUT", f"/automation/{o['schedule']}", schedule),
        ("DELETE", f"/automation/{o['schedule']}", None), ("POST", f"/automation/{o['schedule']}/run", None),
        ("GET", f"/interviews/mock/{o['mock']}", None), ("PUT", f"/skills/{o['skill']}", {"name": "Hacking"}),
        ("DELETE", f"/skills/{o['skill']}", None),
    ]:  # fmt: skip
        other(method, path, 404, **({"json": body} if body is not None else {}))
    assert other("POST", f"/notifications/{o['notification']}/read", 200)["updated"] == 0


def test_lists_only_show_own_rows(other, owned):
    for path in (
        "/resumes",
        "/skills",
        "/experience",
        "/education",
        "/email/drafts",
        "/interviews",
        "/automation",
        "/interviews/mock",
    ):
        assert other("GET", path, 200) == [], path
    for path in (
        "/applications",
        "/approvals",
        "/notifications",
        "/agents/runs",
        "/mcp/audit",
        "/email/messages",
    ):
        assert other("GET", path, 200)["total"] == 0, path
    summary = other("GET", "/analytics/summary", 200)
    assert (
        summary["applications_submitted"] == summary["pending_approvals"] == summary["relevant_matches"] == 0
    )


def test_cannot_attach_someone_elses_documents(other, owned, job_ids):
    other.fill_profile()
    other("POST", "/applications", 404, json={"job_id": job_ids[0], "resume_version_id": owned["version"]})
    other(
        "POST",
        "/email/drafts",
        404,
        json={"to_address": "", "subject": "a", "body": "b", "application_id": owned["app"]},
    )


def test_every_route_needs_a_sign_in(client):
    public = {
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/refresh",
        "/api/health",
        "/api/ready",
    }
    for path, methods in client.app.openapi()["paths"].items():
        for method in methods:
            if path not in public:
                url = path.replace("{", "").replace("}", "")
                assert client.request(method, url).status_code == 401, f"{method} {path}"


def test_every_personal_table_has_an_owner():
    for table in Base.metadata.sorted_tables:
        if table.name not in SHARED:
            assert "user_id" in table.columns, table.name
