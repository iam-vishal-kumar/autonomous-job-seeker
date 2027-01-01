"""Runs the graph for one AgentRun, with state saved in PostgreSQL after every step."""

import logging
import uuid
from contextlib import contextmanager

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from sqlalchemy import select

from app.agents.base import RunCancelled, is_transient, public_error
from app.agents.graph import build
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.errors import AppError
from app.core.redis import distributed_lock
from app.core.security import now
from app.models import AgentApproval, AgentRun, ApprovalStatus, RunStatus
from app.services.notifications import notify

log = logging.getLogger(__name__)
LOCK_SECONDS = 3600  # longer than the worker's hard time limit, so a lock always outlives its task
MAX_STEPS = 25


class RunFailed(Exception):
    """A step failed. With `retry` the run is queued again and continues from that step; otherwise it is over."""

    def __init__(self, message: str, retry: bool, expected: bool):
        super().__init__(message)
        self.retry, self.expected = retry, expected


def setup_checkpoints() -> None:
    """Create LangGraph's tables. Safe to repeat and to run from several processes."""
    with psycopg.connect(get_settings().psycopg_dsn, autocommit=True, row_factory=dict_row) as conn:
        conn.execute("SELECT pg_advisory_lock(727274)")
        try:
            PostgresSaver(conn).setup()
        finally:
            conn.execute("SELECT pg_advisory_unlock(727274)")


@contextmanager
def _graph():
    options = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}
    with psycopg.connect(get_settings().psycopg_dsn, **options) as conn:
        yield build(PostgresSaver(conn))


def _claim(run_id: uuid.UUID) -> tuple[dict, int] | None:
    """Mark the run as running. Returns its first state and attempt number, or None when there is nothing to do."""
    with session_scope() as db:
        run = db.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
        if run is None or run.status in (RunStatus.COMPLETED, RunStatus.CANCELLED, RunStatus.FAILED):
            return None
        if run.status == RunStatus.WAITING_APPROVAL:
            open_request = select(AgentApproval.id).where(
                AgentApproval.run_id == run_id, AgentApproval.status == ApprovalStatus.PENDING)  # fmt: skip
            if db.scalar(open_request.limit(1)):
                return None
        else:
            # QUEUED, or RUNNING when a worker died: we hold the lock, so nobody else is on it.
            run.attempts += 1
        run.status, run.started_at = RunStatus.RUNNING, run.started_at or now()
        first = {
            "run_id": str(run.id),
            "user_id": str(run.user_id),
            "workflow": run.workflow,
            "params": run.params,
            "warnings": [],
        }
        return first, run.attempts


def _close(run_id: uuid.UUID, status: RunStatus, **values) -> None:
    with session_scope() as db:
        run = db.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
        if run is None or run.status == RunStatus.CANCELLED:
            return
        run.status = status
        if status in (RunStatus.COMPLETED, RunStatus.FAILED):
            run.finished_at, run.current_node = (
                now(),
                run.current_node if status == RunStatus.FAILED else None,
            )
        for name, value in values.items():
            setattr(run, name, value)
        if status == RunStatus.FAILED:
            notify(db, run.user_id, "agent", "An agent run failed", body=values.get("error"), link=f"/agents?run={run.id}",
                   dedupe_key=f"failed:{run.id}:{run.attempts}")  # fmt: skip


def execute_run(run_id: uuid.UUID) -> str | None:
    """Start or continue a run. Returns its new status, or None if there was nothing to do.

    Raises LockNotAcquired when another worker has it, and RunFailed when a step failed for good.
    """
    with distributed_lock(f"run:{run_id}", LOCK_SECONDS):
        claimed = _claim(run_id)
        if claimed is None:
            return None
        first, attempts = claimed
        config = {"configurable": {"thread_id": str(run_id)}, "recursion_limit": MAX_STEPS}
        try:
            with _graph() as graph:
                saved = graph.get_state(config)
                if saved.interrupts:
                    graph_input = Command(resume=True)
                elif saved.next:
                    graph_input = None  # continue after the last finished step
                else:
                    graph_input = first
                graph.invoke(graph_input, config, durability="sync")
                saved = graph.get_state(config)
        except RunCancelled:
            return RunStatus.CANCELLED
        except Exception as exc:
            expected = isinstance(exc, AppError)
            if not expected:
                log.exception("run %s failed", run_id)
            retry = is_transient(exc) and attempts < get_settings().agent_max_attempts
            _close(run_id, RunStatus.QUEUED if retry else RunStatus.FAILED, error=public_error(exc))
            raise RunFailed(public_error(exc), retry=retry, expected=expected) from exc
        if saved.interrupts:
            _close(run_id, RunStatus.WAITING_APPROVAL)
            return RunStatus.WAITING_APPROVAL
        result = {**(saved.values.get("result") or {}), "warnings": saved.values.get("warnings") or []}
        _close(run_id, RunStatus.COMPLETED, result=result, error=None)
        return RunStatus.COMPLETED
