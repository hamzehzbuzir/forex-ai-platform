$ErrorActionPreference = "Stop"

Set-Location -LiteralPath $PSScriptRoot
New-Item -ItemType Directory -Path ".\logs" -Force | Out-Null

$env:ALLOW_DEMO_ORDERS = "true"
$env:ALLOW_RESEARCH_DEMO_STRATEGIES = "true"
$env:PYTHONUNBUFFERED = "1"

& ".\start-demo-runner.ps1" *>> ".\logs\demo-runner-autostart.log"
