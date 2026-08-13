$ErrorActionPreference = "Stop"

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

$env:DEBUG = "false"

# The runner itself removes ALLOW_DEMO_ORDERS before performing this test.
& ".\.venv\Scripts\python.exe" -m scripts.ai_demo_learning_runner --self-test
