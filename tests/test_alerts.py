import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
import alerts
from alerts import Alert, AlertTracker, DiscordNotifier

def hot(cpu=90.0, name="chrome.exe"):
    return [(name, cpu, 500.0), ("idle.exe", 1.0, 50.0)]

def run(tracker, start, seconds, apps_fn, step=10):
    fired = []
    for t in range(start, start + seconds + 1, step):
        fired += tracker.update(t, apps_fn(t))
    return fired

def test_fires_only_after_duration():
    t = AlertTracker(80, 300, 1800)
    assert run(t, 0, 290, lambda _: hot()) == []
    f = t.update(300, hot())
    assert len(f) == 1 and f[0].name == "chrome.exe" and f[0].minutes == 5.0 and f[0].avg_cpu == 90.0

def test_exact_threshold_counts_and_below_does_not():
    assert run(AlertTracker(80, 60, 1800), 0, 60, lambda _: hot(80.0))
    assert not run(AlertTracker(80, 60, 1800), 0, 600, lambda _: hot(79.9))

def test_dip_below_resets_streak():
    t = AlertTracker(80, 300, 1800)
    run(t, 0, 200, lambda _: hot())
    t.update(210, hot(10))                      # dips: streak over
    assert run(t, 220, 280, lambda _: hot()) == []   # only 280 s since restart
    assert t.update(520, hot())                  # 300 s since restart: fires

def test_cooldown_prevents_repeats_then_allows_again():
    t = AlertTracker(80, 60, 600)
    assert len(run(t, 0, 60, lambda _: hot())) == 1
    assert run(t, 70, 500, lambda _: hot()) == []     # still hot, in cooldown
    assert len(run(t, 580, 100, lambda _: hot())) >= 1

def test_gap_in_samples_resets_streak():
    t = AlertTracker(80, 300, 1800, max_gap=30)
    run(t, 0, 200, lambda _: hot())
    assert t.update(1000, hot()) == []          # machine was asleep; start over
    assert run(t, 1010, 280, lambda _: hot()) == []   # 290 s since the restart: not yet
    assert t.update(1300, hot())                # 300 s of continuous samples: fires

def test_apps_tracked_independently_and_average_is_reported():
    t = AlertTracker(80, 100, 1800)
    f = run(t, 0, 100, lambda ts: [("a.exe", 100.0 if ts < 50 else 80.0, 1), ("b.exe", 85.0, 1)])
    assert {a.name for a in f} == {"a.exe", "b.exe"}
    a = next(x for x in f if x.name == "a.exe")
    assert 80 < a.avg_cpu < 100

def test_messages():
    title, body = alerts.format_message(Alert(0, "chrome.exe", 86.4, 5.0))
    assert "chrome.exe" in title and "86%" in body and "5 minutes" in body
    assert alerts.format_message(Alert(0, "x", 0, 0, test=True))[0] == "Test alert"

def test_discord_url_validation():
    DiscordNotifier("https://discord.com/api/webhooks/1/abc")
    for bad in ("http://discord.com/api/webhooks/1/a", "https://evil.example/api/webhooks/1/a", ""):
        with pytest.raises(ValueError):
            DiscordNotifier(bad)

def test_discord_payload_never_pings_and_send_posts_json(monkeypatch):
    p = alerts.discord_payload(Alert(0, "@everyone.exe", 90, 5))
    assert p["allowed_mentions"] == {"parse": []}
    seen = {}
    class R:
        def close(self): pass
    def fake(req, timeout):
        seen.update(url=req.full_url, body=json.loads(req.data), ua=req.get_header("User-agent"))
        return R()
    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake)
    DiscordNotifier("https://discord.com/api/webhooks/1/abc").send(Alert(0, "chrome.exe", 90, 5))
    assert seen["url"].endswith("/1/abc") and "chrome.exe" in seen["body"]["content"] and seen["ua"]
