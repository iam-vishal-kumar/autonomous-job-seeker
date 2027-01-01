import uuid
from datetime import timedelta

from fastapi import APIRouter
from sqlalchemy import func, select

from app import mcp_client
from app.agents.catalog import describe
from app.ai.client import require_ai
from app.api.deps import Admin, CurrentUser, Db, Expensive, PageNumber, PageSize
from app.core.config import get_settings
from app.core.errors import AppError, Invalid, NotFound
from app.core.security import create_mcp_token, now
from app.mcp_servers.catalog import SERVERS, scopes_of
from app.models import AgentTask, AutomationSchedule, DeadLetterTask, McpServerRecord, McpToolAuditLog
from app.schemas.common import Page
from app.schemas.misc import (
    AgentCenter,
    AuditOut,
    EnabledIn,
    McpServerOut,
    McpTokenIn,
    McpTokenOut,
    RunDetail,
    RunIn,
    RunOut,
    ScheduleIn,
    ScheduleOut,
)
from app.services import jobs, runs
from app.workers.queue import enqueue

router = APIRouter(prefix="/agents", tags=["agents"])
mcp_router = APIRouter(prefix="/mcp", tags=["mcp"])
automation_router = APIRouter(prefix="/automation", tags=["automation"])
TOKEN_HOURS = 24


@router.get("")
def agent_center(user: CurrentUser, db: Db) -> AgentCenter:
    """The nine agents with their real activity, and the workflows that can be started."""
    counts: dict[str, dict] = {}
    for agent, status, number, last in db.execute(
        select(AgentTask.agent, AgentTask.status, func.count(), func.max(AgentTask.created_at))
        .where(AgentTask.user_id == user.id).group_by(AgentTask.agent, AgentTask.status)
    ):  # fmt: skip
        entry = counts.setdefault(
            agent, {"completed": 0, "failed": 0, "last_used_at": None, "last_status": None}
        )
        if status in ("completed", "failed"):
            entry[status] = number
        if entry["last_used_at"] is None or last > entry["last_used_at"]:
            entry["last_used_at"], entry["last_status"] = last, status
    nothing = {"completed": 0, "failed": 0, "last_used_at": None, "last_status": None}
    settings = get_settings()
    return AgentCenter(
        ai_configured=settings.ai_configured, model=settings.anthropic_model,
        agents=[{**a, **counts.get(a["key"], nothing)} for a in describe()],
        workflows=[{"key": k, "description": v, "needs_ai": k in runs.AI_WORKFLOWS} for k, v in runs.WORKFLOWS.items()],
    )  # fmt: skip


@router.get("/runs")
def list_runs(
    user: CurrentUser,
    db: Db,
    workflow: str | None = None,
    status: str | None = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[RunOut]:
    rows, total = runs.list_runs(
        db, user.id, workflow=workflow, status=status, page=page, page_size=page_size
    )
    return Page(items=rows, total=total, page=page, page_size=page_size)


@router.post("/runs", status_code=202, dependencies=[Expensive])
def start_run(body: RunIn, user: CurrentUser, db: Db) -> RunOut:
    """Queue a workflow. Follow it with GET /agents/runs/{id}."""
    params = body.params.model_dump(mode="json", exclude_none=True)
    if body.workflow in ("application", "interview_prep"):
        if not body.params.job_id:
            raise Invalid("Choose a job for this workflow")
        jobs.get_job(db, user.id, body.params.job_id)
    if body.workflow in runs.AI_WORKFLOWS:
        require_ai()
    return runs.start_run(db, user.id, body.workflow, params)


@router.get("/runs/{run_id}")
def get_run(run_id: uuid.UUID, user: CurrentUser, db: Db) -> RunDetail:
    return runs.get_run(db, user.id, run_id)


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: uuid.UUID, user: CurrentUser, db: Db) -> RunOut:
    return runs.cancel_run(db, user.id, run_id)


@router.post("/runs/{run_id}/retry", status_code=202)
def retry_run(run_id: uuid.UUID, user: CurrentUser, db: Db) -> RunOut:
    """Continue a failed run from the step that failed."""
    return runs.retry_run(db, user.id, run_id)


@router.get("/dead-letters")
def dead_letters(_: Admin, db: Db) -> list[dict]:
    """Background tasks that ran out of retries."""
    rows = db.scalars(select(DeadLetterTask).order_by(DeadLetterTask.created_at.desc()).limit(100))
    return [{"id": r.id, "task": r.task_name, "error": r.error, "retries": r.retries, "created_at": r.created_at,
             "resolved_at": r.resolved_at} for r in rows]  # fmt: skip


@router.post("/dead-letters/{letter_id}/replay", status_code=202)
def replay(letter_id: uuid.UUID, _: Admin, db: Db) -> dict[str, str]:
    letter = db.scalar(select(DeadLetterTask).where(DeadLetterTask.id == letter_id).with_for_update())
    if letter is None or letter.resolved_at:
        raise NotFound("Nothing to replay")
    letter.resolved_at = now()
    task_id = enqueue(letter.task_name.removeprefix("careersync."), *letter.arguments.get("args", []))
    return {"task_id": task_id}


# --- MCP ---------------------------------------------------------------------------------


def _records(db) -> dict[str, McpServerRecord]:
    records = {r.key: r for r in db.scalars(select(McpServerRecord))}
    for key, info in SERVERS.items():
        if key not in records:
            records[key] = McpServerRecord(
                key=key, name=info["name"], description=info["description"], enabled=True, tools=[]
            )
            db.add(records[key])
    db.flush()
    return records


