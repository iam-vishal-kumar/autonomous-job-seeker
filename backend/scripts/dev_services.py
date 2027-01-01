"""Run PostgreSQL and a Redis-compatible server for local development without Docker.

PostgreSQL is the real server (binaries bundled in the pixeltable-pgserver wheel) on port 5432.
The Redis side is fakeredis speaking the Redis protocol on port 6379. It is good enough for Celery,
locks and rate limits on one machine, but it is NOT Redis: use real Redis for anything else.
A port that is already in use is assumed to be your own server and is left alone.

    uv run python scripts/dev_services.py            # run in the foreground, Ctrl+C to stop
"""

import argparse
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXE = ".exe" if os.name == "nt" else ""


def port_open(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def pg_bin(name: str) -> str:
    import pixeltable_pgserver

    return str(Path(pixeltable_pgserver.__file__).parent / "pginstall" / "bin" / f"{name}{EXE}")


def run(*command: str, env: dict | None = None) -> None:
    subprocess.run(command, check=True, env={**os.environ, **(env or {})}, stdout=subprocess.DEVNULL)


def start_postgres(data: Path, port: int, databases: list[str], password: str = "careersync") -> None:  # noqa: S107
    if not (data / "PG_VERSION").exists():
        data.parent.mkdir(parents=True, exist_ok=True)
        pwfile = data.parent / f"{data.name}.pw"
        pwfile.write_text(password)
        try:
            run(pg_bin("initdb"), "-D", str(data), "-U", "careersync", "-A", "scram-sha-256",
                f"--pwfile={pwfile}", "-E", "UTF8", "--locale=C")
        finally:
            pwfile.unlink()
    run(pg_bin("pg_ctl"), "-D", str(data), "-l", str(data.parent / f"{data.name}.log"), "-w",
        "-o", f"-p {port} -c listen_addresses=127.0.0.1", "start")
    import psycopg

    with psycopg.connect(
        host="127.0.0.1", port=port, user="careersync", password=password, dbname="postgres", autocommit=True
    ) as conn:
        for name in databases:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
                conn.execute(f'CREATE DATABASE "{name}"')


def stop_postgres(data: Path) -> None:
    subprocess.run([pg_bin("pg_ctl"), "-D", str(data), "-m", "fast", "-w", "stop"], check=False)


def start_redis(port: int):
    from fakeredis import TcpFakeServer

    TcpFakeServer.allow_reuse_address = os.name != "nt"
    server = TcpFakeServer(("127.0.0.1", port), server_type="redis")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".devdata")
    parser.add_argument("--pg-port", type=int, default=5432)
    parser.add_argument("--redis-port", type=int, default=6379)
    args = parser.parse_args()
    data = args.data_dir / "postgres"
    started_pg = redis_server = None
    if port_open(args.pg_port):
        print(f"PostgreSQL: port {args.pg_port} is already in use, not starting one")
    else:
        start_postgres(data, args.pg_port, ["careersync", "careersync_test"])
        started_pg = True
        print(f"PostgreSQL: postgresql://careersync:careersync@127.0.0.1:{args.pg_port}/careersync")
    if port_open(args.redis_port):
        print(f"Redis: port {args.redis_port} is already in use, not starting one")
    else:
        redis_server = start_redis(args.redis_port)
        print(f"Redis-compatible dev server (fakeredis): redis://127.0.0.1:{args.redis_port}/0")
    print("Ready. Press Ctrl+C to stop.", flush=True)
    stop = threading.Event()
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop.set())
    while not stop.is_set():
        time.sleep(0.5)
    if redis_server:
        redis_server.shutdown()
    if started_pg:
        stop_postgres(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
