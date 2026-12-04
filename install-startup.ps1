# Registers Background Apps Tracker to start automatically when you log in to Windows.
# Run from the project folder:  .\install-startup.ps1
$ErrorActionPreference = "Stop"
$taskName = "BackgroundAppsTracker"
$exe  = Join-Path $PSScriptRoot "dist\BackgroundAppsTracker\BackgroundAppsTracker.exe"
if (Test-Path $exe) {
    # Desktop app built: start it at login in the tray, without opening a window.
    $action = New-ScheduledTaskAction -Execute $exe -Argument "--background" -WorkingDirectory (Split-Path $exe)
} else {
    $py   = Join-Path $PSScriptRoot ".venv\Scripts\pythonw.exe"   # pythonw = no console window
    $main = Join-Path $PSScriptRoot "main.py"
    if (-not (Test-Path $py))   { throw "Not found: $py. Create the virtual environment first (see README)." }
    $action = New-ScheduledTaskAction -Execute $py -Argument "`"$main`"" -WorkingDirectory $PSScriptRoot
}
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
  -Description "Background Apps Tracker (local, 127.0.0.1:8765)" -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
Write-Host "Installed. It is running now and will start at every login."
Write-Host "Open http://127.0.0.1:8765/ or use the Desktop shortcut / tray icon."
