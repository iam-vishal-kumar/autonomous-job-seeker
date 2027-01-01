"""Whole workflows: API -> Celery task -> LangGraph -> MCP servers over HTTP -> PostgreSQL."""

import json
import time
import uuid

import pytest
from sqlalchemy import select, update

from app import mcp_client
from app.agents import runner, steps
from app.agents.graph import build
from app.core.config import get_settings
from app.core.db import get_engine, session_scope
from app.core.errors import UpstreamError
from app.core.redis import LockNotAcquired, distributed_lock
from app.models import AgentRun, AgentTask, McpToolAuditLog, RunStatus
from app.services import runs

pytestmark = pytest.mark.usefixtures("mcp_http")


def start(user, workflow, expect=202, **params):
    return user("POST", "/agents/runs", expect, json={"workflow": workflow, "params": params})


def detail(user, run_id):
    return user("GET", f"/agents/runs/{run_id}", 200)


def test_job_search_prepares_applications_and_waits_for_approval(seeker, source):
    run = detail(seeker, start(seeker, "job_search", min_match_score=60, max_applications=1)["id"])
    assert run["status"] == "completed", run["error"]
    assert [t["node"] for t in run["tasks"]] == [
        "load_profile", "understand_preferences", "discover_jobs", "match_jobs", "prepare_applications", "report_search"]  # fmt: skip
    assert (
        run["result"]["prepared"] == 1 and run["result"]["relevant"] >= 1 and run["result"]["new_jobs"] == 3
    )

    child = next(r for r in seeker("GET", "/agents/runs", 200)["items"] if r["workflow"] == "application")
    assert (
        child["status"] == "waiting_approval"
        and child["parent_run_id"] == run["id"]
        and child["trigger"] == "agent"
    )
    approval = seeker("GET", "/approvals?status=pending", 200)["items"][0]
    assert approval["run_id"] == child["id"] and approval["payload"]["company"] == "Blue Harbor"

    seeker("POST", f"/approvals/{approval['id']}/approve", 200)
    child = detail(seeker, child["id"])
    assert child["status"] == "completed" and child["result"]["outcome"] == "needs_user"
    assert "No cover letter" in child["result"]["warnings"][-1] or any(
        "No cover letter" in w for w in child["result"]["warnings"]
    )
    app = seeker("GET", f"/applications/{child['result']['application_id']}", 200)
    assert app["submitted_at"] is None  # the portal is unsupported, so nothing is claimed

    calls = seeker("GET", "/mcp/audit?page_size=50", 200)["items"]
    assert {"get_candidate_profile", "search_jobs", "generate_resume", "create_application_draft", "request_application_approval",
            "submit_approved_application"} <= {c["tool"] for c in calls}  # fmt: skip
    assert all(c["status"] == "ok" and c["run_id"] for c in calls)


def test_daily_limit_and_no_repeat_applications(seeker, source):
    start(seeker, "job_search", min_match_score=0, max_applications=2)
    second = detail(seeker, start(seeker, "job_search", min_match_score=0, max_applications=2)["id"])
    assert second["result"]["prepared"] == 0, "the limit counts everything started today"
    third = detail(seeker, start(seeker, "job_search", min_match_score=0, max_applications=25)["id"])
    assert (
        third["result"]["prepared"] == 1 and third["result"]["relevant"] == 1
    )  # only the job not handled yet
    assert seeker("GET", "/applications", 200)["total"] == 3


def test_rejecting_ends_the_run_without_submitting(seeker, job_ids):
    run = start(seeker, "application", job_id=job_ids[0])
    approval = seeker("GET", "/approvals?status=pending", 200)["items"][0]
    seeker("POST", f"/approvals/{approval['id']}/reject", 200)
    done = detail(seeker, run["id"])
    assert done["status"] == "completed" and done["result"]["outcome"] == "not_approved"
    assert "submit_application" not in [t["node"] for t in done["tasks"]]


def test_cancel_while_waiting(seeker, job_ids):
    run = start(seeker, "application", job_id=job_ids[0])
    assert seeker("POST", f"/agents/runs/{run['id']}/cancel", 200)["status"] == "cancelled"
    assert seeker("GET", "/approvals?status=pending", 200)["total"] == 0
    assert runner.execute_run(uuid.UUID(run["id"])) is None
    seeker("POST", f"/agents/runs/{run['id']}/cancel", 409)


