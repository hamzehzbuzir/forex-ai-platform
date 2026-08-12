#!/bin/sh
set -eu

python -m alembic upgrade head

if [ "${BOOTSTRAP_ADMIN:-false}" = "true" ]; then
  python -m scripts.create_admin
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips="*"
