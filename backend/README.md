# ForexAI Backend

A secure backend foundation for the ForexAI Next.js platform.

## Included

- FastAPI REST API
- PostgreSQL and async SQLAlchemy 2
- Alembic database migrations
- JWT access and rotating refresh tokens
- Argon2 password hashing
- Registration, login, refresh, logout
- Current-user profile and password changes
- User account deletion
- Starter, Pro, and Ultimate subscription limits
- Starter: 1 MT5 account
- Pro: 2 MT5 accounts
- Ultimate: 5 MT5 accounts
- Strict per-user MT5 account isolation
- Encrypted MT5 account numbers
- MT5 passwords are required but never stored
- Mock MT5 connection adapter
- Admin endpoints for plans and account status
- PostgreSQL Docker Compose
- PowerShell setup and start scripts
- Automated tests

## Important status

The authentication, database, subscriptions, account limits,
encryption, and user isolation are real backend features.

The MT5 connection action currently runs in `mock` mode. It verifies
that all connection fields are present, clears the password after the
request, and records the account as connected. A Windows MT5 worker or
MetaTrader integration service must be connected later for real broker
authentication and order execution.

## Windows quick start

Extract the ZIP into the root of the Next.js project so the folder is:

```text
forex-ai-platform
├── src
├── package.json
└── backend
```

Open PowerShell in the `backend` folder:

```powershell
cd "C:\Users\hamzehabuzir\Desktop\the powr\forex-ai-platform\backend"
Set-ExecutionPolicy -Scope Process Bypass
.\setup.ps1
```

The setup script will:

1. Create `.venv`
2. Install Python packages
3. Create `.env`
4. Generate JWT and encryption secrets
5. Start PostgreSQL using Docker
6. Run Alembic migrations
7. Create the first administrator

Start the API:

```powershell
.\start.ps1
```

Open:

```text
API:       http://localhost:8000
Swagger:   http://localhost:8000/docs
Health:    http://localhost:8000/api/v1/health
```

## Default administrator

The values come from `.env`:

```text
FIRST_ADMIN_EMAIL=admin@forexai.local
FIRST_ADMIN_PASSWORD=ChangeMe123!
```

Change the password immediately for any non-local deployment.

## Manual setup

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
python scripts\generate_secrets.py --write-env
docker compose up -d
python -m alembic upgrade head
python scripts\create_admin.py
python -m uvicorn app.main:app --reload --port 8000
```

## Main endpoints

### Authentication

```text
POST /api/v1/auth/register
POST /api/v1/auth/login
POST /api/v1/auth/token
POST /api/v1/auth/refresh
POST /api/v1/auth/logout
```

### User

```text
GET    /api/v1/users/me
PATCH  /api/v1/users/me
POST   /api/v1/users/me/change-password
DELETE /api/v1/users/me
```

### MT5 accounts

```text
GET    /api/v1/mt5-accounts
POST   /api/v1/mt5-accounts
GET    /api/v1/mt5-accounts/{id}
PATCH  /api/v1/mt5-accounts/{id}
POST   /api/v1/mt5-accounts/{id}/connect
POST   /api/v1/mt5-accounts/{id}/disconnect
DELETE /api/v1/mt5-accounts/{id}
```

### Admin

```text
GET   /api/v1/admin/summary
GET   /api/v1/admin/users
GET   /api/v1/admin/users/{id}
PATCH /api/v1/admin/users/{id}
```

## Run tests

```powershell
.\test.ps1
```

Or:

```powershell
python -m pytest -q
```

## Demo AI runner

Run the read-only integration check first. It connects to PostgreSQL and the
selected demo MT5 terminal, verifies the M5/M15/H1 strategy cadence and its
M15/H1/H4 context data, and explicitly disables order sending:

```powershell
.\test-demo-runner.ps1
```

Only after that check passes and you intentionally want demo orders, enable
the master switch for the current PowerShell process and start the runner:

```powershell
$env:ALLOW_DEMO_ORDERS="true"
.\start-demo-runner.ps1
```

The execution service rejects real accounts even when this switch is enabled.
The runner does not scan every strategy every 15 minutes: zone-confirmation
strategies use M5 plus a fresh live-price zone check, intraday momentum and
squeeze strategies use M15, and trend/adaptive strategies use H1.

## Frontend integration

Read:

```text
frontend-integration/INTEGRATION.md
```

Copy the API client files into the Next.js `src/lib` directory after
the backend is running.

## Production requirements before live trading

- Put the API behind HTTPS
- Use a managed PostgreSQL database
- Move refresh tokens to secure HttpOnly cookies
- Add email verification and password reset delivery
- Add rate limiting and audit logs
- Add payment-provider webhooks
- Replace mock MT5 mode with a dedicated Windows MT5 worker
- Complete paper/demo trading tests before live execution
- Keep live trading disabled until explicit safety approval