def test_missing_profile_gives_a_clear_failure(user, source):
    run = detail(user, start(user, "job_search")["id"])
    assert run["status"] == "failed" and "target role" in run["error"]
    user("PATCH", "/profile", 200, json={"target_roles": ["Python Developer"]})
    user("POST", f"/agents/runs/{run['id']}/retry", 202)
    again = detail(user, run["id"])
    assert again["status"] == "failed"  # the saved state still holds the old profile
    fresh = detail(user, start(user, "job_search")["id"])
    assert fresh["status"] == "completed"


def test_temporary_failure_is_retried_from_the_failed_step(seeker, job_ids, monkeypatch):
    real, failures = mcp_client.call_tool, []

    def flaky(agent, user_id, server, tool, *args, **kwargs):
        if tool == "create_application_draft" and len(failures) < 4:
            failures.append(tool)
            raise UpstreamError("down", code="mcp_unavailable")
        return real(agent, user_id, server, tool, *args, **kwargs)

    monkeypatch.setattr(mcp_client, "call_tool", flaky)
    run = detail(seeker, start(seeker, "application", job_id=job_ids[0])["id"])
    assert run["status"] == "waiting_approval" and run["attempts"] == 2
    nodes = [t["node"] for t in run["tasks"]]
    assert nodes.count("write_resume") == 1, "finished steps are not repeated"
    assert nodes.count("draft_application") == 5
    assert not any("failed" in n["title"] for n in seeker("GET", "/notifications", 200)["items"])


def test_unexpected_error_is_hidden_and_dead_lettered(seeker, job_ids, monkeypatch):
    def broken(*_, **__):
        raise RuntimeError("secret detail postgres://user:hunter2@db")

    monkeypatch.setattr(mcp_client, "call_tool", broken)
    run = detail(seeker, start(seeker, "application", job_id=job_ids[0])["id"])
    assert run["status"] == "failed" and "hunter2" not in json.dumps(run)
    from app.models import DeadLetterTask

    with session_scope() as db:
        letter = db.scalar(select(DeadLetterTask))
        assert letter.task_name == "careersync.run_workflow" and letter.arguments["args"] == [run["id"]]


def test_state_survives_a_dead_worker(seeker, job_ids, monkeypatch):
    """A worker dies after two steps. Another process finds the run and goes on from there."""

    class Killed(BaseException):
        pass

    real = steps.mcp_client.call_tool

    def dies(agent, user_id, server, tool, *args, **kwargs):
        if tool == "create_application_draft":
            raise Killed
        return real(agent, user_id, server, tool, *args, **kwargs)

    with session_scope() as db:
        run, _ = runs.create_run(db, seeker.id, "application", {"job_id": job_ids[0]})
        run_id = run.id
    with monkeypatch.context() as m:
        m.setattr(mcp_client, "call_tool", dies)
        with pytest.raises(Killed):
            runner.execute_run(run_id)
    assert detail(seeker, run_id)["status"] == "running"
    get_engine().dispose()
    assert runner.execute_run(run_id) == RunStatus.WAITING_APPROVAL
    assert [t["node"] for t in detail(seeker, run_id)["tasks"]].count("write_resume") == 1


def test_one_worker_per_run(seeker, job_ids):
    with session_scope() as db:
        run, _ = runs.create_run(db, seeker.id, "application", {"job_id": job_ids[0]})
        run_id = run.id
    with distributed_lock(f"run:{run_id}", 60), pytest.raises(LockNotAcquired):
        runner.execute_run(run_id)


def test_same_run_cannot_be_started_twice(seeker, job_ids):
    start(seeker, "application", job_id=job_ids[0])
    start(seeker, "application", expect=409, job_id=job_ids[0])


def test_step_timeout(seeker, job_ids, monkeypatch):
    monkeypatch.setattr(get_settings(), "agent_node_timeout_seconds", 1)
    monkeypatch.setattr(mcp_client, "call_tool", lambda *a, **k: time.sleep(3))
    run = detail(seeker, start(seeker, "application", job_id=job_ids[0])["id"])
    assert run["status"] == "failed" and "longer than 1 seconds" in run["error"]


