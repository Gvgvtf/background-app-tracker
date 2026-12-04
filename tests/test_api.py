import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient
from config import Settings
from main import create_app


def test_api_end_to_end(tmp_path):
    s = Settings(db_path=str(tmp_path / "api.db"), interval=0.5, min_cpu=0, min_ram_mb=0)
    with TestClient(create_app(s)) as client:
        time.sleep(1.8)  # let a couple of ticks land
        h = client.get("/health").json()
        assert h["status"] == "ok" and h["sample_rows"] > 0

        now = client.get("/processes/now?metric=ram&limit=3").json()
        assert len(now["apps"]) == 3

        top = client.get("/processes/top?hours=1&metric=cpu").json()
        assert top["apps"]
        name = top["apps"][0]["name"]
        hist = client.get(f"/processes/{name}/history?hours=1").json()
        assert hist["points"]
        assert client.get("/processes/definitely-not-real.exe/history").status_code == 404

        sysr = client.get("/system").json()
        assert 0 <= sysr["ram_percent"] <= 100 and "battery_percent" in sysr
        assert client.get("/system/history?hours=1").json()["points"]

        r = client.post("/slow-moments", json={"note": "felt laggy"})
        assert r.status_code == 201 and r.json()["top_cpu"]
        assert client.get("/slow-moments").json()["moments"][0]["note"] == "felt laggy"
        assert client.get("/processes/top?hours=0").status_code == 422


def test_alerts_fire_and_notify_through_api(tmp_path):
    got = []
    s = Settings(db_path=str(tmp_path / "al.db"), interval=0.5, min_cpu=0, min_ram_mb=0,
                 alert_cpu=0.0, alert_minutes=0.0)   # everything counts as "high", instantly
    with TestClient(create_app(s, notifiers=[got.append])) as client:
        for _ in range(40):
            d = client.get("/alerts").json()
            if d["alerts"]:
                break
            time.sleep(0.5)
        assert d["alerts"] and got and d["rules"]["cpu_percent"] == 0.0
        assert d["rules"]["discord_configured"] is False and "webhook" not in str(d).lower()
        assert client.post("/alerts/test").json()["sent"] == 1 and got[-1].test
        st = client.get("/startup").json()
        assert isinstance(st["items"], list)


def test_alerts_disabled_and_no_channel(tmp_path):
    s = Settings(db_path=str(tmp_path / "off.db"), interval=0.5, alerts_enabled=False, alert_cpu=0.0, alert_minutes=0.0)
    with TestClient(create_app(s)) as client:
        time.sleep(1.6)
        d = client.get("/alerts").json()
        assert d["alerts"] == [] and d["rules"]["enabled"] is False
        assert client.post("/alerts/test").json() == {"sent": 0, "errors": []}
