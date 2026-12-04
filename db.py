"""SQLite storage and all query logic (kept free of FastAPI so it is easy to test).

Timestamps are stored as integer epoch seconds. One row in `samples` is one app
(all processes with that name summed) at one sampling tick.
"""
import sqlite3
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    ts     INTEGER NOT NULL,
    name   TEXT    NOT NULL,
    cpu    REAL    NOT NULL,   -- percent of total machine CPU (like Task Manager)
    ram_mb REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_samples_ts      ON samples(ts);
CREATE INDEX IF NOT EXISTS idx_samples_name_ts ON samples(name COLLATE NOCASE, ts);

CREATE TABLE IF NOT EXISTS system_samples (
    ts              INTEGER PRIMARY KEY,
    cpu_percent     REAL,
    ram_percent     REAL,
    disk_percent    REAL,
    battery_percent REAL
);

CREATE TABLE IF NOT EXISTS alerts (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      INTEGER NOT NULL,
    name    TEXT    NOT NULL,
    avg_cpu REAL    NOT NULL,
    minutes REAL    NOT NULL
);

CREATE TABLE IF NOT EXISTS slow_moments (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    ts   INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
"""

METRIC_COLUMN = {"cpu": "cpu", "ram": "ram_mb"}


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def init(path: str) -> None:
    conn = connect(path)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


# ---------- writes ----------

def insert_tick(conn, ts: int, apps: list[tuple[str, float, float]], system: dict) -> None:
    conn.executemany(
        "INSERT INTO samples (ts, name, cpu, ram_mb) VALUES (?,?,?,?)",
        [(ts, n, c, r) for n, c, r in apps],
    )
    conn.execute(
        "INSERT OR REPLACE INTO system_samples VALUES (?,?,?,?,?)",
        (ts, system.get("cpu_percent"), system.get("ram_percent"),
         system.get("disk_percent"), system.get("battery_percent")),
    )
    conn.commit()


def cleanup(conn, cutoff_ts: int) -> int:
    """Delete samples older than cutoff. Slow-moment notes are kept (tiny, and hand-written)."""
    n = conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff_ts,)).rowcount
    conn.execute("DELETE FROM system_samples WHERE ts < ?", (cutoff_ts,))
    conn.execute("DELETE FROM alerts WHERE ts < ?", (cutoff_ts,))
    conn.commit()
    return n


def add_slow_moment(conn, ts: int, note: str) -> int:
    cur = conn.execute("INSERT INTO slow_moments (ts, note) VALUES (?,?)", (ts, note))
    conn.commit()
    return cur.lastrowid


def add_alert(conn, ts: int, name: str, avg_cpu: float, minutes: float) -> int:
    cur = conn.execute("INSERT INTO alerts (ts, name, avg_cpu, minutes) VALUES (?,?,?,?)",
                       (ts, name, round(avg_cpu, 1), round(minutes, 1)))
    conn.commit()
    return cur.lastrowid


# ---------- reads ----------

def recent_alerts(conn, limit: int = 20) -> list[dict]:
    rows = conn.execute("SELECT id, ts, name, avg_cpu, minutes FROM alerts ORDER BY ts DESC, id DESC LIMIT ?",
                        (limit,)).fetchall()
    return [{"id": r["id"], "ts": iso(r["ts"]), "name": r["name"], "avg_cpu": r["avg_cpu"],
             "minutes": r["minutes"]} for r in rows]


def count_ticks(conn, start: float, end: float) -> int:
    return conn.execute(
        "SELECT COUNT(DISTINCT ts) FROM samples WHERE ts BETWEEN ? AND ?", (start, end)
    ).fetchone()[0]


def top_apps(conn, start: float, end: float, metric: str = "cpu", limit: int = 10) -> list[dict]:
    """Worst offenders in a window. Averages are over ALL ticks in the window, so an app
    that was only heavy for a short burst is not overstated (absent ticks count as ~0)."""
    col = METRIC_COLUMN[metric]
    ticks = count_ticks(conn, start, end)
    if ticks == 0:
        return []
    rows = conn.execute(
        f"""SELECT name, SUM(cpu) AS cpu_sum, MAX(cpu) AS cpu_peak,
                   SUM(ram_mb) AS ram_sum, MAX(ram_mb) AS ram_peak, COUNT(*) AS n
            FROM samples WHERE ts BETWEEN ? AND ?
            GROUP BY name ORDER BY SUM({col}) DESC LIMIT ?""",
        (start, end, limit),
    ).fetchall()
    return [
        {
            "name": r["name"],
            "avg_cpu": round(r["cpu_sum"] / ticks, 2),
            "peak_cpu": round(r["cpu_peak"], 2),
            "avg_ram_mb": round(r["ram_sum"] / ticks, 1),
            "peak_ram_mb": round(r["ram_peak"], 1),
            "samples": r["n"],
        }
        for r in rows
    ]


def _bucket_size(start: float, end: float, interval: float, bucket_seconds: int | None) -> int:
    if bucket_seconds:
        return max(1, bucket_seconds)
    return max(int(interval), int((end - start) / 200))  # ~200 points max


def app_history(conn, name: str, start: float, end: float, interval: float,
                bucket_seconds: int | None = None) -> tuple[int, list[dict]]:
    b = _bucket_size(start, end, interval, bucket_seconds)
    rows = conn.execute(
        """SELECT (ts / ?) * ? AS bucket, AVG(cpu) AS cpu_avg, MAX(cpu) AS cpu_max,
                  AVG(ram_mb) AS ram_avg, MAX(ram_mb) AS ram_max
           FROM samples WHERE name = ? COLLATE NOCASE AND ts BETWEEN ? AND ?
           GROUP BY bucket ORDER BY bucket""",
        (b, b, name, start, end),
    ).fetchall()
    return b, [
        {"ts": iso(r["bucket"]), "avg_cpu": round(r["cpu_avg"], 2), "max_cpu": round(r["cpu_max"], 2),
         "avg_ram_mb": round(r["ram_avg"], 1), "max_ram_mb": round(r["ram_max"], 1)}
        for r in rows
    ]


def app_exists(conn, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM samples WHERE name = ? COLLATE NOCASE LIMIT 1", (name,)
    ).fetchone() is not None


def system_history(conn, start: float, end: float, interval: float,
                   bucket_seconds: int | None = None) -> tuple[int, list[dict]]:
    b = _bucket_size(start, end, interval, bucket_seconds)
    rows = conn.execute(
        """SELECT (ts / ?) * ? AS bucket, AVG(cpu_percent) c, MAX(cpu_percent) cm,
                  AVG(ram_percent) r, AVG(disk_percent) d, AVG(battery_percent) bat
           FROM system_samples WHERE ts BETWEEN ? AND ? GROUP BY bucket ORDER BY bucket""",
        (b, b, start, end),
    ).fetchall()
    rnd = lambda v: None if v is None else round(v, 1)
    return b, [
        {"ts": iso(r["bucket"]), "cpu_percent": rnd(r["c"]), "cpu_max": rnd(r["cm"]),
         "ram_percent": rnd(r["r"]), "disk_percent": rnd(r["d"]), "battery_percent": rnd(r["bat"])}
        for r in rows
    ]


def slow_moments_with_context(conn, limit: int = 50, window: int = 60, top_n: int = 5) -> list[dict]:
    """Each flagged moment, matched against what was running within +/- `window` seconds."""
    rows = conn.execute(
        "SELECT id, ts, note FROM slow_moments ORDER BY ts DESC LIMIT ?", (limit,)
    ).fetchall()
    return [moment_context(conn, r["id"], r["ts"], r["note"], window, top_n) for r in rows]


def moment_context(conn, id_: int, ts: int, note: str, window: int = 60, top_n: int = 5) -> dict:
    s, e = ts - window, ts + window
    sysrow = conn.execute(
        "SELECT cpu_percent, ram_percent, disk_percent FROM system_samples "
        "WHERE ts BETWEEN ? AND ? ORDER BY ABS(ts - ?) LIMIT 1", (s, e, ts)
    ).fetchone()
    return {
        "id": id_,
        "ts": iso(ts),
        "note": note,
        "system": dict(sysrow) if sysrow else None,
        "top_cpu": top_apps(conn, s, e, "cpu", top_n),
        "top_ram": top_apps(conn, s, e, "ram", top_n),
    }
