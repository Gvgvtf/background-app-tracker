"""Background sampler: one thread, one pass over all processes every `interval` seconds."""
import logging
import os
import threading
import time
from pathlib import Path

import psutil

import db
from alerts import AlertTracker
from config import Settings

log = logging.getLogger("monitor.collector")
CORES = psutil.cpu_count() or 1
_SKIP_NAMES = {"System Idle Process"}  # Windows: idle time, not a real consumer


def system_snapshot(cpu_interval: float | None = None) -> dict:
    """Overall CPU / RAM / disk / battery."""
    snap = {
        "cpu_percent": psutil.cpu_percent(interval=cpu_interval),
        "ram_percent": psutil.virtual_memory().percent,
        "disk_percent": None,
        "battery_percent": None,
    }
    try:
        snap["disk_percent"] = psutil.disk_usage(Path.home().anchor or "/").percent
    except OSError:
        pass
    sensors = getattr(psutil, "sensors_battery", None)
    batt = sensors() if sensors else None
    if batt is not None:
        snap["battery_percent"] = round(batt.percent, 1)
    return snap


def sample_apps(min_cpu: float = 0.0, min_ram_mb: float = 0.0) -> list[tuple[str, float, float]]:
    """Per-app (name, cpu%, ram_mb), with same-named processes summed.

    CPU is divided by core count so it matches Task Manager / Activity Monitor's
    share of the whole machine. Processes that deny access are skipped by psutil
    (their attrs come back as None). process_iter reuses Process objects between
    calls, which is what makes cpu_percent meaningful after the first (priming) pass.
    """
    agg: dict[str, list[float]] = {}
    for p in psutil.process_iter(["name", "cpu_percent", "memory_info"]):
        info = p.info
        name, mem = info.get("name"), info.get("memory_info")
        if not name or mem is None or name in _SKIP_NAMES:
            continue
        slot = agg.setdefault(name, [0.0, 0.0])
        slot[0] += (info.get("cpu_percent") or 0.0) / CORES
        slot[1] += mem.rss / (1024 * 1024)
    return [
        (n, round(c, 2), round(r, 1))
        for n, (c, r) in agg.items()
        if c >= min_cpu or r >= min_ram_mb
    ]


class Collector(threading.Thread):
    def __init__(self, settings: Settings, notifiers: list | None = None):
        super().__init__(name="collector", daemon=True)
        self.s = settings
        self.notifiers = notifiers if notifiers is not None else []  # callables taking an Alert
        self.tracker = AlertTracker(settings.alert_cpu, settings.alert_minutes * 60,
                                    settings.alert_cooldown_minutes * 60, max_gap=settings.interval * 3)
        self._stop_evt = threading.Event()
        self.latest: dict | None = None      # most recent tick, for /processes/now
        self.last_tick_at: float | None = None
        self.last_tick_seconds: float | None = None
        self.last_error: str | None = None
        self.ticks = 0
        self._self = psutil.Process(os.getpid())
        self._self.cpu_percent(None)

    def stop(self) -> None:
        self._stop_evt.set()

    def run(self) -> None:
        conn = db.connect(self.s.db_path)
        # Prime counters; the first reading of cpu_percent is always 0.0 and is discarded.
        psutil.cpu_percent(None)
        sample_apps()
        last_cleanup = 0.0
        while not self._stop_evt.wait(self.s.interval):
            t0 = time.perf_counter()
            try:
                ts = int(time.time())
                apps = sample_apps(self.s.min_cpu, self.s.min_ram_mb)
                system = system_snapshot()
                db.insert_tick(conn, ts, apps, system)
                self.latest = {"ts": ts, "apps": apps, "system": system}
                if self.s.alerts_enabled:
                    for alert in self.tracker.update(ts, apps):
                        db.add_alert(conn, alert.ts, alert.name, alert.avg_cpu, alert.minutes)
                        self._notify(alert)
                self.last_tick_at = time.time()
                self.ticks += 1
                self.last_error = None
                if time.time() - last_cleanup >= self.s.cleanup_every:
                    cutoff = int(time.time() - self.s.retention_days * 86400)
                    removed = db.cleanup(conn, cutoff)
                    last_cleanup = time.time()
                    log.info("cleanup removed %d old rows", removed)
            except Exception as exc:  # never let the thread die silently
                self.last_error = repr(exc)
                log.exception("collector tick failed")
            self.last_tick_seconds = time.perf_counter() - t0
        conn.close()

    def _notify(self, alert) -> None:
        for notify in list(self.notifiers):
            try:
                notify(alert)
            except Exception:
                log.exception("notifier failed")

    def overhead(self) -> dict:
        """The monitor's own cost: should stay around 1% CPU and a small footprint."""
        return {
            "cpu_percent": round(self._self.cpu_percent(None) / CORES, 2),
            "ram_mb": round(self._self.memory_info().rss / (1024 * 1024), 1),
        }
