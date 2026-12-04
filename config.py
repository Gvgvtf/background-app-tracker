"""Settings, overridable with environment variables (MONITOR_*)."""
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

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        env = os.environ.get
        return cls(
            db_path=env("MONITOR_DB", d.db_path),
            host="127.0.0.1",  # intentionally not configurable
            port=int(env("MONITOR_PORT", d.port)),
            interval=float(env("MONITOR_INTERVAL", d.interval)),
            retention_days=int(env("MONITOR_RETENTION_DAYS", d.retention_days)),
            cleanup_every=int(env("MONITOR_CLEANUP_EVERY", d.cleanup_every)),
            min_cpu=float(env("MONITOR_MIN_CPU", d.min_cpu)),
            min_ram_mb=float(env("MONITOR_MIN_RAM_MB", d.min_ram_mb)),
        )
