"""Local PostgreSQL lifecycle used by the development entry point."""

from __future__ import annotations

import os
import subprocess
import time
import logging
import socket
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import psycopg


log = logging.getLogger(__name__)


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.2):
            return True
    except OSError:
        return False


def _database_ready(url: str) -> bool:
    """Check the configured database and credentials, not just a listening port."""
    parsed = urlparse(url)
    if not _port_open(parsed.hostname or "127.0.0.1", parsed.port or 5432):
        return False
    try:
        with psycopg.connect(url, connect_timeout=2, autocommit=True,
                             options="-c statement_timeout=2000 -c default_transaction_read_only=on") as conn:
            return conn.execute("SELECT 1").fetchone() == (1,)
    except psycopg.Error:
        return False


def _postgres_bin() -> Path:
    configured = os.getenv("POSTGRES_BIN")
    if configured:
        return Path(configured)
    return Path(r"C:\Program Files\PostgreSQL\17\bin")


def _cluster_dir() -> Path:
    configured = os.getenv("POSTGRES_DATA_DIR")
    if configured:
        return Path(configured)
    return Path.home() / ".school-platform-postgres" / "data"


def ensure_local_postgres_running() -> None:
    """Start the project-owned local cluster when DATABASE_URL points to it."""
    value = str(os.getenv("DATABASE_URL") or "").strip()
    if not value.startswith(("postgres://", "postgresql://")):
        return
    parsed = urlparse(value)
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        return

    began = time.perf_counter()
    # The common path avoids launching pg_isready and also proves that the
    # application's database can be queried with its actual credentials.
    if _database_ready(value):
        log.info("[startup] PostgreSQL ready (port=%s, %.3fs)", parsed.port or 5432, time.perf_counter() - began)
        return

    port = int(parsed.port or 5432)
    binary_dir = _postgres_bin()
    isready = binary_dir / "pg_isready.exe"
    pg_ctl = binary_dir / "pg_ctl.exe"
    cluster = _cluster_dir()
    if not isready.is_file() or not pg_ctl.is_file():
        raise RuntimeError(f"PostgreSQL 17 binaries not found: {binary_dir}")
    if not (cluster / "PG_VERSION").is_file():
        raise RuntimeError(f"PostgreSQL project cluster not initialized: {cluster}")

    if _port_open(parsed.hostname or "127.0.0.1", port):
        ready = subprocess.run(
            [str(isready), "-h", parsed.hostname or "127.0.0.1", "-p", str(port), "-t", "1"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if ready.returncode == 0:
            raise RuntimeError("PostgreSQL accepts connections, but DATABASE_URL cannot query its database; check the database name and credentials")

    log_file = cluster.parent / "postgres.log"
    wait_seconds = max(1, int(os.getenv("POSTGRES_STARTUP_TIMEOUT", "60")))
    # On Windows postgres children can inherit pg_ctl's pipe handles. Reading
    # captured pipes then waits for server exit even after pg_ctl has finished.
    # A file preserves diagnostics without waiting for EOF from the server.
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as output:
        started = subprocess.run(
            [
                str(pg_ctl), "-D", str(cluster), "-l", str(log_file),
                "-o", f"-p {port} -h {parsed.hostname or '127.0.0.1'}",
                "-w", "-t", str(wait_seconds), "start",
            ],
            stdout=output,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=wait_seconds + 5,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output.seek(0)
        detail = output.read().strip()
    if started.returncode != 0:
        raise RuntimeError(f"Failed to start local PostgreSQL: {detail or 'unknown error'}")
    if not _database_ready(value):
        raise RuntimeError("PostgreSQL started, but the configured database failed its SQL readiness check")
    log.info("[startup] PostgreSQL started and SQL ready (port=%s, %.3fs)", port, time.perf_counter() - began)
