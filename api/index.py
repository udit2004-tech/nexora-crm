"""Vercel serverless entry point for NEXORA CRM (demo).

The SQLite database lives in /tmp on Vercel, so it resets on cold
starts. Migrations run once per fresh instance. No demo data or demo
users are seeded (NX-05) — register a workspace to try it; data resets.
PythonAnywhere remains the permanent home: nexoracrm.pythonanywhere.com
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

if "crm_tenant" not in connection.introspection.table_names():
    call_command("migrate", run_syncdb=True, verbosity=0)

from config.wsgi import application as app  # noqa: E402,F401
