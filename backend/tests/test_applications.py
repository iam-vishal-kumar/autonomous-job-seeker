import threading
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.core.security import now
from app.integrations import submission
from app.models import AgentApproval, Application, Job
from app.services import applications


@pytest.fixture
def draft(seeker, job_ids):
    seeker("POST", "/resumes/generate", 201, json={"job_id": job_ids[0]})
    return seeker("POST", "/applications", 201, json={"job_id": job_ids[0]})


def test_draft_is_prefilled_and_unique(seeker, draft, job_ids):
    assert (
        draft["status"] == "draft" and draft["form_data"]["email"] == seeker.email and draft["resume_label"]
    )
    again = seeker("POST", "/applications", 201, json={"job_id": job_ids[0]})
    assert again["id"] == draft["id"] and seeker("GET", "/applications", 200)["total"] == 1


def test_cannot_ask_for_approval_without_a_resume(seeker, job_ids):
    app = seeker("POST", "/applications", 201, json={"job_id": job_ids[1]})
    ready = seeker("GET", f"/applications/{app['id']}/readiness", 200)
    assert not ready["ready"] and "No resume is attached" in ready["problems"]
    seeker("POST", f"/applications/{app['id']}/request-approval", 422)


def test_approval_shows_everything_then_hands_over_unsupported_portals(seeker, draft):
    approval = seeker("POST", f"/applications/{draft['id']}/request-approval", 201)
    shown = approval["payload"]
    assert shown["company"] == "Blue Harbor" and shown["submission_url"] == draft["apply_url"]
    assert shown["fields"]["email"] == seeker.email and shown["resume"]["version"] == 1
    seeker("POST", f"/applications/{draft['id']}/request-approval", 409)
    seeker("PATCH", f"/applications/{draft['id']}", 409, json={"form_data": {"full_name": "New"}})
    seeker("POST", f"/approvals/{approval['id']}/approve", 200)
    after = seeker("GET", f"/applications/{draft['id']}", 200)
    assert after["submitted_at"] is None and after["status"] == "draft"  # never claimed as submitted
    assert any("Submit your application" in n["title"] for n in seeker("GET", "/notifications", 200)["items"])
    seeker("POST", f"/approvals/{approval['id']}/approve", 409)

    done = seeker("POST", f"/applications/{draft['id']}/confirm-submitted", 200, json={"reference": "REF-1"})
    assert done["status"] == "applied" and done["confirmed_by"] == "user"
    seeker("POST", f"/applications/{draft['id']}/confirm-submitted", 409, json={})
    assert len(seeker("GET", "/notifications/reminders", 200)) == 1


def test_reject_and_expiry(seeker, draft):
    approval = seeker("POST", f"/applications/{draft['id']}/request-approval", 201)
    seeker("POST", f"/approvals/{approval['id']}/reject", 200, json={"note": "Not now"})
    assert seeker("GET", f"/applications/{draft['id']}", 200)["status"] == "draft"
    second = seeker("POST", f"/applications/{draft['id']}/request-approval", 201)
    with session_scope() as db:
        db.scalar(select(AgentApproval).where(AgentApproval.status == "pending")).expires_at = (
            now() - timedelta(hours=1)
        )
    error = seeker("POST", f"/approvals/{second['id']}/approve", 409)["error"]
    assert "expired" in error["message"]
    assert seeker("GET", "/approvals?status=pending", 200)["total"] == 0


def test_only_the_user_or_a_provider_can_mark_it_applied(seeker, draft):
    for status in ("applied", "interview", "offer", "pending_approval"):
        seeker("POST", f"/applications/{draft['id']}/status", 409, json={"status": status})


def test_tracking_after_submission(seeker, draft):
    path = f"/applications/{draft['id']}"
    seeker("POST", f"{path}/confirm-submitted", 200, json={})
    seeker("POST", f"{path}/status", 200, json={"status": "interview", "note": "Call on Monday"})
    seeker("POST", f"{path}/status", 409, json={"status": "draft"})
    seeker("POST", f"{path}/notes", 201, json={"text": "Spoke to Meera"})
    detail = seeker(
        "POST", f"{path}/reminders", 201, json={"title": "Send thanks", "due_at": "2030-01-01T09:00:00Z"}
    )
    assert detail["status"] == "interview"
    kinds = [e["kind"] for e in detail["events"]]
    assert "note" in kinds and "reminder" in kinds
    moves = [e["to_status"] for e in detail["events"] if e["to_status"]]
    assert moves.index("applied") != moves.index("interview")
    assert seeker("GET", "/applications?status=interview&q=blue", 200)["total"] == 1
    assert seeker("GET", "/applications?status=offer", 200)["total"] == 0
    summary = seeker("GET", "/analytics/summary", 200)
    assert summary["applications_submitted"] == 1
    charts = seeker("GET", "/analytics/charts?days=7", 200)
    assert (
        sum(d["count"] for d in charts["applications_over_time"]) == 1
        and len(charts["applications_over_time"]) == 7
    )


