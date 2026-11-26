#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export DATABASE_URL="dbname=postgres host=$PWD/runtime/socket port=55432"
export APP_ORIGIN=http://127.0.0.1:8873
exec .venv/bin/gunicorn --bind 127.0.0.1:8873 --workers 2 app:app
