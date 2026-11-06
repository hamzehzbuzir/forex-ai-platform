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

## Keeping the demo runner alive 24/7 / تشغيل الروبوت على مدار الساعة

### English

**How it works.** Task Scheduler starts `scripts\runner_supervisor.py`, which
runs the runner through `run-demo-worker-autostart.ps1` ->
`start-demo-runner.ps1` (the same path as a manual start). When the runner
exits, the supervisor starts it again after a doubling wait (5s, 10s, 20s ...
capped at 5 minutes, reset after 10 minutes of uptime). When the runner hangs
(its heartbeat file `data\runner_heartbeat\default.json` is not rewritten for
10 minutes, or 15 minutes after a start) the supervisor kills it and starts it
again. Everything, runner output included, goes to
`logs\demo-runner-supervisor.log` (UTF-8, rotated at 5 MB, 5 old files kept).

**Install** (PowerShell opened with *Run as administrator*, in `backend`):

```powershell
.\install-demo-runner-autostart.ps1                          # at boot + at sign-in, survives sign-out
.\install-demo-runner-autostart.ps1 -LogonType Interactive   # only while signed in, no admin needed
Start-ScheduledTask -TaskName "ForexAI Demo Learning Runner" # start now instead of at next boot
```

Before installing: `.env.production-worker` exists, the MT5 desktop terminal
is open and logged into the demo account, and Windows sleep is set to *Never*.
The default mode (S4U, "run whether user is logged on or not") runs in session
0 without a desktop; whether MT5 attaches from there is not verified yet. If
the log shows MT5 initialize errors, reinstall with `-LogonType Interactive`
and turn on automatic Windows sign-in.

**Check health:**

```powershell
.\.venv\Scripts\python.exe -m scripts.check_runner_heartbeat   # ALIVE or DEAD + heartbeat age; exit 0 = alive
Get-Content .\logs\demo-runner-supervisor.log -Tail 50
Get-ScheduledTaskInfo -TaskName "ForexAI Demo Learning Runner"
```

**Stop:**

```powershell
Stop-ScheduledTask -TaskName "ForexAI Demo Learning Runner"     # stops the supervisor and the runner now
Disable-ScheduledTask -TaskName "ForexAI Demo Learning Runner"  # and keeps it from starting at next boot
.\uninstall-demo-runner-autostart.ps1                           # removes the task completely
```

To run it in a window instead (for testing):
`.\.venv\Scripts\python.exe -m scripts.runner_supervisor` - Ctrl+C stops the
supervisor and the runner cleanly. Add `--dry-run` to only print what it would
run.

### بالعربية

**كيف يعمل:** يشغّل «مُجدول المهام» في ويندوز المشرف `scripts\runner_supervisor.py`،
والمشرف يشغّل الروبوت عبر `run-demo-worker-autostart.ps1` ثم `start-demo-runner.ps1`
(نفس طريقة التشغيل اليدوي). إذا توقّف الروبوت يعيد المشرف تشغيله بعد انتظار يتضاعف
(5 ثوانٍ، 10، 20 ... حتى 5 دقائق كحد أقصى، ويعود للبداية بعد 10 دقائق من العمل المستقر).
وإذا تجمّد الروبوت، أي لم يُحدّث ملف النبض `data\runner_heartbeat\default.json` لمدة
10 دقائق (أو 15 دقيقة بعد بدء التشغيل)، يوقفه المشرف ويشغّله من جديد. كل شيء، ومنه
مخرجات الروبوت، يُكتب في `logs\demo-runner-supervisor.log`.

**التثبيت** (افتح PowerShell بخيار «تشغيل كمسؤول» داخل مجلد `backend`):

```powershell
.\install-demo-runner-autostart.ps1                          # يعمل عند إقلاع الجهاز وعند تسجيل الدخول، ويستمر بعد تسجيل الخروج
.\install-demo-runner-autostart.ps1 -LogonType Interactive   # يعمل فقط أثناء تسجيل الدخول، بدون صلاحيات مسؤول
Start-ScheduledTask -TaskName "ForexAI Demo Learning Runner" # لتشغيله الآن بدل انتظار الإقلاع القادم
```

قبل التثبيت تأكّد من: وجود ملف `.env.production-worker`، وأن منصة MT5 مفتوحة ومسجّلة
في الحساب التجريبي، وأن وضع السكون في إعدادات الطاقة مضبوط على «أبداً». الوضع الافتراضي
(S4U) يعمل حتى قبل تسجيل الدخول لكنه يعمل في الجلسة 0 بدون سطح مكتب، ولم نتحقق بعد من أن
MT5 يتصل من هناك. إذا ظهرت في السجل أخطاء في تهيئة MT5، أعد التثبيت باستخدام
`-LogonType Interactive` وفعّل تسجيل الدخول التلقائي في ويندوز.

**فحص الحالة:**

```powershell
.\.venv\Scripts\python.exe -m scripts.check_runner_heartbeat   # يطبع ALIVE (يعمل) أو DEAD (متوقف) مع عمر آخر نبضة
Get-Content .\logs\demo-runner-supervisor.log -Tail 50         # آخر 50 سطراً من السجل
```

رمز الخروج 0 يعني أن الروبوت يعمل، وأي رمز آخر يعني أنه متوقف أو متجمّد.

**الإيقاف:**

```powershell
Stop-ScheduledTask -TaskName "ForexAI Demo Learning Runner"     # يوقف المشرف والروبوت فوراً
Disable-ScheduledTask -TaskName "ForexAI Demo Learning Runner"  # ويمنع تشغيله عند الإقلاع القادم
.\uninstall-demo-runner-autostart.ps1                           # يحذف المهمة نهائياً
```

للتجربة داخل نافذة: `.\.venv\Scripts\python.exe -m scripts.runner_supervisor`،
والضغط على Ctrl+C يوقف المشرف والروبوت بشكل نظيف.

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
