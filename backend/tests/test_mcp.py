import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import select

from app import mcp_client
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.errors import Forbidden, UpstreamError
from app.core.security import create_mcp_token
from app.mcp_client import McpToolError, _connect, _result, call_tool, discover
from app.mcp_servers.catalog import AGENT_TOOLS, SERVERS, scope_for, scopes_of
from app.models import McpServerRecord, McpToolAuditLog, Skill, User

LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


def raw(user_id, server, tool, arguments=None, scopes=None, token=None):
    """Call a tool the way an outside client would, with any token."""
    token = token or create_mcp_token(user_id, server, scopes if scopes is not None else scopes_of(server))

    async def go():
        async with _connect(server, token) as client:
            return await client.call_tool(tool, arguments or {})

    return _result(tool, asyncio.run(go()))


@pytest.mark.parametrize("server", SERVERS)
def test_every_server_lists_documented_tools(user, mcp_http, server):
    tools = {t["name"]: t for t in discover(user.id, server)}
    assert set(tools) == set(SERVERS[server]["tools"])
    for tool in tools.values():
        assert (
            len(tool["description"]) > 30
            and tool["input_schema"]["type"] == "object"
            and tool["output_schema"]
        )
        assert not {"user_id", "user", "db"} & set(tool["input_schema"].get("properties", {}))


def test_http_needs_a_token_for_that_server(user, mcp_http):
    def status(token):
        headers = {
            "Accept": "application/json, text/event-stream",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        }
        return httpx.post(f"{mcp_http}/profile/mcp", json=LIST, headers=headers).status_code

    assert status(None) == status("nonsense") == 401
    assert status(create_mcp_token(user.id, "resume", scopes_of("resume"))) == 401
    assert status(user.http.headers["Authorization"].split()[1]) == 401  # an API session is not an MCP token
    assert status(create_mcp_token(user.id, "profile", scopes_of("profile"), minutes=-1)) == 401
    assert httpx.get(f"{mcp_http}/health").json()["servers"] == list(SERVERS)


def test_http_refuses_foreign_hosts(user, mcp_http):
    token = create_mcp_token(user.id, "profile", scopes_of("profile"))
    headers = {
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {token}",
        "Host": "evil.example",
    }
    assert httpx.post(f"{mcp_http}/profile/mcp", json=LIST, headers=headers).status_code in (400, 403, 421)


def test_scope_is_enforced_and_audited(user, mcp_http):
    with pytest.raises(McpToolError, match="does not allow"):
        raw(user.id, "profile", "update_candidate_profile", {"changes": {"headline": "x"}}, {"profile:read"})
    with session_scope() as db:
        entry = db.scalar(select(McpToolAuditLog))
        assert (entry.status, entry.tool, entry.user_id) == ("denied", "update_candidate_profile", user.id)


def test_agents_get_only_their_tools(user):
    with pytest.raises(Forbidden):
        call_tool(
            "cover_letter",
            user.id,
            "application",
            "submit_approved_application",
            {"application_id": str(uuid.uuid4())},
        )
    for agent, tools in AGENT_TOOLS.items():
        for server, tool in tools:
            assert scope_for(server, tool), agent
    assert not [a for a, tools in AGENT_TOOLS.items() if ("email", "send_approved_email") in tools]


def test_no_tool_can_approve(user):
    names = {name for info in SERVERS.values() for name in info["tools"]}
    assert not {n for n in names if n.startswith(("approve", "decide", "reject"))}


def test_submitting_without_approval_is_refused(seeker, job_ids, mcp_http):
    seeker("POST", "/resumes/generate", 201, json={"job_id": job_ids[0]})
    app = raw(seeker.id, "application", "create_application_draft", {"job_id": job_ids[0]})
    with pytest.raises(McpToolError) as error:
        raw(seeker.id, "application", "submit_approved_application", {"application_id": app["id"]})
    assert error.value.code == "approval_required"
    raw(seeker.id, "application", "request_application_approval", {"application_id": app["id"]})
    with pytest.raises(McpToolError):  # asking is not the same as being allowed
        raw(seeker.id, "application", "submit_approved_application", {"application_id": app["id"]})
    with pytest.raises(McpToolError):  # a tool cannot claim it was submitted
        raw(
            seeker.id,
            "application",
            "update_application_status",
            {"application_id": app["id"], "status": "applied"},
        )
    with pytest.raises(McpToolError) as error:
        raw(seeker.id, "email", "send_approved_email", {"draft_id": str(uuid.uuid4())})
    assert error.value.code == "not_found"


def test_tools_only_see_the_token_owner(seeker, other, job_ids, mcp_http):
    version = raw(seeker.id, "resume", "generate_resume")
    app = raw(seeker.id, "application", "create_application_draft", {"job_id": job_ids[0]})
    for server, tool, arguments in [
        ("resume", "get_resume", {"version_id": version["version_id"]}),
        ("resume", "export_resume", {"version_id": version["version_id"]}),
        ("application", "get_application", {"application_id": app["id"]}),
        ("application", "request_application_approval", {"application_id": app["id"]}),
    ]:
        with pytest.raises(McpToolError) as error:
            raw(other.id, server, tool, arguments)
        assert error.value.code == "not_found"
    assert raw(other.id, "database", "read_authorized_records", {"entity": "skills"})["total"] == 0


