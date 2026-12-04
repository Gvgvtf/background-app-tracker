import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
import db

NOW = 1_800_000_000


@pytest.fixture
def conn(tmp_path):
    path = str(tmp_path / "t.db")
    db.init(path)
    c = db.connect(path)
    # 4 ticks, 10s apart. chrome: 3 helpers already summed per tick; code: only in tick 0.
    for i in range(4):
        apps = [("chrome.exe", 20.0, 1000.0), ("game.exe", 5.0, 3000.0)]
        if i == 0:
            apps.append(("code.exe", 40.0, 500.0))
        db.insert_tick(c, NOW + i * 10, apps, {"cpu_percent": 30, "ram_percent": 60, "disk_percent": 50})
    yield c
    c.close()


def test_top_by_cpu_averages_over_all_ticks(conn):
    top = db.top_apps(conn, NOW, NOW + 30, "cpu")
    assert top[0]["name"] == "chrome.exe"
    code = next(a for a in top if a["name"] == "code.exe")
    assert code["avg_cpu"] == 10.0      # 40 in 1 of 4 ticks -> burst not overstated
    assert code["peak_cpu"] == 40.0


def test_top_by_ram(conn):
    assert db.top_apps(conn, NOW, NOW + 30, "ram")[0]["name"] == "game.exe"


def test_window_and_empty(conn):
    assert db.top_apps(conn, NOW + 1000, NOW + 2000) == []
    only_last = db.top_apps(conn, NOW + 30, NOW + 30)
    assert {a["name"] for a in only_last} == {"chrome.exe", "game.exe"}


def test_history_buckets_and_case_insensitive(conn):
    bucket, pts = db.app_history(conn, "CHROME.EXE", NOW, NOW + 30, 10, bucket_seconds=20)
    assert bucket == 20 and len(pts) >= 2
    assert all(p["avg_cpu"] == 20.0 for p in pts)
    assert db.app_exists(conn, "Chrome.exe") and not db.app_exists(conn, "nope.exe")


def test_cleanup_deletes_old_only(conn):
    removed = db.cleanup(conn, NOW + 20)
    assert removed == 3 + 2          # tick0 (3 rows) + tick1 (2 rows)
    assert db.count_ticks(conn, 0, NOW + 100) == 2


def test_slow_moment_context(conn):
    id_ = db.add_slow_moment(conn, NOW + 5, "lag")
    ctx = db.moment_context(conn, id_, NOW + 5, "lag", window=30)
    assert ctx["note"] == "lag" and ctx["top_cpu"][0]["name"] == "chrome.exe"
    assert ctx["system"]["cpu_percent"] == 30
    assert len(db.slow_moments_with_context(conn)) == 1


def test_alerts_stored_listed_and_cleaned(conn):
    db.add_alert(conn, NOW, "chrome.exe", 86.44, 5.02)
    db.add_alert(conn, NOW + 100, "game.exe", 91.0, 6.0)
    a = db.recent_alerts(conn)
    assert [x["name"] for x in a] == ["game.exe", "chrome.exe"] and a[1]["avg_cpu"] == 86.4
    db.cleanup(conn, NOW + 50)
    assert [x["name"] for x in db.recent_alerts(conn)] == ["game.exe"]
