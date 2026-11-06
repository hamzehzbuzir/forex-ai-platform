$ErrorActionPreference = "Stop"

# Child of scripts\runner_supervisor.py (see install-demo-runner-autostart.ps1).
# Output goes to stdout so the supervisor writes it to its UTF-8 rotating
# log, logs\demo-runner-supervisor.log. The old "*>> demo-runner-autostart.log"
# redirect produced UTF-16 text that grep/tail could not read.

Set-Location -LiteralPath $PSScriptRoot
New-Item -ItemType Directory -Path ".\logs" -Force | Out-Null

$env:ALLOW_DEMO_ORDERS = "true"
$env:PYTHONUNBUFFERED = "1"

& ".\start-demo-runner.ps1"

# Hand the runner's own exit code to the supervisor's log.
exit $LASTEXITCODE
