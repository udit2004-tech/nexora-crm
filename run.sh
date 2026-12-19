#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
mkdir -p media/attachments staticfiles
if [ ! -d .venv ]; then python3 -m venv .venv; fi
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py seed_demo || true
echo "Starting NEXORA CRM at http://127.0.0.1:8000  (admin@nexora.in / Admin@123)"
.venv/bin/python manage.py runserver 127.0.0.1:8000
