$ErrorActionPreference = "Stop"

Set-Location -LiteralPath $PSScriptRoot

if (-not (Test-Path ".venv")) {
    throw "Virtual environment not found. Run .\setup.ps1 first."
}

$workerEnvironment = ".env.production-worker"

if (-not (Test-Path -LiteralPath $workerEnvironment)) {
    throw "Production worker environment not found: $workerEnvironment"
}

Get-Content -LiteralPath $workerEnvironment | ForEach-Object {
    $line = $_.Trim()

    if (-not $line -or $line.StartsWith("#")) {
        return
    }

    $separator = $line.IndexOf("=")

    if ($separator -lt 1) {
        return
    }

    $name = $line.Substring(0, $separator).Trim()
    $value = $line.Substring($separator + 1).Trim().Trim('"')
    Set-Item -LiteralPath "Env:$name" -Value $value
}

# Keep the long-running worker log readable even when the developer .env has
# SQLAlchemy debug logging enabled.
$env:DEBUG = "false"

if ($env:ALLOW_DEMO_ORDERS -notin @("1", "true", "yes", "on")) {
    throw "Demo execution is disabled. Set ALLOW_DEMO_ORDERS=true only after the read-only self-test passes."
}

if ($env:ALLOW_RESEARCH_DEMO_STRATEGIES -notin @("1", "true", "yes", "on")) {
    throw "Research strategy collection is disabled. Set ALLOW_RESEARCH_DEMO_STRATEGIES=true in .env.production-worker."
}

Write-Host "Refreshing trusted economic calendar..."
& ".\.venv\Scripts\python.exe" -m scripts.update_economic_calendar
if ($LASTEXITCODE -ne 0) {
    throw "Economic calendar refresh failed. Runner remains fail-closed."
}

& ".\.venv\Scripts\python.exe" -m scripts.ai_demo_learning_runner @args
