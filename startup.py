"""List programs configured to start with the computer (Windows, plus basic Linux/macOS)."""
import ntpath
import os
import re
import sys
from pathlib import Path

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"


def parse_command(cmd: str) -> str | None:
    """Pull the program path out of a startup command line."""
    cmd = (cmd or "").strip()
    if not cmd:
        return None
    if cmd.startswith('"'):
        end = cmd.find('"', 1)
        return cmd[1:end] if end > 0 else cmd[1:]
    m = re.match(r"(.+?\.(?:exe|bat|cmd|com|lnk|msi))(?=\s|$)", cmd, re.I)
    return m.group(1) if m else cmd.split()[0]


def exe_name(cmd: str) -> str | None:
    path = parse_command(cmd)
    return ntpath.basename(path).lower() if path else None


def is_enabled(blob: bytes | None) -> bool:
    """Windows StartupApproved flag: first byte 02/06 = enabled, 03 = disabled."""
    return True if not blob else not (blob[0] & 1)


def _windows_items() -> list[dict]:
    import winreg

    def values(hive, path):
        try:
            with winreg.OpenKey(hive, path) as k:
                i, out = 0, []
                while True:
                    try:
                        out.append(winreg.EnumValue(k, i)[:2])
                        i += 1
                    except OSError:
                        return out
        except OSError:
            return []

    items = []
    H, L = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
    reg = [(H, RUN, APPROVED + r"\Run", "Registry (current user)"),
           (L, RUN, APPROVED + r"\Run", "Registry (all users)"),
           (L, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", APPROVED + r"\Run32",
            "Registry (all users, 32-bit)")]
    for hive, run_path, appr_path, source in reg:
        approved = dict(values(hive, appr_path))
        for name, data in values(hive, run_path):
            items.append({"name": name, "command": str(data), "source": source,
                          "enabled": is_enabled(approved.get(name))})
    folders = [(H, Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup",
                "Startup folder (current user)"),
               (L, Path(os.environ.get("PROGRAMDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\StartUp",
                "Startup folder (all users)")]
    for hive, folder, source in folders:
        approved = dict(values(hive, APPROVED + r"\StartupFolder"))
        if folder.is_dir():
            for f in sorted(folder.iterdir()):
                if f.name.lower() != "desktop.ini":
                    items.append({"name": f.stem, "command": str(f), "source": source,
                                  "enabled": is_enabled(approved.get(f.name)), "no_match": True})
    return items


def _linux_items() -> list[dict]:
    items, folder = [], Path.home() / ".config" / "autostart"
    if folder.is_dir():
        for f in sorted(folder.glob("*.desktop")):
            kv = {}
            for line in f.read_text(errors="ignore").splitlines():
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    kv.setdefault(k.strip(), v.strip())
            off = kv.get("Hidden", "").lower() == "true" or kv.get("X-GNOME-Autostart-enabled", "").lower() == "false"
            items.append({"name": kv.get("Name", f.stem), "command": kv.get("Exec", ""),
                          "source": "Autostart folder", "enabled": not off})
    return items


def _mac_items() -> list[dict]:
    folder = Path.home() / "Library" / "LaunchAgents"
    return [{"name": f.stem, "command": str(f), "source": "LaunchAgents", "enabled": True, "no_match": True}
            for f in sorted(folder.glob("*.plist"))] if folder.is_dir() else []


def list_startup_items(running_names: set[str] | None = None) -> list[dict]:
    """running_names: lower-case process names, used to mark what is running right now."""
    if sys.platform == "win32":
        raw = _windows_items()
    elif sys.platform == "darwin":
        raw = _mac_items()
    else:
        raw = _linux_items()
    running_names = running_names or set()
    for it in raw:
        name = None if it.pop("no_match", False) else exe_name(it["command"])
        it["running"] = None if name is None else name in running_names
    return sorted(raw, key=lambda i: (not i["enabled"], i["name"].lower()))
