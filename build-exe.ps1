# Builds BackgroundAppsTracker.exe and puts a shortcut on your Desktop.
# Run from the project folder (virtual environment must exist):  .\build-exe.ps1
$ErrorActionPreference = "Stop"
$venv = Join-Path $PSScriptRoot ".venv\Scripts"
if (-not (Test-Path "$venv\python.exe")) { throw "Create the virtual environment first (see README)." }

& "$venv\pip.exe" install -r requirements-desktop.txt
& "$venv\pyinstaller.exe" --noconfirm --windowed --name BackgroundAppsTracker `
    --icon icon.ico --add-data "static;static" --add-data "icon.ico;." `
    --collect-submodules uvicorn --hidden-import pystray._win32 desktop.py
if ($LASTEXITCODE -ne 0) { throw "Build failed." }

$exe = Join-Path $PSScriptRoot "dist\BackgroundAppsTracker\BackgroundAppsTracker.exe"
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Background Apps Tracker.lnk"
$sc = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$sc.TargetPath = $exe; $sc.WorkingDirectory = Split-Path $exe; $sc.IconLocation = $exe
$sc.Save()
Write-Host "Done. Double-click 'Background Apps Tracker' on your Desktop."
