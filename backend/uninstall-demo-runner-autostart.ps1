$ErrorActionPreference = "Stop"

$taskName = "ForexAI Demo Learning Runner"

# Stopping the task kills the supervisor; its kill-on-close job object
# takes the runner down with it, so nothing keeps trading unattended.
Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
Write-Host "Removed: $taskName"
