"""Desktop app: runs the tracker and shows the dashboard in its own window, with a tray icon.

  python desktop.py               window + tray icon
  python desktop.py --background  tray icon only (used when starting at login)

Closing the window hides it; tracking continues. Quit from the tray icon to stop tracking.
"""
import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pystray
import uvicorn
import webview
from PIL import Image

from alerts import format_message
from config import Settings
from main import create_app

APP_NAME = "Background Apps Tracker"
FROZEN = getattr(sys, "frozen", False)  # True when running as the built .exe


def bundle_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent))


def data_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    d = base / "BackgroundAppsTracker"
    d.mkdir(parents=True, exist_ok=True)
    return d


def port_in_use(host: str, port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def main() -> None:
    if FROZEN:
        os.environ.setdefault("MONITOR_DB", str(data_dir() / "monitor.db"))  # survives updates
    settings = Settings.from_env()  # also reads config.json next to the database
    if FROZEN:
        logging.basicConfig(filename=data_dir() / "tracker.log", level=logging.INFO)
    else:
        logging.basicConfig(level=logging.INFO)

    url = f"http://{settings.host}:{settings.port}/"
    background = "--background" in sys.argv

    # Already running (e.g. started at login): just open a window onto it.
    if port_in_use(settings.host, settings.port):
        if not background:
            webview.create_window(APP_NAME, url, width=1200, height=850, min_size=(480, 600))
            webview.start()
        return

    notifiers: list = []  # the tray notification is added below, once the icon exists
    server = uvicorn.Server(uvicorn.Config(create_app(settings, notifiers), host=settings.host,
                                           port=settings.port, log_config=None))
    server_thread = threading.Thread(target=server.run, name="server", daemon=True)
    server_thread.start()
    for _ in range(100):  # wait up to 10 s for the server
        if server.started:
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("The tracker server did not start. See tracker.log.")

    state = {"quitting": False}
    window = webview.create_window(APP_NAME, url, width=1200, height=850,
                                   min_size=(480, 600), hidden=background)

    def on_closing():
        if state["quitting"]:
            return True
        window.hide()  # keep tracking in the background
        return False

    window.events.closing += on_closing

    def show(icon=None, item=None):
        window.show()

    def quit_app(icon, item):
        state["quitting"] = True
        icon.stop()
        server.should_exit = True
        window.destroy()

    icon = pystray.Icon(
        "BackgroundAppsTracker", Image.open(bundle_dir() / "icon.ico"), APP_NAME,
        menu=pystray.Menu(
            pystray.MenuItem("Open dashboard", show, default=True),
            pystray.MenuItem("Quit (stops tracking)", quit_app),
        ),
    )
    icon.run_detached()
    notifiers.append(lambda alert: icon.notify(format_message(alert)[1], format_message(alert)[0]))
    webview.start()  # blocks until the window is destroyed (Quit)

    server.should_exit = True
    server_thread.join(timeout=5)


if __name__ == "__main__":
    main()
