param(
    # S4U = "Run whether user is logged on or not" (no stored password):
    # starts at boot, survives logoff and closed windows. Needs an elevated
    # PowerShell. Interactive = only while you are signed in (no admin needed).
    [ValidateSet("S4U", "Interactive")]
    [string]$LogonType = "S4U",

    # Interpreter for the supervisor. Default: FOREX_PYTHON from
    # .env.production-worker, else .venv\Scripts\python.exe.
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"

$taskName = "ForexAI Demo Learning Runner"
$workerScript = Join-Path $PSScriptRoot "run-demo-worker-autostart.ps1"
$supervisorScript = Join-Path $PSScriptRoot "scripts\runner_supervisor.py"
$workerEnvironment = Join-Path $PSScriptRoot ".env.production-worker"

foreach ($required in @($workerScript, $supervisorScript)) {
    if (-not (Test-Path -LiteralPath $required)) {
        throw "Required file was not found: $required"
    }
}

if (-not $Python -and (Test-Path -LiteralPath $workerEnvironment)) {
    # Only the FOREX_PYTHON line is read; no other value leaves the file.
    $match = Select-String -LiteralPath $workerEnvironment -Pattern '^\s*FOREX_PYTHON\s*=\s*(.+?)\s*$' |
        Select-Object -First 1
    if ($match) {
        $Python = $match.Matches[0].Groups[1].Value.Trim('"')
    }
}

if (-not $Python) {
    $Python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
}

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python interpreter not found: $Python. Run .\setup.ps1 or pass -Python."
}

# pythonw.exe has no console window, so there is no window to close by accident.
$pythonw = Join-Path (Split-Path -Parent $Python) "pythonw.exe"
$executable = if (Test-Path -LiteralPath $pythonw) { $pythonw } else { $Python }

$action = New-ScheduledTaskAction `
    -Execute $executable `
    -Argument "-m scripts.runner_supervisor" `
    -WorkingDirectory $PSScriptRoot

$logonTrigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$triggers = @($logonTrigger)

if ($LogonType -eq "S4U") {
    $isAdministrator = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator
    )
    if (-not $isAdministrator) {
        throw "Run this from an elevated PowerShell (Run as administrator), or pass -LogonType Interactive."
    }

    $startupTrigger = New-ScheduledTaskTrigger -AtStartup
    # Give the network a minute after boot before the first calendar refresh.
    $startupTrigger.Delay = "PT1M"
    $triggers = @($startupTrigger, $logonTrigger)
}

$principal = New-ScheduledTaskPrincipal `
    -UserId $env:USERNAME `
    -LogonType $LogonType `
    -RunLevel Limited

# The supervisor restarts the runner itself; these settings restart the
# supervisor if it ever dies, and never stop it for running too long.
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -DontStopOnIdleEnd `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $triggers `
    -Principal $principal `
    -Settings $settings `
    -Description "Supervises the Forex AI DEMO worker (scripts\runner_supervisor.py): restarts it on exit or stale heartbeat." `
    -Force | Out-Null

Write-Host "Installed: $taskName ($LogonType)"
Write-Host "Runs     : $executable -m scripts.runner_supervisor"
if ($LogonType -eq "S4U") {
    Write-Host "Starts at boot (1 minute delay) and at sign-in; keeps running after logoff."
} else {
    Write-Host "Starts at sign-in; stops when you sign out."
}
Write-Host "Start now: Start-ScheduledTask -TaskName `"$taskName`""
Write-Host "Health   : python -m scripts.check_runner_heartbeat"
Write-Host "Log      : $(Join-Path $PSScriptRoot 'logs\demo-runner-supervisor.log')"