def _server_out(record: McpServerRecord) -> McpServerOut:
    info = SERVERS[record.key]
    tools = record.tools or [{"name": name, "scope": scope} for name, scope in info["tools"].items()]
    return McpServerOut(key=record.key, name=info["name"], description=info["description"], enabled=record.enabled, tools=tools,
                        scopes=sorted(scopes_of(record.key)), transport=get_settings().mcp_transport, last_status=record.last_status,
                        last_error=record.last_error, last_checked_at=record.last_checked_at)  # fmt: skip


@mcp_router.get("/servers")
def list_servers(_: CurrentUser, db: Db) -> list[McpServerOut]:
    records = _records(db)
    return [_server_out(records[key]) for key in SERVERS]


@mcp_router.post("/servers/{key}/check", dependencies=[Expensive])
def check_server(key: str, user: CurrentUser, db: Db) -> McpServerOut:
    """Connect as an MCP client and ask the server for its tools."""
    if key not in SERVERS:
        raise NotFound("Unknown MCP server")
    record = _records(db)[key]
    db.commit()
    try:
        record.tools = mcp_client.discover(user.id, key)
        record.last_status, record.last_error = "ok", None
    except AppError as exc:
        record.last_status, record.last_error = "error", exc.message
    record.last_checked_at = now()
    db.flush()
    return _server_out(record)


@mcp_router.patch("/servers/{key}")
def toggle_server(key: str, body: EnabledIn, _: Admin, db: Db) -> McpServerOut:
    if key not in SERVERS:
        raise NotFound("Unknown MCP server")
    record = _records(db)[key]
    record.enabled = body.enabled
    db.flush()
    return _server_out(record)


@mcp_router.post("/tokens", status_code=201)
def create_token(body: McpTokenIn, user: CurrentUser) -> McpTokenOut:
    """A token for your own MCP client, such as Claude Desktop. Valid for 24 hours, for one server and the chosen scopes.
    It cannot approve anything: submitting and sending still need your approval here."""
    if body.server not in SERVERS:
        raise NotFound("Unknown MCP server")
    scopes = set(body.scopes)
    if extra := scopes - scopes_of(body.server):
        raise Invalid(f"This server has no scope named {', '.join(sorted(extra))}")
    token = create_mcp_token(user.id, body.server, scopes, minutes=TOKEN_HOURS * 60)
    return McpTokenOut(token=token, server=body.server, scopes=sorted(scopes), expires_at=now() + timedelta(hours=TOKEN_HOURS),
                       url=f"{(get_settings().mcp_public_url or get_settings().mcp_http_base_url).rstrip('/')}/{body.server}/mcp")  # fmt: skip


@mcp_router.get("/audit")
def audit(
    user: CurrentUser,
    db: Db,
    server: str | None = None,
    status: str | None = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[AuditOut]:
    """Every MCP tool call made for you."""
    conditions = [McpToolAuditLog.user_id == user.id]
    if server:
        conditions.append(McpToolAuditLog.server == server)
    if status:
        conditions.append(McpToolAuditLog.status == status)
    total = db.scalar(select(func.count(McpToolAuditLog.id)).where(*conditions)) or 0
    query = select(McpToolAuditLog).where(*conditions).order_by(McpToolAuditLog.created_at.desc())
    return Page(
        items=list(db.scalars(query.limit(page_size).offset((page - 1) * page_size))),
        total=total,
        page=page,
        page_size=page_size,
    )


# --- automation ------------------------------------------------------------------------------


@automation_router.get("")
def list_schedules(user: CurrentUser, db: Db) -> list[ScheduleOut]:
    return list(
        db.scalars(
            select(AutomationSchedule)
            .where(AutomationSchedule.user_id == user.id)
            .order_by(AutomationSchedule.created_at)
        )
    )


@automation_router.post("", status_code=201)
def create_schedule(body: ScheduleIn, user: CurrentUser, db: Db) -> ScheduleOut:
    count = (
        db.scalar(select(func.count(AutomationSchedule.id)).where(AutomationSchedule.user_id == user.id)) or 0
    )
    if count >= 10:
        raise Invalid("You can have up to 10 automations")
    schedule = AutomationSchedule(user_id=user.id, **body.model_dump())
    schedule.next_run_at = runs.next_occurrence(schedule, now())
    db.add(schedule)
    db.flush()
    return schedule


@automation_router.put("/{schedule_id}")
def update_schedule(schedule_id: uuid.UUID, body: ScheduleIn, user: CurrentUser, db: Db) -> ScheduleOut:
    schedule = runs.get_schedule(db, user.id, schedule_id)
    for name, value in body.model_dump().items():
        setattr(schedule, name, value)
    schedule.next_run_at = runs.next_occurrence(schedule, now())
    db.flush()
    return schedule


@automation_router.delete("/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    db.delete(runs.get_schedule(db, user.id, schedule_id))


@automation_router.post("/{schedule_id}/run", status_code=202, dependencies=[Expensive])
def run_schedule(schedule_id: uuid.UUID, user: CurrentUser, db: Db) -> RunOut:
    schedule = runs.get_schedule(db, user.id, schedule_id)
    run = runs.start_run(db, user.id, "job_search", runs.schedule_params(schedule), schedule_id=schedule.id)
    schedule.last_run_at = now()
    return run
