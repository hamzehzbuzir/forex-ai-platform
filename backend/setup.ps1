$ErrorActionPreference = "Stop"

Write-Host "=== ForexAI Backend Setup ===" -ForegroundColor Cyan

if (-not (Test-Path ".venv")) {
    py -m venv .venv
}

& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
}

& ".\.venv\Scripts\python.exe" "scripts\generate_secrets.py" --write-env

if (Get-Command docker -ErrorAction SilentlyContinue) {
    Write-Host "Starting PostgreSQL..." -ForegroundColor Yellow
    docker compose up -d

    Write-Host "Waiting for PostgreSQL..." -ForegroundColor Yellow
    Start-Sleep -Seconds 6

    $migrationSucceeded = $false

    for ($attempt = 1; $attempt -le 12; $attempt++) {
        try {
            & ".\.venv\Scripts\python.exe" -m alembic upgrade head
            $migrationSucceeded = $true
            break
        }
        catch {
            Write-Host "Database not ready. Retry $attempt/12..."
            Start-Sleep -Seconds 3
        }
    }

    if (-not $migrationSucceeded) {
        throw "PostgreSQL did not become ready. Check Docker Desktop."
    }

    & ".\.venv\Scripts\python.exe" "scripts\create_admin.py"
}
else {
    Write-Host "Docker was not found." -ForegroundColor Yellow
    Write-Host "Install/start Docker Desktop, then run:" -ForegroundColor Yellow
    Write-Host "docker compose up -d"
    Write-Host ".\.venv\Scripts\python.exe -m alembic upgrade head"
    Write-Host ".\.venv\Scripts\python.exe scripts\create_admin.py"
}

Write-Host ""
Write-Host "Setup completed." -ForegroundColor Green
Write-Host "Run: .\start.ps1"
