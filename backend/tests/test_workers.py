import time
from datetime import UTC, datetime, timedelta

import pytest
from celery.contrib.testing.worker import start_worker
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from app.core.db import session_scope
from app.core.redis import distributed_lock
from app.core.security import now
from app.models import (
    AgentApproval,
    AgentRun,
    AutomationSchedule,
    DeadLetterTask,
    Interview,
    Job,
    McpToolAuditLog,
    Notification,
    RunStatus,
)
from app.services import runs
from app.workers import tasks
from app.workers.celery_app import celery_app

DAILY = {
    "name": "Morning search",
    "frequency": "daily",
    "hour": 9,
    "timezone": "Asia/Kolkata",
    "max_applications_per_day": 0,
}


def test_every_scheduled_job_exists():
    for entry in celery_app.conf.beat_schedule.values():
        assert entry["task"] in celery_app.tasks


def test_next_run_follows_local_time():
    schedule = AutomationSchedule(frequency="daily", hour=9, weekday=0, timezone="Asia/Kolkata", enabled=True)
    assert runs.next_occurrence(schedule, datetime(2026, 3, 1, 3, 0, tzinfo=UTC)) == datetime(
        2026, 3, 1, 3, 30, tzinfo=UTC
    )
    assert runs.next_occurrence(schedule, datetime(2026, 3, 1, 3, 30, tzinfo=UTC)) == datetime(
        2026, 3, 2, 3, 30, tzinfo=UTC
    )
    weekly = AutomationSchedule(
        frequency="weekly", hour=9, weekday=0, timezone="America/New_York", enabled=True
    )
    before = runs.next_occurrence(weekly, datetime(2026, 3, 3, tzinfo=UTC))  # clocks change on 8 March
    after = runs.next_occurrence(weekly, before)
    assert (before.weekday(), before.hour, after.hour) == (0, 13, 13) and after - before == timedelta(days=7)
    assert runs.next_occurrence(AutomationSchedule(frequency="manual", enabled=True), now()) is None


def test_due_automation_runs_once(seeker, source, mcp_http):
    schedule = seeker("POST", "/automation", 201, json=DAILY)
    assert schedule["next_run_at"]
    assert tasks.start_due_automations.apply().get() == 0
    with session_scope() as db:
        db.execute(update(AutomationSchedule).values(next_run_at=now() - timedelta(minutes=1)))
    assert tasks.start_due_automations.apply().get() == 1
    assert tasks.start_due_automations.apply().get() == 0
    run = seeker("GET", "/agents/runs", 200)["items"][0]
    assert (run["trigger"], run["status"]) == ("schedule", "completed")
    assert datetime.fromisoformat(seeker("GET", "/automation", 200)[0]["next_run_at"]) > now()


def test_automation_edit_pause_run_delete(seeker, source, mcp_http):
    schedule = seeker("POST", "/automation", 201, json=DAILY)
    paused = seeker("PUT", f"/automation/{schedule['id']}", 200, json=DAILY | {"enabled": False})
    assert paused["next_run_at"] is None
    seeker("POST", f"/automation/{schedule['id']}/run", 202)
    seeker("POST", "/automation", 422, json=DAILY | {"timezone": "Mars/Base"})
    seeker("DELETE", f"/automation/{schedule['id']}", 204)
    assert seeker("GET", "/agents/runs", 200)["total"] == 1  # history stays


def test_expired_approval_ends_the_waiting_run(seeker, job_ids, mcp_http):
    run = seeker(
        "POST", "/agents/runs", 202, json={"workflow": "application", "params": {"job_id": job_ids[0]}}
    )
    with session_scope() as db:
        db.scalar(select(AgentApproval)).expires_at = now() - timedelta(minutes=1)
    assert tasks.expire_approvals.apply().get() == 1
    done = seeker("GET", f"/agents/runs/{run['id']}", 200)
    assert done["status"] == "completed" and done["result"]["outcome"] == "not_approved"


