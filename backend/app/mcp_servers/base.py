"""Authentication, authorisation, error handling and auditing shared by every MCP tool."""

import functools
import inspect
import logging
import os
import time
import uuid

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.core.errors import AppError, Forbidden, Unauthorized
from app.core.security import McpPrincipal, decode_mcp_token
from app.mcp_servers.catalog import SERVERS, scope_for
from app.models import AgentRun, McpServerRecord, McpToolAuditLog, User

log = logging.getLogger(__name__)
TOKEN_ENV = "CAREERSYNC_MCP_TOKEN"  # noqa: S105 - the variable's name, not a secret


class _Verifier:
    """Checks the bearer token on every HTTP request, before any tool runs."""

    def __init__(self, server: str):
        self.server = server

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            principal = decode_mcp_token(token, self.server)
        except (Unauthorized, ValueError):
            return None
        return AccessToken(token=token, client_id=str(principal.user_id), scopes=sorted(principal.scopes),
                           expires_at=principal.expires_at)  # fmt: skip


def create_server(key: str) -> MCPServer:
    info = SERVERS[key]
    issuer = get_settings().public_api_url
    return MCPServer(
        f"careersync_{key.replace('-', '_')}_mcp",
        title=f"CareerSync {info['name']}",
        instructions=f"{info['description']} Every call acts for the signed-in CareerSync user only.",
        version="0.1.0",
        token_verifier=_Verifier(key),
        auth=AuthSettings(issuer_url=issuer, resource_server_url=None, validate_token_resource=False),
        log_level=None,
    )


def _principal(server: str) -> McpPrincipal:
    """HTTP callers present a bearer token. Over stdio the parent process passes one in the environment."""
    access = get_access_token()
    token = access.token if access else os.environ.get(TOKEN_ENV, "")
    if not token:
        raise Unauthorized(f"No MCP token. Set {TOKEN_ENV} or send an Authorization: Bearer header.")
    return decode_mcp_token(token, server)


def _short(value, depth: int = 0):
    """Arguments for the audit log: recognisable, without copying whole letters or resumes into it."""
    if isinstance(value, str):
        return value if len(value) <= 120 else f"{value[:80]}... ({len(value)} characters)"
    if depth >= 3:
        return "..."
    if isinstance(value, dict):
        return {str(k): _short(v, depth + 1) for k, v in list(value.items())[:30]}
    if isinstance(value, list | tuple | set):
        return [_short(v, depth + 1) for v in list(value)[:20]]
    if hasattr(value, "model_dump"):
        return _short(value.model_dump(mode="json"), depth)
    return value if value is None or isinstance(value, bool | int | float) else str(value)


def _audit(
    principal: McpPrincipal | None,
    server: str,
    tool: str,
    status: str,
    arguments: dict,
    started: float,
    error=None,
):
    try:
        with session_scope() as db:
            run_id = principal.run_id if principal else None
            if run_id and not db.scalar(select(AgentRun.id).where(AgentRun.id == run_id)):
                run_id = None
            user_id = principal.user_id if principal and db.get(User, principal.user_id) else None
            db.add(McpToolAuditLog(user_id=user_id, run_id=run_id, server=server, tool=tool, status=status, error=error,
                                   arguments=_short(arguments), duration_ms=int((time.monotonic() - started) * 1000)))  # fmt: skip
    except Exception:
        log.exception("could not write the MCP audit log for %s.%s", server, tool)


def _authorize(principal: McpPrincipal, server: str, tool: str) -> None:
    needed = scope_for(server, tool)
    if needed not in principal.scopes:
        raise Forbidden(f"This token does not allow {tool} (needs {needed})")
    with session_scope() as db:
        user = db.get(User, principal.user_id)
        if user is None or not user.is_active:
            raise Forbidden("This account is not active")
        if db.scalar(select(McpServerRecord.enabled).where(McpServerRecord.key == server)) is False:
            raise Forbidden("This MCP server has been disabled by an administrator")


def tool(server: MCPServer, key: str, *, title: str, read_only: bool = False, open_world: bool = False,
         idempotent: bool = True, destructive: bool = False):  # fmt: skip
    """Register `function(db, user, **arguments)` as a tool.

    `user` is the caller's principal, taken from the verified token. It is never an argument, so a model
    cannot ask for another user's data. The rest of the signature becomes the input schema, and the return
    type becomes the output schema.
    """

    def register(function):
        name = function.__name__
        signature = inspect.signature(function, eval_str=True)
        public = [p for p in signature.parameters.values() if p.name not in ("db", "user")]

        @functools.wraps(function)
        def call(**arguments):
            started, principal = time.monotonic(), None
            try:
                principal = _principal(key)
                _authorize(principal, key, name)
                with session_scope() as db:
                    result = function(db, principal, **arguments)
            except (Forbidden, Unauthorized) as exc:
                _audit(principal, key, name, "denied", arguments, started, exc.message)
                raise ToolError(f"[{exc.code}] {exc.message}") from exc
            except AppError as exc:
                _audit(principal, key, name, "error", arguments, started, exc.message)
                raise ToolError(f"[{exc.code}] {exc.message}") from exc
            except Exception as exc:
                _audit(principal, key, name, "error", arguments, started, type(exc).__name__)
                raise  # the SDK hides the details from the caller and logs the traceback
            _audit(principal, key, name, "ok", arguments, started)
            return result

        call.__signature__ = signature.replace(parameters=public)
        call.__annotations__ = {p.name: p.annotation for p in public} | {
            "return": signature.return_annotation
        }
        del call.__wrapped__
        server.tool(
            name=name,
            title=title,
            annotations=ToolAnnotations(title=title, read_only_hint=read_only, destructive_hint=destructive,
                                        idempotent_hint=idempotent, open_world_hint=open_world),
        )(call)  # fmt: skip
        return function

    return register


def as_uuid(value: str, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise AppError(f"{what} must be a UUID", code="invalid") from exc
