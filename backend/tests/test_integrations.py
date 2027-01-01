"""Google and Microsoft, answered by a local stand-in. Checks our requests and our handling of answers."""

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.core.security import encrypt, now
from app.integrations import mail_calendar, oauth
from app.models import EmailDraft, OAuthConnection


class Provider:
    """Answers by 'METHOD path-ending'. Records every request."""

    def __init__(self):
        self.requests, self.routes = [], {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        for route, reply in self.routes.items():
            method, ending = route.split(" ")
            if request.method == method and request.url.path.endswith(ending):
                return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)
        return httpx.Response(404, json={"error": f"no route for {request.method} {request.url.path}"})


@pytest.fixture
def provider(monkeypatch):
    fake, real = Provider(), httpx.Client
    settings = get_settings()
    for name in ("google", "microsoft"):
        monkeypatch.setattr(settings, f"{name}_client_id", "test-id")
        monkeypatch.setattr(settings, f"{name}_client_secret", "test-secret")
    for module in (oauth, mail_calendar):
        monkeypatch.setattr(
            module.httpx,
            "Client",
            lambda **k: real(transport=httpx.MockTransport(fake), base_url=k.get("base_url", "")),
        )
    return fake


def connect(user, key="google", minutes=60):
    with session_scope() as db:
        db.add(OAuthConnection(user_id=user.id, provider=key, account_email="me@example.com", scopes=[], status="connected",
                               access_token_encrypted=encrypt("access-1"), refresh_token_encrypted=encrypt("refresh-1"),
                               expires_at=now() + timedelta(minutes=minutes)))  # fmt: skip


def test_unconfigured_integration_explains_setup(user):
    google = user("GET", "/integrations", 200)[0]
    assert not google["configured"] and "GOOGLE_CLIENT_ID" in google["setup"] and google["connected"] is False
    assert user("POST", "/integrations/google/connect", 503)["error"]["code"] == "oauth_not_configured"
    assert user("POST", "/email/sync", 409)["error"]["code"] == "account_not_connected"


def test_oauth_sign_in(user, other, provider):
    url = user("POST", "/integrations/google/connect", 200)["url"]
    query = parse_qs(urlsplit(url).query)
    assert query["code_challenge_method"] == ["S256"] and query["redirect_uri"] == [
        "http://localhost:3000/api/v1/integrations/google/callback"
    ]
    provider.routes = {"POST /token": {"access_token": "a-token", "refresh_token": "r-token", "expires_in": 3600, "scope": "email"},
                       "GET /userinfo": {"email": "me@example.com"}}  # fmt: skip
    callback = f"/api/v1/integrations/google/callback?state={query['state'][0]}&code=abc"
    done = user.http.get(callback, follow_redirects=False)
    assert done.status_code == 303 and "connected=1" in done.headers["location"]
    sent = parse_qs(provider.requests[0].content.decode())
    assert sent["code_verifier"] and sent["client_secret"] == ["test-secret"]
    assert user("GET", "/integrations", 200)[0]["account_email"] == "me@example.com"
    with session_scope() as db:
        stored = db.scalar(select(OAuthConnection))
        assert (
            "a-token" not in stored.access_token_encrypted and "r-token" not in stored.refresh_token_encrypted
        )
    assert (
        "error=" in user.http.get(callback, follow_redirects=False).headers["location"]
    )  # the state works once
    # Someone else's browser cannot finish a sign-in it did not start.
    state = parse_qs(urlsplit(user("POST", "/integrations/google/connect", 200)["url"]).query)["state"][0]
    stolen = other.http.get(
        f"/api/v1/integrations/google/callback?state={state}&code=abc", follow_redirects=False
    )
    assert "different" in stolen.headers["location"]
    user("DELETE", "/integrations/google", 204)
    assert user("GET", "/integrations", 200)[0]["connected"] is False


def test_gmail_sync_sorts_and_links_mail(seeker, provider, job_ids):
    connect(seeker)
    seeker("POST", f"/jobs/{job_ids[0]}/save", 200)
    provider.routes = {
        "GET /messages": {"messages": [{"id": "m1"}]},
        "GET /messages/m1": {"id": "m1", "snippet": "We would like to schedule an interview for Python Developer", "internalDate": "1790000000000",
                             "payload": {"headers": [{"name": "From", "value": "Blue Harbor <hr@blueharbor.com>"}, {"name": "Subject", "value": "Interview invitation"}]}},
    }  # fmt: skip
    assert seeker("POST", "/email/sync", 200)["added"] == 1
    assert seeker("POST", "/email/sync", 200)["added"] == 0
    mail = seeker("GET", "/email/messages?category=interview", 200)["items"][0]
    assert mail["subject"] == "Interview invitation" and mail["application_id"]
    assert provider.requests[0].headers["authorization"] == "Bearer access-1"


