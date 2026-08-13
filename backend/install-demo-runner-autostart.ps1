$ErrorActionPreference = "Stop"

$taskName = "ForexAI Demo Learning Runner"
$workerScript = Join-Path $PSScriptRoot "run-demo-worker-autostart.ps1"
$powerShell = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"

if (-not (Test-Path -LiteralPath $workerScript)) {
    throw "Worker startup script was not found: $workerScript"
}

$action = New-ScheduledTaskAction `
    -Execute $powerShell `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$workerScript`"" `
    -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Keeps the Forex AI DEMO worker available for the phone Start/Pause control." `
    -Force | Out-Null

Write-Host "Installed: $taskName"
Write-Host "The runner will start automatically at Windows sign-in."