def test_lost_runs_are_picked_up(seeker, source, mcp_http):
    with session_scope() as db:
        run, _ = runs.create_run(db, seeker.id, "job_search", {"prepare_applications": False})
        run_id = run.id
    assert tasks.sweep_runs.apply().get() == 0  # still fresh
    with session_scope() as db:
        db.execute(update(AgentRun).values(updated_at=now() - timedelta(hours=1)))
    assert tasks.sweep_runs.apply().get() == 1
    with session_scope() as db:
        assert db.get(AgentRun, run_id).status == RunStatus.COMPLETED


def test_dead_letter_after_retries(monkeypatch):
    calls = []

    def down(_):
        calls.append(1)
        raise OperationalError("select", {}, Exception("postgresql://careersync:topsecret@db down"))

    monkeypatch.setattr(tasks.jobs, "expire_jobs", down)
    result = tasks.expire_jobs.apply()
    assert result.failed() and len(calls) == 6
    with session_scope() as db:
        letter = db.scalar(select(DeadLetterTask))
        assert (
            letter.task_name == "careersync.expire_jobs"
            and letter.retries == 5
            and "topsecret" not in letter.error
        )


def test_interview_reminder_is_sent_once(seeker):
    with session_scope() as db:
        db.add(
            Interview(
                user_id=seeker.id,
                title="Call",
                starts_at=now() + timedelta(hours=3),
                ends_at=now() + timedelta(hours=4),
            )
        )
    assert tasks.interview_reminders.apply().get() == 1
    assert tasks.interview_reminders.apply().get() == 0


def test_matching_discovery_and_resume_tasks(seeker, source):
    report = tasks.discover_jobs.apply(args=[str(seeker.id), {"keywords": ["python"]}]).get()
    assert report["created"] == 3
    assert tasks.match_jobs.apply(args=[str(seeker.id)]).get() == 3
    with distributed_lock(f"match:{seeker.id}", 30):
        assert tasks.match_jobs.apply(args=[str(seeker.id)]).get() == 0
    assert tasks.generate_resume.apply(args=[str(seeker.id)]).get()


def test_cleanup_keeps_user_data(seeker, source, job_ids):
    with session_scope() as db:
        db.add(
            McpToolAuditLog(
                user_id=seeker.id,
                server="profile",
                tool="x",
                status="ok",
                duration_ms=1,
                created_at=now() - timedelta(days=200),
            )
        )
        db.add(
            Notification(user_id=seeker.id, kind="reminder", title="Old", read_at=now() - timedelta(days=100))
        )
        db.add(
            Notification(user_id=seeker.id, kind="agent", title="Old", read_at=now() - timedelta(days=100))
        )
    assert tasks.delete_old_data.apply().get() == {"refresh_tokens": 0, "mcp_audit": 1, "notifications": 1}
    with session_scope() as db:
        assert db.query(Job).count() == 3


def test_queue_down_is_reported(seeker, source, monkeypatch):
    from app.core.errors import NotConfigured

    def down(*_, **__):
        raise NotConfigured(
            "Background workers are unavailable (Redis is not reachable)", code="queue_unavailable"
        )

    monkeypatch.setattr(runs, "enqueue", down)
    error = seeker("POST", "/agents/runs", 503, json={"workflow": "job_search"})["error"]
    assert error["code"] == "queue_unavailable"
    assert seeker("GET", "/agents/runs", 200)["items"][0]["status"] == "failed"


@pytest.mark.filterwarnings("ignore")
def test_through_a_real_worker(seeker, source, mcp_http, monkeypatch):
    """Not eager: the task goes through the broker to a running Celery worker."""
    monkeypatch.setitem(celery_app.conf, "task_always_eager", False)
    with start_worker(
        celery_app, pool="threads", concurrency=2, perform_ping_check=False, shutdown_timeout=20
    ):
        run = seeker(
            "POST",
            "/agents/runs",
            202,
            json={"workflow": "job_search", "params": {"prepare_applications": False}},
        )
        for _ in range(100):
            status = seeker("GET", f"/agents/runs/{run['id']}", 200)["status"]
            if status in ("completed", "failed"):
                break
            time.sleep(0.2)
        assert status == "completed"
