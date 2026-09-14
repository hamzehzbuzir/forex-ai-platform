$ErrorActionPreference = "Stop"

Set-Location -LiteralPath $PSScriptRoot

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

# The VPS runs the embeddable CPython build, which cannot create a venv;
# FOREX_PYTHON (from the worker env file) points at that interpreter.
$python = if ($env:FOREX_PYTHON) { $env:FOREX_PYTHON } else { ".\.venv\Scripts\python.exe" }

if (-not (Test-Path -LiteralPath $python)) {
    throw "Python interpreter not found: $python. Run .\setup.ps1 or set FOREX_PYTHON in $workerEnvironment."
}

if (-not $env:SSL_CERT_FILE) {
    # Embeddable CPython ships no CA bundle, so every HTTPS call (the
    # calendar refresh below included) fails CERTIFICATE_VERIFY_FAILED.
    $certifi = & $python -c "import certifi, sys; sys.stdout.write(certifi.where())" 2>$null
    if ($LASTEXITCODE -eq 0 -and $certifi) {
        $env:SSL_CERT_FILE = $certifi
    }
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
& $python -m scripts.update_economic_calendar
if ($LASTEXITCODE -ne 0) {
    throw "Economic calendar refresh failed. Runner remains fail-closed."
}

& $python -m scripts.ai_demo_learning_runner @args
