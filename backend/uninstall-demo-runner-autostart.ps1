$ErrorActionPreference = "Stop"

$taskName = "ForexAI Demo Learning Runner"
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
Write-Host "Removed: $taskName"