def test_graph_always_ends():
    """No cycles, so a run cannot loop."""
    graph = build().get_graph()
    after = {}
    for edge in graph.edges:
        after.setdefault(edge.source, set()).add(edge.target)
    done, path = set(), []

    def visit(node):
        assert node not in path, f"cycle at {node}"
        if node in done:
            return
        path.append(node)
        for following in after.get(node, ()):
            visit(following)
        path.pop()
        done.add(node)

    visit("__start__")
    assert "__end__" in done


def test_ai_workflows_need_a_key(seeker, job_ids):
    for workflow in ("profile_analysis", "career_plan"):
        assert start(seeker, workflow, expect=503)["error"]["code"] == "ai_not_configured"
    start(seeker, "interview_prep", expect=503, job_id=job_ids[0])
    start(seeker, "application", expect=422)
    start(seeker, "application", expect=404, job_id=str(uuid.uuid4()))


def test_follow_up_without_a_mailbox(seeker):
    run = detail(seeker, start(seeker, "email_follow_up")["id"])
    assert run["status"] == "completed" and any("onnect" in w for w in run["result"]["warnings"])


def test_profile_analysis_with_gemini(seeker, gemini):
    run = detail(seeker, start(seeker, "profile_analysis")["id"])
    assert run["status"] == "completed" and run["result"]["review"]["overview"]
    assert run["tasks"][-1]["input_tokens"] == 100 and run["tasks"][-1]["output_tokens"] == 20


def test_application_with_gemini_writes_letter(seeker, job_ids, gemini):
    gemini.answers["letter"] = {
        "letter": "Dear Blue Harbor team, I built REST APIs with FastAPI at Acme Labs.",
        "requirements_referenced": ["FastAPI"],
    }
    start(seeker, "application", job_id=job_ids[0])
    approval = seeker("GET", "/approvals?status=pending", 200)["items"][0]
    assert approval["payload"]["cover_letter"].startswith("Dear Blue Harbor")


def test_career_coach_uses_only_its_own_tools(seeker, job_ids, gemini):
    gemini.script = [
        gemini.interaction([
            {"type": "function_call", "id": "a", "name": "read_authorized_records", "arguments": {"entity": "skill_gaps"}},
            {"type": "function_call", "id": "b", "name": "submit_approved_application", "arguments": {"application_id": str(uuid.uuid4())}},
            {"type": "function_call", "id": "c", "name": "get_candidate_profile", "arguments": {}},
        ], "requires_action"),
        gemini.answer("# Plan\nLearn Kubernetes."),
    ]  # fmt: skip
    run = detail(seeker, start(seeker, "career_plan")["id"])
    assert run["status"] == "completed", run["error"]
    assert run["result"]["plan"].startswith("# Plan")
    offered = {t["name"] for t in gemini.requests[0]["tools"]}
    assert offered == {"get_candidate_profile", "search_jobs", "get_job_details", "read_authorized_records"}
    results = [s for s in gemini.requests[1]["input"] if s["type"] == "function_result"]
    assert results[0]["is_error"] is False and "Kubernetes" in results[0]["result"][0]["text"]
    assert results[1]["is_error"] is True
    assert "Acme Labs" in results[2]["result"][0]["text"] and "Asha" not in results[2]["result"][0]["text"]
    with session_scope() as db:
        assert (
            db.scalar(select(McpToolAuditLog).where(McpToolAuditLog.tool == "submit_approved_application"))
            is None
        )


def test_agent_center_counts_real_work(seeker, source):
    start(seeker, "job_search", prepare_applications=False)
    center = seeker("GET", "/agents", 200)
    assert len(center["agents"]) == 9 and center["ai_configured"] is False
    by_key = {a["key"]: a for a in center["agents"]}
    assert by_key["job_discovery"]["completed"] == 1 and by_key["interview"]["completed"] == 0
    assert len(seeker("GET", "/analytics/activity", 200)) == 5


def test_runs_are_private(seeker, other, job_ids):
    run = start(seeker, "application", job_id=job_ids[0])
    other("GET", f"/agents/runs/{run['id']}", 404)
    other("POST", f"/agents/runs/{run['id']}/cancel", 404)
    with session_scope() as db:
        assert set(db.scalars(select(AgentTask.user_id))) == {seeker.id}
        db.execute(update(AgentRun).values(status=RunStatus.FAILED))
    other("POST", f"/agents/runs/{run['id']}/retry", 404)
