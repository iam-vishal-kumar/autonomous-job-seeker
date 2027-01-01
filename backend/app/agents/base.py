"""What every agent step shares: typed state, cancellation, timeouts, logging and token accounting."""

import contextvars
import functools
import logging
import operator
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Annotated, Any, TypedDict

from langgraph.errors import GraphBubbleUp
from langgraph.types import RetryPolicy
from sqlalchemy.exc import OperationalError

from app import mcp_client
from app.ai.client import Usage, usage_var
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.errors import AppError, UpstreamError
from app.models import AgentRun, AgentTask, RunStatus

log = logging.getLogger(__name__)

# Worth another try. Everything else would fail the same way again, or must not be repeated.
TRANSIENT = {"mcp_unavailable", "ai_rate_limited", "ai_unreachable", "ai_error", "provider_unreachable"}


class State(TypedDict, total=False):
    """Shared by all workflows and saved after every step."""

    run_id: str
    user_id: str
    workflow: str
    params: dict[str, Any]
    profile: dict[str, Any]
    preferences: dict[str, Any]
    discovery: dict[str, Any]
    job_ids: list[str]
    shortlist: list[dict[str, Any]]
    child_runs: list[str]
    job: dict[str, Any]
    resume_version_id: str | None
    cover_letter_id: str | None
    application_id: str
    approval_id: str
    problems: list[str]
    approved: bool
    outcome: dict[str, Any]
    warnings: Annotated[list[str], operator.add]
    result: dict[str, Any]


class RunCancelled(Exception):
    pass


class StepTimeout(UpstreamError):
    code = "step_timeout"


def is_transient(exc: BaseException) -> bool:
    return isinstance(exc, OperationalError) or (isinstance(exc, AppError) and exc.code in TRANSIENT)


RETRY = RetryPolicy(
    max_attempts=3, initial_interval=1.0, backoff_factor=2.0, max_interval=10.0, retry_on=is_transient
)


class Step:
    """Handed to each step: who it works for, and the agent's own MCP access."""

    def __init__(self, agent: str, state: State):
        self.agent, self.state = agent, state
        self.user_id = uuid.UUID(state["user_id"])
        self.run_id = uuid.UUID(state["run_id"])
        self.params = state.get("params") or {}
        self.summary: str | None = None

    def call(self, server: str, tool: str, **arguments) -> dict:
        return mcp_client.call_tool(self.agent, self.user_id, server, tool, arguments, run_id=self.run_id)


def _start(step: Step, name: str) -> uuid.UUID:
    with session_scope() as db:
        run = db.get(AgentRun, step.run_id)
        if run is None or run.status == RunStatus.CANCELLED:
            raise RunCancelled
        run.current_node = name
        task = AgentTask(run_id=run.id, user_id=step.user_id, agent=step.agent, node=name, status="running")
        db.add(task)
        db.flush()
        return task.id


def _finish(task_id: uuid.UUID, status: str, started: float, usage: Usage, summary=None, error=None) -> None:
    with session_scope() as db:
        if task := db.get(AgentTask, task_id):
            task.status, task.summary, task.error = status, summary, error
            task.duration_ms = int((time.monotonic() - started) * 1000)
            task.input_tokens, task.output_tokens = usage.input_tokens, usage.output_tokens


def public_error(exc: BaseException) -> str:
    """Text that is safe to show to the user."""
    return exc.message if isinstance(exc, AppError) else "Something went wrong in this step"


def agent_step(agent: str):
    """Turn `function(step) -> state changes` into a LangGraph node."""

    def wrap(function: Callable[[Step], dict | None]):
        name = function.__name__

        @functools.wraps(function)
        def node(state: State) -> dict:
            step = Step(agent, state)
            task_id = _start(step, name)
            started, usage = time.monotonic(), Usage()
            token = usage_var.set(usage)
            limit = get_settings().agent_node_timeout_seconds
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"step-{name}")
            try:
                changes = pool.submit(contextvars.copy_context().run, function, step).result(timeout=limit)
            except GraphBubbleUp:  # interrupt(): waiting for the user
                _finish(task_id, "waiting", started, usage, "Waiting for your approval")
                raise
            except FutureTimeout as exc:
                message = f"This step took longer than {limit} seconds"
                _finish(task_id, "failed", started, usage, error=message)
                raise StepTimeout(message) from exc
            except Exception as exc:
                _finish(task_id, "failed", started, usage, error=public_error(exc))
                raise
            finally:
                # Every network call has its own shorter limit, so an abandoned thread ends by itself.
                pool.shutdown(wait=False)
                usage_var.reset(token)
            _finish(task_id, "completed", started, usage, step.summary)
            return changes or {}

        del node.__wrapped__  # LangGraph would otherwise read the inner signature
        return node

    return wrap