def test_database_server_is_limited(seeker, other, mcp_http):
    def call(tool, **arguments):
        return raw(seeker.id, "database", tool, arguments)

    skills = call("read_authorized_records", entity="skills", limit=2)
    assert skills["total"] == 5 and len(skills["records"]) == 2 and "user_id" not in skills["records"][0]
    for entity in ("users", "refresh_tokens", "oauth_connections", "skills; DROP TABLE users"):
        with pytest.raises(McpToolError):
            call("read_authorized_records", entity=entity)
    with pytest.raises(McpToolError):  # job matches and applications cannot be written here
        call("create_authorized_records", entity="applications", records=[{"status": "applied"}])
    with pytest.raises(McpToolError):
        call(
            "create_authorized_records", entity="skills", records=[{"name": "Rust", "user_id": str(other.id)}]
        )
    with pytest.raises(McpToolError):  # one bad record: none is saved
        call("create_authorized_records", entity="skills", records=[{"name": "Rust"}, {"nope": 1}])
    added = call("create_authorized_records", entity="skills", records=[{"name": "Rust"}])["records"][0]
    changed = call(
        "update_authorized_records",
        entity="skills",
        updates=[{"id": added["id"], "changes": {"proficiency": "expert"}}],
    )
    assert changed["records"][0]["proficiency"] == "expert" and changed["records"][0]["name"] == "Rust"
    with session_scope() as db:
        assert set(db.scalars(select(Skill.user_id))) == {seeker.id}


def test_other_tools_work(seeker, job_ids, mcp_http):
    found = raw(seeker.id, "job-search", "search_jobs", {"query": "python", "limit": 1})
    assert found["total"] == 2 and found["has_more"] is True
    assert raw(seeker.id, "job-search", "get_job_details", {"job_id": job_ids[0]})["requirements"]
    assert raw(seeker.id, "job-search", "save_job", {"job_id": job_ids[0]})["newly_saved"] is True
    assert raw(seeker.id, "job-search", "get_saved_jobs")["total"] == 1
    assert raw(seeker.id, "profile", "get_candidate_experience")["years_of_experience"] > 2
    assert len(raw(seeker.id, "profile", "get_candidate_skills")["skills"]) == 5
    assert (
        raw(seeker.id, "profile", "update_candidate_profile", {"changes": {"headline": "New"}})["headline"]
        == "New"
    )
    version = raw(seeker.id, "resume", "generate_resume")
    edited = raw(
        seeker.id,
        "resume",
        "update_resume",
        {"resume_id": version["resume_id"], "content": version["content"] | {"headline": "Edited"}},
    )
    assert (
        edited["version"] == 2 and raw(seeker.id, "resume", "get_resume")["content"]["headline"] == "Edited"
    )
    exported = raw(
        seeker.id, "resume", "export_resume", {"version_id": edited["version_id"], "format": "docx"}
    )
    assert exported["size_bytes"] > 1000 and exported["file_name"].endswith(".docx")
    draft = raw(seeker.id, "email", "draft_email", {"to": "hr@example.com", "subject": "Hello", "body": "Hi"})
    assert draft["status"] == "draft"
    event = raw(seeker.id, "calendar", "create_interview_event", {
        "title": "Call", "starts_at": "2030-01-01T09:00:00Z", "ends_at": "2030-01-01T09:30:00Z"})  # fmt: skip
    assert event["calendar_synced_at"] is None
    assert len(raw(seeker.id, "calendar", "list_interview_events")["interviews"]) == 1
    with pytest.raises(McpToolError) as error:
        raw(
            seeker.id,
            "calendar",
            "get_calendar_availability",
            {"start": "2030-01-01T09:00:00Z", "end": "2030-01-02T09:00:00Z"},
        )
    assert error.value.code == "account_not_connected"


def test_long_arguments_are_shortened_in_the_audit_log(seeker, mcp_http):
    raw(
        seeker.id,
        "email",
        "draft_email",
        {"to": "hr@example.com", "subject": "Hello", "body": "private " * 200},
    )
    entry = seeker("GET", "/mcp/audit", 200)["items"][0]
    assert len(entry["arguments"]["body"]) < 130 and entry["duration_ms"] >= 0


def test_disabled_server_and_user(user, other, mcp_http):
    with session_scope() as db:
        db.add(McpServerRecord(key="profile", name="Profile", description="x", enabled=False))
    with pytest.raises(McpToolError, match="disabled"):
        raw(user.id, "profile", "get_candidate_skills")
    with session_scope() as db:
        db.get(User, other.id).is_active = False
    with pytest.raises(McpToolError, match="not active"):
        raw(other.id, "database", "read_authorized_records", {"entity": "skills"})


def test_status_page_and_own_tokens(user, mcp_http):
    assert [s["last_status"] for s in user("GET", "/mcp/servers", 200)] == [None] * 7
    checked = user("POST", "/mcp/servers/calendar/check", 200)
    assert checked["last_status"] == "ok" and checked["tools"][0]["input_schema"]
    token = user("POST", "/mcp/tokens", 201, json={"server": "profile", "scopes": ["profile:read"]})
    assert raw(user.id, "profile", "get_candidate_skills", token=token["token"]) == {"skills": []}
    user("POST", "/mcp/tokens", 422, json={"server": "profile", "scopes": ["application:submit"]})
    user("POST", "/mcp/tokens", 404, json={"server": "nope", "scopes": ["x"]})


def test_unreachable_server(user, monkeypatch):
    monkeypatch.setattr(get_settings(), "mcp_http_base_url", "http://127.0.0.1:1")
    with pytest.raises(UpstreamError) as error:
        discover(user.id, "profile")
    assert error.value.code == "mcp_unavailable"
    assert user("POST", "/mcp/servers/profile/check", 200)["last_status"] == "error"


def test_stdio_transport(seeker, monkeypatch):
    """The same server as its own process, speaking over stdin and stdout."""
    monkeypatch.setattr(get_settings(), "mcp_transport", "stdio")
    result = mcp_client.call_tool("profile_intelligence", seeker.id, "profile", "get_candidate_profile")
    assert result["full_name"] == "Asha Verma" and len(result["skills"]) == 5
