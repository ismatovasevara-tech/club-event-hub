#!/bin/sh
set -e

python manage.py init-db
python manage.py ensure-admin

# Use 1 worker process with multiple threads for safe, fast SQLite WAL concurrency.
exec gunicorn \
  --workers 1 \
  --threads "${THREADS:-8}" \
  --timeout 60 \
  --bind "0.0.0.0:${PORT:-5000}" \
  --access-logfile - \
  --error-logfile - \
  run:app
