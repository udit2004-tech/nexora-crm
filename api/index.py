"""Vercel serverless entry point for NEXORA CRM (demo).

The SQLite database lives in /tmp on Vercel, so it resets on cold
starts. Migrations and demo seed run once per fresh instance.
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

if "crm_workspace" not in connection.introspection.table_names():
    call_command("migrate", run_syncdb=True, verbosity=0)
    try:
        call_command("seed_demo", verbosity=0)
    except Exception:
        pass

from config.wsgi import application as app  # noqa: E402,F401