def draft_for(user):
    return user(
        "POST",
        "/email/drafts",
        201,
        json={"to_address": "hr@example.com", "subject": "Hello", "body": "Hi there"},
    )


def approve(user, draft_id):
    approval = user("POST", f"/email/drafts/{draft_id}/request-approval", 201)
    assert approval["payload"]["to"] == "hr@example.com" or "hr@example.com" in json.dumps(
        approval["payload"]
    )
    user("POST", f"/approvals/{approval['id']}/approve", 200)


def test_email_is_sent_only_after_approval(seeker, provider):
    connect(seeker)
    provider.routes = {"POST /messages/send": {"id": "sent-1"}}
    draft = draft_for(seeker)
    assert provider.requests == []
    approve(seeker, draft["id"])
    sent = seeker("GET", "/email/drafts", 200)[0]
    assert (
        sent["status"] == "sent" and sent["provider_message_id"] == "sent-1" and len(provider.requests) == 1
    )
    seeker("PATCH", f"/email/drafts/{draft['id']}", 409, json={"body": "changed"})


@pytest.mark.parametrize("reply", [httpx.Response(500), httpx.Response(403, json={"error": "no"})])
def test_failed_send_is_not_claimed_as_sent(seeker, provider, reply):
    connect(seeker)
    provider.routes = {"POST /messages/send": reply}
    approve(seeker, draft_for(seeker)["id"])
    with session_scope() as db:
        draft = db.scalar(select(EmailDraft))
        assert draft.status != "sent" and draft.sent_at is None
    assert len(provider.requests) == 1


def test_expired_token_is_refreshed_or_reported(seeker, provider):
    connect(seeker, minutes=-5)
    provider.routes = {"POST /token": {"access_token": "access-2", "expires_in": 3600}, "GET /messages": {}}
    seeker("POST", "/email/sync", 200)
    assert provider.requests[-1].headers["authorization"] == "Bearer access-2"
    with session_scope() as db:
        db.scalar(select(OAuthConnection)).expires_at = now()
    provider.routes = {"POST /token": httpx.Response(400, json={"error": "invalid_grant"})}
    assert seeker("POST", "/email/sync", 409)["error"]["code"] == "account_not_connected"
    assert seeker("GET", "/integrations", 200)[0]["status"] == "expired"


INTERVIEW = {
    "title": "Technical round",
    "starts_at": "2030-01-01T09:00:00Z",
    "ends_at": "2030-01-01T10:00:00Z",
}


@pytest.mark.parametrize(("key", "routes"), [
    ("google", {"POST /events": {"id": "e1"}, "PATCH /e1": {"id": "e1"}, "PUT /e1": {"id": "e1"}, "DELETE /e1": httpx.Response(204)}),
    ("microsoft", {"POST /events": httpx.Response(201, json={"id": "e1"}), "PATCH /e1": {"id": "e1"}, "DELETE /e1": httpx.Response(204)}),
])  # fmt: skip
def test_calendar_sync(seeker, provider, key, routes):
    connect(seeker, key)
    interview = seeker("POST", "/interviews", 201, json=INTERVIEW)
    assert interview["calendar_synced_at"] is None
    provider.routes = {"POST /events": httpx.Response(500)}
    seeker("POST", f"/interviews/{interview['id']}/calendar", 502)
    assert (
        seeker("GET", "/interviews", 200)[0]["calendar_synced_at"] is None
    )  # not claimed without confirmation
    provider.routes = routes
    synced = seeker("POST", f"/interviews/{interview['id']}/calendar", 200)
    assert synced["calendar_provider"] == key and synced["calendar_synced_at"]
    seeker("DELETE", f"/interviews/{interview['id']}", 204)
    assert provider.requests[-1].method == "DELETE"


def test_interview_validation(seeker):
    seeker("POST", "/interviews", 422, json=INTERVIEW | {"ends_at": INTERVIEW["starts_at"]})
    interview = seeker("POST", "/interviews", 201, json=INTERVIEW)
    seeker("PATCH", f"/interviews/{interview['id']}", 422, json={"ends_at": "2029-01-01T00:00:00Z"})
    assert (
        seeker("PATCH", f"/interviews/{interview['id']}", 200, json={"status": "completed"})["status"]
        == "completed"
    )


def test_microsoft_mail(seeker, provider):
    received = (datetime.now(UTC) - timedelta(days=2)).isoformat()  # older mail is skipped
    connect(seeker, "microsoft")
    provider.routes = {
        "GET /messages": {"value": [{"id": "x1", "subject": "Unfortunately", "bodyPreview": "we will not move forward with your application",
                                     "from": {"emailAddress": {"name": "HR", "address": "hr@example.com"}}, "receivedDateTime": received}]},
    }  # fmt: skip
    assert seeker("POST", "/email/sync", 200)["checked"] == 1
    assert seeker("GET", "/email/messages", 200)["items"][0]["category"] == "rejection"
