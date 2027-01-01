"""Start CareerSync AI for development with one command.

    uv run --project backend python scripts/dev.py              everything
    uv run --project backend python scripts/dev.py --no-services   use your own PostgreSQL and Redis
    uv run --project backend python scripts/dev.py --no-frontend   backend only

Ctrl+C stops everything that this script started.
"""

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
PY = sys.executable


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run CareerSync AI locally")
    parser.add_argument("--no-services", action="store_true", help="do not start the bundled PostgreSQL and Redis stand-in")
    parser.add_argument("--no-frontend", action="store_true")
    options = parser.parse_args()

    if not (ROOT / ".env").exists():
        print("No .env file. Run first:  uv run --project backend python backend/scripts/generate_env.py")
        return 1
    if not options.no_frontend and not (FRONTEND / "node_modules").exists():
        print("The frontend packages are missing. Run first:  npm --prefix frontend ci")
        return 1

    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    running: list[tuple[str, subprocess.Popen]] = []

    def start(name: str, command: list[str], cwd: Path) -> subprocess.Popen:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,  # noqa: S603
                                   text=True, encoding="utf-8", errors="replace")  # fmt: skip
        running.append((name, process))

        def show() -> None:
            for line in process.stdout:
                print(f"{name:>8} | {line.rstrip()}", flush=True)

        threading.Thread(target=show, daemon=True).start()
        return process

    def wait_for(port: int, name: str, process: subprocess.Popen, seconds: int = 90) -> None:
        end = time.monotonic() + seconds
        while not port_open(port):
            if process.poll() is not None or time.monotonic() > end:
                raise SystemExit(f"{name} did not start. See its output above.")
            time.sleep(0.3)

    def free(port: int, name: str) -> None:
        if port_open(port):
            raise SystemExit(f"Port {port} is already in use, so {name} cannot start. Is another copy running?")

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        if options.no_services or (port_open(5432) and port_open(6379)):
            print("Using the PostgreSQL and Redis that are already running.")
        else:
            services = start("services", [PY, "scripts/dev_services.py"], BACKEND)
            wait_for(5432, "PostgreSQL", services)
            wait_for(6379, "Redis", services)
        for port, name in ((8000, "the API"), (8100, "the MCP service"), *(() if options.no_frontend else ((3000, "the frontend"),))):
            free(port, name)
        subprocess.run([PY, "-m", "app.cli", "migrate"], cwd=BACKEND, env=env, check=True)  # noqa: S603
        api = start("api", [PY, "-m", "uvicorn", "app.main:app", "--port", "8000"], BACKEND)
        start("mcp", [PY, "-m", "app.mcp_servers", "--http"], BACKEND)
        # Windows cannot fork, so tasks run in threads there. Linux servers use processes.
        pool = ["--pool=threads", "--concurrency=4"] if os.name == "nt" else ["--concurrency=2"]
        start("worker", [PY, "-m", "celery", "-A", "app.workers.celery_app", "worker", "--loglevel=INFO", *pool], BACKEND)
        start("beat", [PY, "-m", "celery", "-A", "app.workers.celery_app", "beat", "--loglevel=INFO", "--schedule", str(ROOT / ".devdata" / "celerybeat")], BACKEND)
        if not options.no_frontend:
            start("web", [shutil.which("node") or "node", "node_modules/next/dist/bin/next", "dev", "--port", "3000"], FRONTEND)
        wait_for(8000, "The API", api)
        print("\nReady:  http://localhost:3000   (API docs: http://localhost:8000/api/docs)\nCtrl+C stops everything.\n", flush=True)
        while True:
            for name, process in running:
                if process.poll() is not None:
                    print(f"{name} stopped with code {process.returncode}. Stopping the rest.")
                    return 1
            time.sleep(1)
    except KeyboardInterrupt:
        # Ctrl+C reached the children too. Give them time to stop cleanly, PostgreSQL above all.
        end = time.monotonic() + 12
        while time.monotonic() < end and any(p.poll() is None for _, p in running):
            time.sleep(0.2)
        return 0
    finally:
        for _, process in reversed(running):
            process.terminate()
        for _, process in running:
            try:
                process.wait(15)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    sys.exit(main())
