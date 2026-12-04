import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import startup

def test_parse_command_variants():
    assert startup.parse_command('"C:\\Program Files\\App\\app.exe" --min') == "C:\\Program Files\\App\\app.exe"
    assert startup.parse_command("C:\\Program Files\\App\\app.exe /silent") == "C:\\Program Files\\App\\app.exe"
    assert startup.parse_command("C:\\tools\\x.exe") == "C:\\tools\\x.exe"
    assert startup.parse_command("notepad") == "notepad"
    assert startup.parse_command("") is None

def test_exe_name_is_lowercase_basename():
    assert startup.exe_name('"C:\\A B\\Discord.EXE" --start') == "discord.exe"
    assert startup.exe_name("/usr/bin/foo --x") == "foo"

def test_is_enabled_flag():
    assert startup.is_enabled(None) and startup.is_enabled(b"\x02\x00") and startup.is_enabled(b"\x06\x00")
    assert not startup.is_enabled(b"\x03\x00")

def test_linux_autostart_and_running_match(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    d = tmp_path / ".config" / "autostart"; d.mkdir(parents=True)
    (d / "sync.desktop").write_text("[Desktop Entry]\nName=Sync Tool\nExec=/usr/bin/synctool --tray\n")
    (d / "old.desktop").write_text("[Desktop Entry]\nName=Old\nExec=old\nHidden=true\n")
    items = startup.list_startup_items({"synctool"})
    assert [i["name"] for i in items] == ["Sync Tool", "Old"]          # enabled first
    assert items[0]["enabled"] and items[0]["running"] is True
    assert not items[1]["enabled"] and items[1]["running"] is False

def test_no_autostart_folder_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert startup.list_startup_items() == []
