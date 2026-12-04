# Background Apps Tracker

Samples per-process CPU and RAM every 10 s, stores history in SQLite, and serves it over a
local REST API so you can answer "what was slowing my PC yesterday afternoon?" in one request.

## Setup
```
python -m venv .venv
.venv\Scripts\activate        # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python main.py
```
Docs (try the endpoints): http://127.0.0.1:8765/docs. The server binds to 127.0.0.1 only.

## Dashboard
Open **http://127.0.0.1:8765/** after starting the server. It shows live system meters, the top apps
(ranked by CPU or memory over 1 hour to 7 days), a history chart for any app you select, whole-computer
CPU and memory over time.

Accessibility: semantic landmarks and a skip link, full keyboard use with visible focus, labelled
form controls, native `<meter>` elements, light and dark themes that follow the system setting,
information never carried by colour alone (charts use solid vs dashed lines, values are always shown
as text), every chart has a text description plus a "Show this chart as a table" alternative, and
auto-refresh can be turned off.

## Endpoints
| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/processes/now?metric=cpu\|ram&limit=10` | Top apps right now |
| GET | `/processes/top?hours=24&metric=cpu&limit=10` | Worst offenders over a window |
| GET | `/processes/{name}/history?hours=24&bucket_seconds=` | One app over time |
| GET | `/system` | Live CPU, RAM, disk, battery |
| GET | `/system/history?hours=24` | Stored system-wide samples (extra) |
| POST | `/slow-moments` `{"note": "...", "at": optional ISO time}` | Flag a slow moment; response shows what was running |
| GET | `/slow-moments` | All flagged moments, each matched to the top apps around then |
| GET | `/health` | Collector status, last sample age, the monitor's own CPU/RAM |

`/processes/top`, `/history` and `/system/history` also accept `start` and `end` (ISO, local time
if no zone) which override `hours`:
```
curl "http://127.0.0.1:8765/processes/top?start=2026-12-03T13:00&end=2026-12-03T18:00&metric=cpu"
```

## How it behaves
- Same-named processes (e.g. Chrome helpers) are summed into one app per sample.
- CPU is a share of the whole machine (per-process % divided by core count), to match Task Manager.
- RAM is resident memory (RSS / working set), which can differ slightly from Task Manager's "Memory" column.
- Averages are taken over *all* sampling ticks in the window, so a short burst isn't overstated.
- Apps under 0.1% CPU **and** 20 MB RAM are not stored, to keep the DB small.
- Rows older than 14 days are deleted hourly. Slow-moment notes are kept.
- Processes that deny access are skipped. The first CPU reading is discarded (priming pass).

## Desktop app (Windows)
Runs as a normal app: its own window, a Desktop shortcut, and a tray icon. Closing the window hides it
and tracking continues; use the tray icon's **Quit** to stop tracking.
```
.\.venv\Scripts\pip install -r requirements-desktop.txt
python desktop.py            # try it first
.\build-exe.ps1             # build BackgroundAppsTracker.exe + Desktop shortcut
```
The built app stores its data in `%LOCALAPPDATA%\BackgroundAppsTracker` (database and `tracker.log`).

## Run automatically at login (Windows)
Do this once, from the project folder in PowerShell, after the virtual environment is set up:
```
.\install-startup.ps1
```
If you built the desktop app, it starts in the tray at login (no window). Otherwise the server starts
with no console window and the dashboard is at http://127.0.0.1:8765/. Logs go to `tracker.log`. To stop it for good, run
`.\uninstall-startup.ps1`. If you get "Access is denied", run PowerShell as Administrator once.

## Config (env vars)
`MONITOR_DB`, `MONITOR_PORT` (8765), `MONITOR_INTERVAL` (10), `MONITOR_RETENTION_DAYS` (14),
`MONITOR_MIN_CPU`, `MONITOR_MIN_RAM_MB`.

## Tests
`python -m pytest` (query logic + an end-to-end API test).

## Not included yet
Alerts and startup-program tracking (Phase 4), macOS/Linux run-at-login (launchd/systemd).
