"""MCP client used by the agents and by the API's MCP status page."""

import asyncio
import json
import os
import re
import sys
import uuid
from contextlib import asynccontextmanager

import httpx2
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from mcp_types.version import LATEST_MODERN_VERSION

from app.core.config import BACKEND_DIR, Settings, get_settings
from app.core.errors import AppError, Forbidden, UpstreamError
from app.core.security import create_mcp_token
from app.mcp_servers.base import TOKEN_ENV
from app.mcp_servers.catalog import AGENT_TOOLS, SERVERS, scope_for


class McpToolError(AppError):
    """A tool answered with an error."""

    status_code = 422
    code = "mcp_tool_error"


@asynccontextmanager
async def _connect(server: str, token: str):
    settings = get_settings()
    timeout = float(settings.agent_node_timeout_seconds)
    if settings.mcp_transport == "http":
        headers = {"Authorization": f"Bearer {token}"}
        url = f"{settings.mcp_http_base_url.rstrip('/')}/{server}/mcp"
        async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(timeout, connect=10)) as http:
            async with Client(
                streamable_http_client(url, http_client=http),
                mode=LATEST_MODERN_VERSION,
                read_timeout_seconds=timeout,
            ) as client:
                yield client
    else:
        # The SDK starts servers with a minimal environment, so pass on our own settings and nothing else.
        names = {name.upper() for name in Settings.model_fields}
        env = {k: v for k, v in os.environ.items() if k.upper() in names} | {TOKEN_ENV: token}
        command = StdioServerParameters(
            command=sys.executable, args=["-m", "app.mcp_servers", server], env=env, cwd=BACKEND_DIR
        )
        # Our servers use the same SDK version, so there is nothing to negotiate. Skipping the probe also avoids its
        # fixed 10-second limit, which a cold start on a slow machine can exceed.
        async with Client(command, mode=LATEST_MODERN_VERSION, read_timeout_seconds=timeout) as client:
            yield client


def _run(coroutine):
    """Run from synchronous code. Connection failures arrive wrapped in exception groups."""

    def first(exc: BaseException) -> BaseException:
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        return exc

    try:
        return asyncio.run(coroutine)
    except AppError:
        raise
    except Exception as exc:
        cause = first(exc)
        if isinstance(cause, AppError):
            raise cause from exc
        raise UpstreamError(
            f"Could not use the MCP server ({type(cause).__name__})", code="mcp_unavailable"
        ) from exc


def _result(tool: str, result) -> dict:
    if result.is_error:
        text = " ".join(getattr(c, "text", "") for c in result.content).strip()
        # The SDK puts "Error executing tool ...: " in front of what the tool said.
        match = re.search(r"\[([a-z_]+)\] (.*)", text, re.DOTALL)
        raise McpToolError(match[2] if match else text or f"{tool} failed", code=match[1] if match else None)
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def call_tool(agent: str, user_id: uuid.UUID, server: str, tool: str, arguments: dict | None = None, *,
              run_id: uuid.UUID | None = None) -> dict:  # fmt: skip
    """Call one tool as `agent`, with a short-lived token that covers that tool's scope and nothing else."""
    if (server, tool) not in AGENT_TOOLS.get(agent, set()):
        raise Forbidden(f"The {agent} agent may not use {server}.{tool}")
    token = create_mcp_token(user_id, server, {scope_for(server, tool)}, run_id=run_id)

    async def go():
        async with _connect(server, token) as client:
            return await client.call_tool(tool, arguments or {})

    return _result(tool, _run(go()))


def discover(user_id: uuid.UUID, server: str) -> list[dict]:
    """Ask a server which tools it offers."""
    if server not in SERVERS:
        raise AppError("Unknown MCP server")

    async def go():
        async with _connect(server, create_mcp_token(user_id, server, frozenset({"tools:list"}))) as client:
            return (await client.list_tools()).tools

    return [
        {"name": t.name, "title": t.title, "description": t.description, "input_schema": t.input_schema,
         "output_schema": t.output_schema, "scope": SERVERS[server]["tools"].get(t.name),
         "read_only": bool(t.annotations and t.annotations.read_only_hint)}
        for t in _run(go())
    ]  # fmt: skip
