import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from config import Settings

def clear(monkeypatch):
    import os
    for k in list(os.environ):
        if k.startswith("MONITOR_"): monkeypatch.delenv(k)

def test_defaults_match_plan(tmp_path, monkeypatch):
    clear(monkeypatch); monkeypatch.setenv("MONITOR_DB", str(tmp_path / "m.db"))
    s = Settings.from_env()
    assert (s.host, s.interval, s.retention_days, s.alert_cpu, s.alert_minutes) == ("127.0.0.1", 10.0, 14, 80.0, 5.0)
    assert s.alerts_enabled and s.discord_webhook == ""

def test_config_json_then_env_override(tmp_path, monkeypatch):
    clear(monkeypatch); monkeypatch.setenv("MONITOR_DB", str(tmp_path / "m.db"))
    (tmp_path / "config.json").write_text(json.dumps({"alert_cpu": 60, "alert_minutes": 2, "alerts_enabled": False}))
    s = Settings.from_env()
    assert (s.alert_cpu, s.alert_minutes, s.alerts_enabled) == (60.0, 2.0, False)
    monkeypatch.setenv("MONITOR_ALERT_CPU", "70"); monkeypatch.setenv("MONITOR_ALERTS_ENABLED", "true")
    s = Settings.from_env()
    assert s.alert_cpu == 70.0 and s.alerts_enabled and s.alert_minutes == 2.0

def test_bad_config_json_is_ignored(tmp_path, monkeypatch):
    clear(monkeypatch); monkeypatch.setenv("MONITOR_DB", str(tmp_path / "m.db"))
    (tmp_path / "config.json").write_text("{not json")
    assert Settings.from_env().alert_cpu == 80.0

def test_host_is_never_configurable(tmp_path, monkeypatch):
    clear(monkeypatch); monkeypatch.setenv("MONITOR_DB", str(tmp_path / "m.db")); monkeypatch.setenv("MONITOR_HOST", "0.0.0.0")
    (tmp_path / "config.json").write_text(json.dumps({"host": "0.0.0.0"}))
    assert Settings.from_env().host == "127.0.0.1"
