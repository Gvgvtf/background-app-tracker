"""Background Apps Tracker API.  Run:  python main.py   (binds to 127.0.0.1 only)."""
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import db
import psutil
import startup
from alerts import Alert, DiscordNotifier
from collector import Collector, system_snapshot
from config import Settings

Metric = Literal["cpu", "ram"]
MAX_HOURS = 24 * 365


def create_app(settings: Settings, notifiers: list | None = None) -> FastAPI:
    notifiers = notifiers if notifiers is not None else []

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init(settings.db_path)
        if settings.discord_webhook:
            try:
                notifiers.append(DiscordNotifier(settings.discord_webhook))
            except ValueError as exc:
                logging.getLogger("monitor").warning("Discord alerts off: %s", exc)
        collector = Collector(settings, notifiers)
        collector.start()
        app.state.collector = collector
        yield
        collector.stop()

    app = FastAPI(title="Background Apps Tracker", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings

    def window(hours: float, start: datetime | None, end: datetime | None) -> tuple[float, float]:
        """Time window: last `hours`, or an explicit start/end (naive times are local)."""
        end_ts = end.timestamp() if end else time.time()
        start_ts = start.timestamp() if start else end_ts - hours * 3600
        if start_ts >= end_ts:
            raise HTTPException(422, "start must be before end")
        return start_ts, end_ts

    def conn():
        return db.connect(settings.db_path)

    # ---------------- dashboard ----------------

    @app.get("/", include_in_schema=False)
    def dashboard():
        return FileResponse(Path(__file__).parent / "static" / "index.html")

    # ---------------- processes ----------------

    @app.get("/processes/now")
    def processes_now(request: Request, metric: Metric = "cpu", limit: int = Query(10, ge=1, le=100)):
        """Top apps by CPU or RAM right now (latest sample, same-named processes summed)."""
        latest = request.app.state.collector.latest
        if latest is None:
            raise HTTPException(503, "No sample yet; the collector's first pass takes one interval.")
        idx = 1 if metric == "cpu" else 2
        rows = sorted(latest["apps"], key=lambda a: a[idx], reverse=True)[:limit]
        return {
            "sampled_at": db.iso(latest["ts"]),
            "metric": metric,
            "apps": [{"name": n, "cpu": c, "ram_mb": r} for n, c, r in rows],
        }

    @app.get("/processes/top")
    def processes_top(
        hours: float = Query(24, gt=0, le=MAX_HOURS),
        metric: Metric = "cpu",
        limit: int = Query(10, ge=1, le=100),
        start: datetime | None = Query(None, description="Optional ISO start; overrides hours"),
        end: datetime | None = Query(None, description="Optional ISO end (default now)"),
    ):
        """Worst offenders over a window, e.g. ?start=2026-12-03T13:00&end=2026-12-03T18:00."""
        s, e = window(hours, start, end)
        c = conn()
        try:
            apps = db.top_apps(c, s, e, metric, limit)
        finally:
            c.close()
        return {"from": db.iso(s), "to": db.iso(e), "metric": metric, "apps": apps}

    @app.get("/processes/{name}/history")
    def process_history(
        name: str,
        hours: float = Query(24, gt=0, le=MAX_HOURS),
        bucket_seconds: int | None = Query(None, ge=1),
        start: datetime | None = None,
        end: datetime | None = None,
    ):
        """One app's CPU/RAM over time, bucketed (auto ~200 points unless bucket_seconds given)."""
        s, e = window(hours, start, end)
        c = conn()
        try:
            bucket, points = db.app_history(c, name, s, e, settings.interval, bucket_seconds)
            if not points and not db.app_exists(c, name):
                raise HTTPException(404, f"No data recorded for app '{name}'")
        finally:
            c.close()
        return {"name": name, "from": db.iso(s), "to": db.iso(e),
                "bucket_seconds": bucket, "points": points}

    # ---------------- system ----------------

    @app.get("/system")
    def system():
        """Live overall CPU, RAM, disk and battery (battery is null on desktops)."""
        return {"at": db.iso(time.time()), **system_snapshot(cpu_interval=0.3)}

    @app.get("/system/history")
    def system_history(
        hours: float = Query(24, gt=0, le=MAX_HOURS),
        bucket_seconds: int | None = Query(None, ge=1),
        start: datetime | None = None,
        end: datetime | None = None,
    ):
        s, e = window(hours, start, end)
        c = conn()
        try:
            bucket, points = db.system_history(c, s, e, settings.interval, bucket_seconds)
        finally:
            c.close()
        return {"from": db.iso(s), "to": db.iso(e), "bucket_seconds": bucket, "points": points}

    # ---------------- slow moments ----------------

    class SlowMomentIn(BaseModel):
        note: str = Field("", max_length=500)
        at: datetime | None = Field(None, description="When it felt slow; defaults to now")

    @app.post("/slow-moments", status_code=201)
    def log_slow_moment(body: SlowMomentIn):
        """Flag that the machine felt slow; the response shows what was running around then."""
        ts = int(body.at.timestamp() if body.at else time.time())
        c = conn()
        try:
            id_ = db.add_slow_moment(c, ts, body.note)
            return db.moment_context(c, id_, ts, body.note)
        finally:
            c.close()

    @app.get("/slow-moments")
    def list_slow_moments(limit: int = Query(50, ge=1, le=500)):
        c = conn()
        try:
            return {"moments": db.slow_moments_with_context(c, limit)}
        finally:
            c.close()

    # ---------------- alerts ----------------

    @app.get("/alerts")
    def list_alerts(limit: int = Query(20, ge=1, le=200)):
        """Recent CPU alerts and the rules that trigger them (the webhook URL is never returned)."""
        c = conn()
        try:
            items = db.recent_alerts(c, limit)
        finally:
            c.close()
        return {"rules": {"enabled": settings.alerts_enabled, "cpu_percent": settings.alert_cpu,
                          "minutes": settings.alert_minutes, "cooldown_minutes": settings.alert_cooldown_minutes,
                          "discord_configured": any(isinstance(n, DiscordNotifier) for n in notifiers)},
                "alerts": items}

    @app.post("/alerts/test")
    def test_alert():
        """Send a test notification through every configured channel."""
        a, sent, errors = Alert(int(time.time()), "Test alert", 0.0, 0.0, test=True), 0, []
        for n in list(notifiers):
            try:
                getattr(n, "send", n)(a)
                sent += 1
            except Exception as exc:
                errors.append(str(exc))
        return {"sent": sent, "errors": errors}

    # ---------------- startup programs ----------------

    @app.get("/startup")
    def startup_programs():
        """Programs set to start with the computer, and whether each is running now."""
        running = {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}
        return {"items": startup.list_startup_items(running)}

    # ---------------- health ----------------

    @app.get("/health")
    def health(request: Request):
        col = request.app.state.collector
        age = None if col.last_tick_at is None else round(time.time() - col.last_tick_at, 1)
        alive = col.is_alive()
        if not alive or col.last_error:
            status = "degraded"
        elif age is None:
            status = "starting"
        else:
            status = "ok" if age < settings.interval * 3 else "degraded"
        c = conn()
        try:
            rows = c.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
        finally:
            c.close()
        size = os.path.getsize(settings.db_path) / (1024 * 1024) if os.path.exists(settings.db_path) else 0
        return {
            "status": status,
            "collector_running": alive,
            "interval_seconds": settings.interval,
            "last_sample_age_seconds": age,
            "last_tick_duration_ms": None if col.last_tick_seconds is None else round(col.last_tick_seconds * 1000, 1),
            "last_error": col.last_error,
            "monitor_overhead": col.overhead(),
            "sample_rows": rows,
            "db_size_mb": round(size, 2),
            "retention_days": settings.retention_days,
        }

    return app


settings = Settings.from_env()
app = create_app(settings)

if __name__ == "__main__":
    import sys
    import uvicorn
    if sys.stdout is None or sys.stderr is None:
        # Started with pythonw (no console), e.g. at login: write logs to a file instead.
        log = open(Path(__file__).parent / "tracker.log", "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = log
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host=settings.host, port=settings.port)  # 127.0.0.1 only