# --- a provider that accepts applications (Greenhouse, with the employer's key) ------------------


@pytest.fixture
def greenhouse(seeker, draft, monkeypatch):
    """The same draft, for a Greenhouse board we hold a key for. `reply` decides what Greenhouse answers."""
    monkeypatch.setattr(get_settings(), "greenhouse_submit_keys", {"blueharbor": "board-key"})
    with session_scope() as db:
        job = db.get(Job, seeker_job(draft))
        job.source.key = "greenhouse"
        job.external_id = "blueharbor:42"
        job.company_info = {"board_token": "blueharbor"}

    class Greenhouse:
        posts, reply = [], httpx.Response(200, json={"success": "Candidate saved successfully"})
        questions = [
            {
                "required": True,
                "label": "Notice period?",
                "fields": [{"name": "question_1", "type": "input_text", "values": []}],
            }
        ]

        def __call__(self, request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, json={"questions": self.questions})
            self.posts.append(request)
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply

    fake = Greenhouse()
    real = httpx.Client
    monkeypatch.setattr(submission.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(fake)))
    fake.app = seeker("POST", "/applications", 201, json={"job_id": draft["job_id"]})
    return fake


def seeker_job(draft):
    import uuid

    return uuid.UUID(draft["job_id"])


def approve(seeker, app_id):
    seeker(
        "PATCH", f"/applications/{app_id}", 200, json={"form_data": {"answers": {"question_1": "30 days"}}}
    )
    approval = seeker("POST", f"/applications/{app_id}/request-approval", 201)
    return seeker("POST", f"/approvals/{approval['id']}/approve", 200)


def test_provider_submission(seeker, greenhouse):
    app_id = greenhouse.app["id"]
    assert greenhouse.app["submission_method"] == "greenhouse_api"
    ready = seeker("GET", f"/applications/{app_id}/readiness", 200)
    assert ready["questions"][0]["label"] == "Notice period?" and not ready["ready"]
    approve(seeker, app_id)
    app = seeker("GET", f"/applications/{app_id}", 200)
    assert app["status"] == "applied" and app["confirmed_by"] == "provider" and app["submission_reference"]
    sent = greenhouse.posts[0]
    assert sent.url.path.endswith("/blueharbor/jobs/42") and sent.headers["authorization"].startswith(
        "Basic "
    )
    body = sent.read()
    assert b"30 days" in body and b"%PDF" in body
    with session_scope() as db:  # asking again never sends again
        assert (
            applications.submit_approved(db, seeker.id, seeker_app(app_id))["outcome"] == "already_submitted"
        )
    assert len(greenhouse.posts) == 1


def seeker_app(app_id):
    import uuid

    return uuid.UUID(app_id)


@pytest.mark.parametrize("reply", [
    httpx.Response(422, text="Bad phone"), httpx.Response(200, json={"error": "Closed"}), httpx.Response(500), httpx.ReadTimeout("slow"),
])  # fmt: skip
def test_failed_submission_is_never_marked_applied(seeker, greenhouse, reply):
    greenhouse.reply = reply
    approve(seeker, greenhouse.app["id"])
    app = seeker("GET", f"/applications/{greenhouse.app['id']}", 200)
    assert app["status"] == "draft" and app["submitted_at"] is None
    assert any("did not go through" in n["title"] for n in seeker("GET", "/notifications", 200)["items"])
    assert len(greenhouse.posts) == 1  # no automatic second attempt


def test_a_change_after_approval_voids_it(seeker, greenhouse, monkeypatch):
    app_id = greenhouse.app["id"]
    monkeypatch.setattr("app.api.v1.applications.enqueue", lambda *a: None)  # hold the worker back
    approve(seeker, app_id)
    with session_scope() as db:
        app = db.get(Application, seeker_app(app_id))
        app.form_data = {**app.form_data, "email": "changed@example.com"}
    with pytest.raises(applications.Conflict, match="changed after you approved"), session_scope() as db:
        applications.submit_approved(db, seeker.id, seeker_app(app_id))
    assert greenhouse.posts == []


def test_simultaneous_submissions_send_once(seeker, greenhouse, monkeypatch):
    app_id = greenhouse.app["id"]
    monkeypatch.setattr("app.api.v1.applications.enqueue", lambda *a: None)
    approve(seeker, app_id)
    results = []

    def submit():
        try:
            with session_scope() as db:
                results.append(applications.submit_approved(db, seeker.id, seeker_app(app_id))["outcome"])
        except applications.Conflict as exc:
            results.append(exc.code)

    threads = [threading.Thread(target=submit) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(greenhouse.posts) == 1 and results.count("submitted") == 1 and len(results) == 5
