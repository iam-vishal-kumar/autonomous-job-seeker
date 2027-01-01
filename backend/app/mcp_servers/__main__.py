"""Start MCP servers.

    python -m app.mcp_servers job-search            one server over stdio (needs CAREERSYNC_MCP_TOKEN)
    python -m app.mcp_servers --http                all servers over authenticated Streamable HTTP
    python -m app.mcp_servers profile --http        just one of them over HTTP

Over HTTP each server has its own endpoint, http://HOST:PORT/<server>/mcp, and needs a bearer token issued for it.
"""

import argparse
import importlib
from contextlib import AsyncExitStack, asynccontextmanager

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.mcp_servers.catalog import SERVERS


def load(key: str):
    return importlib.import_module(f"app.mcp_servers.{key.replace('-', '_')}").server


def http_app(keys: list[str]):
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Mount, Route

    security = TransportSecuritySettings(allowed_hosts=get_settings().mcp_allowed_hosts, allowed_origins=[])
    apps = {
        key: load(key).streamable_http_app(
            stateless_http=True, json_response=True, transport_security=security
        )
        for key in keys
    }

    @asynccontextmanager
    async def lifespan(_):
        async with AsyncExitStack() as stack:
            for app in apps.values():
                await stack.enter_async_context(app.router.lifespan_context(app))
            yield

    async def health(_):
        return JSONResponse({"status": "ok", "servers": keys})

    routes = [Route("/health", health), *(Mount(f"/{key}", app=app) for key, app in apps.items())]
    return Starlette(routes=routes, lifespan=lifespan)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("server", nargs="?", choices=list(SERVERS))
    parser.add_argument("--http", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if args.http:
        import uvicorn

        uvicorn.run(
            http_app([args.server] if args.server else list(SERVERS)),
            host=args.host,
            port=args.port,
            log_config=None,
        )
    elif args.server:
        load(args.server).run()
    else:
        parser.error("name a server, or use --http to start all of them")


if __name__ == "__main__":
    main()
