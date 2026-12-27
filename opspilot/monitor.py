"""Health probing and durable incident tracking."""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


@dataclass(frozen=True)
class Check:
    checked_at: float
    healthy: bool
    status_code: int | None
    latency_ms: float
    error: str | None = None


def validate_target(url: str) -> str:
    """Only operator-configured HTTP(S) endpoints, no credentials or fragments."""
    parsed = urlsplit(url)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or parsed.query
    ):
        raise ValueError("OPSPILOT_TARGET must be an HTTP(S) URL without credentials, query strings, or fragments")
    return url


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def probe(url: str, timeout: float = 3.0) -> Check:
    """A successful health check is any HTTP 2xx response; do not follow redirects."""
    validate_target(url)
    started = time.monotonic()
    status = None
    error = None
    healthy = False
    try:
        # The target is explicitly set by the operator, not accepted from public API requests.
        opener = build_opener(ProxyHandler({}), NoRedirect())
        request = Request(url, headers={"User-Agent": "OpsPilot/0.2", "Accept": "*/*"})
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            healthy = 200 <= status < 300
            if not healthy:
                error = f"HTTP {status}"
    except HTTPError as exc:
        status = exc.code
        error = f"HTTP {status}"
        exc.close()
    except (URLError, OSError, ValueError):
        # Do not expose private paths, raw exception strings, or possible secrets to the dashboard.
        error = "Connection failed or timed out"
    return Check(
        checked_at=time.time(),
        healthy=healthy,
        status_code=status,
        latency_ms=round((time.monotonic() - started) * 1000, 1),
        error=error,
    )


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS checks (
                    id INTEGER PRIMARY KEY,
                    target TEXT NOT NULL,
                    checked_at REAL NOT NULL,
                    healthy INTEGER NOT NULL CHECK(healthy IN (0, 1)),
                    status_code INTEGER,
                    latency_ms REAL NOT NULL,
                    error TEXT
                );
                CREATE INDEX IF NOT EXISTS checks_target_time
                    ON checks(target, id DESC);
                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY,
                    target TEXT NOT NULL,
                    opened_at REAL NOT NULL,
                    resolved_at REAL,
                    reason TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_open_incident
                    ON incidents(target) WHERE resolved_at IS NULL;
            """)

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5.0)
        db.row_factory = sqlite3.Row
        return db

    def record(self, target: str, check: Check) -> None:
        """Atomically store a check and open or resolve a single incident."""
        db = self.connect()
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "INSERT INTO checks(target,checked_at,healthy,status_code,latency_ms,error)"
                    " VALUES(?,?,?,?,?,?)",
                    (target, check.checked_at, int(check.healthy), check.status_code,
                     check.latency_ms, check.error),
                )
                opened = db.execute(
                    "SELECT id FROM incidents WHERE target=? AND resolved_at IS NULL",
                    (target,),
                ).fetchone()
                if not check.healthy and opened is None:
                    db.execute(
                        "INSERT INTO incidents(target,opened_at,reason) VALUES(?,?,?)",
                        (target, check.checked_at, check.error or "Health check failed"),
                    )
                elif check.healthy and opened is not None:
                    db.execute(
                        "UPDATE incidents SET resolved_at=? WHERE id=?",
                        (check.checked_at, opened["id"]),
                    )
        finally:
            db.close()

    def snapshot(self, target: str, limit: int = 100) -> dict:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        db = self.connect()
        try:
            with db:
                # A single read transaction gives checks and incidents a consistent view.
                db.execute("BEGIN")
                checks = [dict(row) for row in db.execute(
                    "SELECT checked_at, healthy, status_code, latency_ms, error FROM checks "
                    "WHERE target=? ORDER BY id DESC LIMIT ?", (target, limit)
                )]
                incidents = [dict(row) for row in db.execute(
                    "SELECT id, opened_at, resolved_at, reason FROM incidents "
                    "WHERE target=? ORDER BY id DESC LIMIT 20", (target,)
                )]
                summary = db.execute(
                    "SELECT COUNT(*) AS count, "
                    "COALESCE(SUM(CASE WHEN resolved_at IS NULL THEN 1 ELSE 0 END), 0) AS active, "
                    "AVG(CASE WHEN resolved_at IS NOT NULL THEN resolved_at-opened_at END) AS mean_recovery "
                    "FROM incidents WHERE target=?", (target,)
                ).fetchone()
        finally:
            db.close()
        for check in checks:
            check["healthy"] = bool(check["healthy"])
        for incident in incidents:
            end = incident["resolved_at"]
            incident["duration_seconds"] = round(
                max(0, (end if end is not None else time.time()) - incident["opened_at"]), 1
            )
        return {
            "target": target,
            "state": "unknown" if not checks else ("healthy" if checks[0]["healthy"] else "unhealthy"),
            "last_check": checks[0] if checks else None,
            "sample_count": len(checks),
            "success_percent": round(100 * sum(c["healthy"] for c in checks) / len(checks), 2)
                if checks else None,
            "active_incidents": summary["active"],
            "total_incidents": summary["count"],
            "mean_observed_recovery_seconds": round(summary["mean_recovery"], 1)
                if summary["mean_recovery"] is not None else None,
            "checks": list(reversed(checks)),
            "incidents": incidents,
        }
