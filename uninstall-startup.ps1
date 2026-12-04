# Stops Background Apps Tracker and removes it from Windows startup.
$taskName = "BackgroundAppsTracker"
Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
Write-Host "Removed. The tracker will no longer start at login."
