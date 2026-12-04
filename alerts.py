"""Alerts: notify when an app keeps the CPU high for a while.

AlertTracker is pure logic (no I/O) so it is easy to test. Notifiers are plain callables
that take an Alert: the desktop app adds a tray notification, and a Discord webhook can be set.
"""
import json
import logging
import threading
import urllib.request
from dataclasses import dataclass

log = logging.getLogger("monitor.alerts")

DISCORD_PREFIXES = ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")


@dataclass
class Alert:
    ts: int
    name: str
    avg_cpu: float
    minutes: float
    test: bool = False


class AlertTracker:
    """Fires once per app when its CPU has stayed at or above the threshold for `duration` seconds."""

    def __init__(self, cpu_threshold: float = 80.0, duration: float = 300, cooldown: float = 1800,
                 max_gap: float | None = None):
        self.cpu_threshold, self.duration, self.cooldown, self.max_gap = cpu_threshold, duration, cooldown, max_gap
        self._runs: dict[str, dict] = {}
        self._last_alert: dict[str, int] = {}
        self._last_ts: int | None = None

    def update(self, ts: int, apps) -> list[Alert]:
        """apps: iterable of (name, cpu_percent, ram_mb) for one sampling tick."""
        if self.max_gap and self._last_ts is not None and ts - self._last_ts > self.max_gap:
            self._runs.clear()  # samples were missed (sleep, stall): a streak is no longer continuous
        self._last_ts = ts
        hot = {name: cpu for name, cpu, _ in apps if cpu >= self.cpu_threshold}
        for name in [n for n in self._runs if n not in hot]:
            del self._runs[name]  # dropped below the threshold: streak is over
        fired = []
        for name, cpu in hot.items():
            run = self._runs.setdefault(name, {"start": ts, "sum": 0.0, "n": 0})
            run["sum"] += cpu
            run["n"] += 1
            long_enough = ts - run["start"] >= self.duration
            cooled = name not in self._last_alert or ts - self._last_alert[name] >= self.cooldown
            if long_enough and cooled:
                fired.append(Alert(ts, name, run["sum"] / run["n"], (ts - run["start"]) / 60))
                self._last_alert[name] = ts
        return fired


def format_message(a: Alert) -> tuple[str, str]:
    if a.test:
        return "Test alert", "Background Apps Tracker can reach you here."
    return (f"High CPU: {a.name}",
            f"{a.name} has averaged {a.avg_cpu:.0f}% of your CPU for {a.minutes:.0f} minutes.")


def discord_payload(a: Alert) -> dict:
    title, body = format_message(a)
    # allowed_mentions: an app name can never ping anyone
    return {"content": f"**{title}**\n{body}", "allowed_mentions": {"parse": []}}


class DiscordNotifier:
    def __init__(self, url: str):
        if not url.startswith(DISCORD_PREFIXES):
            raise ValueError("Discord webhook URL must start with https://discord.com/api/webhooks/")
        self._url = url

    def send(self, a: Alert) -> None:
        """Synchronous send; raises on failure (used by the test button)."""
        req = urllib.request.Request(
            self._url, data=json.dumps(discord_payload(a)).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "BackgroundAppsTracker/1.0"})
        urllib.request.urlopen(req, timeout=10).close()

    def __call__(self, a: Alert) -> None:
        def run():
            try:
                self.send(a)
            except Exception as exc:  # never break sampling because Discord is down
                log.warning("Discord alert failed: %s", exc)
        threading.Thread(target=run, daemon=True).start()
