"""Settings, overridable with environment variables (MONITOR_*)."""
import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Settings:
    db_path: str = str(Path(__file__).parent / "monitor.db")
    host: str = "127.0.0.1"          # local-only: a process list reveals what I run
    port: int = 8765
    interval: float = 10.0           # seconds between samples
    retention_days: int = 14         # older rows are deleted automatically
    cleanup_every: int = 3600        # seconds between cleanup passes
    min_cpu: float = 0.1             # skip apps below BOTH thresholds to keep the DB small
    min_ram_mb: float = 20.0
    alerts_enabled: bool = True
    alert_cpu: float = 80.0          # % of the whole machine's CPU
    alert_minutes: float = 5.0       # how long it must stay above alert_cpu
    alert_cooldown_minutes: float = 30.0  # don't repeat the same app's alert sooner than this
    discord_webhook: str = ""        # optional; keep it secret (env var or config.json, never commit)

    @classmethod
    def from_env(cls) -> "Settings":
        """Environment variables win; then config.json next to the database; then defaults."""
        d = cls()
        env = os.environ.get
        db_path = env("MONITOR_DB", d.db_path)
        try:
            file_cfg = json.loads((Path(db_path).parent / "config.json").read_text(encoding="utf-8"))
            if not isinstance(file_cfg, dict):
                file_cfg = {}
        except (OSError, ValueError):
            file_cfg = {}

        def pick(var, key, default):
            v = env(var)
            return v if v not in (None, "") else file_cfg.get(key, default)

        off = ("0", "false", "no", "off", "")
        return cls(
            db_path=db_path,
            host="127.0.0.1",  # intentionally not configurable
            port=int(env("MONITOR_PORT", d.port)),
            interval=float(env("MONITOR_INTERVAL", d.interval)),
            retention_days=int(env("MONITOR_RETENTION_DAYS", d.retention_days)),
            cleanup_every=int(env("MONITOR_CLEANUP_EVERY", d.cleanup_every)),
            min_cpu=float(env("MONITOR_MIN_CPU", d.min_cpu)),
            min_ram_mb=float(env("MONITOR_MIN_RAM_MB", d.min_ram_mb)),
            alerts_enabled=str(pick("MONITOR_ALERTS_ENABLED", "alerts_enabled", True)).strip().lower() not in off,
            alert_cpu=float(pick("MONITOR_ALERT_CPU", "alert_cpu", d.alert_cpu)),
            alert_minutes=float(pick("MONITOR_ALERT_MINUTES", "alert_minutes", d.alert_minutes)),
            alert_cooldown_minutes=float(pick("MONITOR_ALERT_COOLDOWN_MINUTES", "alert_cooldown_minutes",
                                              d.alert_cooldown_minutes)),
            discord_webhook=str(pick("MONITOR_DISCORD_WEBHOOK", "discord_webhook", "")).strip(),
        )
