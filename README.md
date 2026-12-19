# NEXORA CRM — Enterprise AI-Powered CRM

![NEXORA CRM logo](crm/static/crm/logo.png)

Django 5 + Django REST Framework, SQLite for local dev (PostgreSQL via `DATABASE_URL`), premium dark-navy UI, multi-tenant RBAC, AI in pure Python (explainable, no ML libs required).

## What's new in v2
- **Branding:** Udit's official NEXORA logo (`crm/static/crm/logo.png`, byte-identical to the image he supplied; favicon is a 64×64 crop of the same image) everywhere; per-company branding in **Settings** (logo upload, tagline, GSTIN, currency, address) shown on invoices/quotations.
- **Nexora AI — one agent** (`/ai-agent/` + `/api/v1/ai-agent/`): daily briefing, pipeline/invoice/ticket summaries, creates leads & tasks by chatting, summarises customers, drafts emails. Local engine by default; real OpenAI "enhanced" answers only when `OPENAI_API_KEY` is set (labelled, never faked).
- **Public signup** creates a new tenant + CompanyAdmin; **public lead-capture form** `/capture/<tenant-slug>/` with embed code in Settings; **notifications centre** (bell + unread count); **customer portal** (`/portal/`, own invoices/tickets only); **customers CSV import**; **lead duplicate merge** (audit-logged).
- **Free-publish ready:** `render.yaml` + `Procfile` + WhiteNoise static serving + `/health/` endpoint. See DEPLOYMENT.md for the exact Render free steps. The live DB starts empty — `seed_demo` is local-only.

## Quick start
```bash
./run.sh        # venv, install, migrate, seed, serve http://127.0.0.1:8000
```
Or manually: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python manage.py migrate && .venv/bin/python manage.py seed_demo && .venv/bin/python manage.py runserver`

## Demo logins (seeded, labelled DEMO data)
| User | Username | Password | Role |
|---|---|---|---|
| admin@nexora.in | admin | Admin@123 | CompanyAdmin |
| manager@nexora.in | manager | Manager@123 | Manager |
| sales@nexora.in | sales | Sales@123 | Sales |
| support@nexora.in | support | Support@123 | Support |

## Modules
Identity/RBAC, Leads (scoring, duplicates, import/export, bulk, convert), Customers 360°, Sales pipeline/forecast/targets, Products/Inventory/Quotations (real ReportLab PDF, typed e-signature, GST), Orders/Invoices/Payments/Credit notes/Expenses, Tasks/Kanban/Calendar/Projects, Campaigns (console email in dev), Tickets/SLA/Knowledge/CSAT, HR/Attendance/Leave, Workflows/Webhooks (real ping, records HTTP status), Audit log, AI Hub (lead score breakdown, forecast, churn, sentiment heuristic, NL search, email drafts), Reports (CSV + real .xlsx), SaaS Admin (plans, API keys, feature flags), API v1 (see API.md).

## Honest limits
- SMS/WhatsApp: NOT_CONNECTED until Twilio/WhatsApp keys in `.env` — never fake-sent.
- Email: console backend in dev; configure SMTP for production.
- AI: Nexora AI local engine is pure-Python rules/heuristic, labelled as such. Enhanced answers need a real `OPENAI_API_KEY` (paid OpenAI account). TensorFlow/PyTorch/scikit-learn are an optional extension, not installed.
- OTP: demo time-based code shown on screen; real SMS OTP needs a provider.
- React (`frontend/`) and Flutter (`mobile/`) are real starter shells wired to `/api/v1/`, not full apps.
- Redis/Celery: settings present; tasks run eagerly when Redis is absent. PostgreSQL via `DATABASE_URL`.
- PWA/desktop: Django templates are responsive; no packaged desktop binary is included.
- Render free tier: service sleeps after ~15 min idle; free Postgres terms change — verify on Render's current docs.

## Docs
ARCHITECTURE.md, DATABASE.md (ER diagram), API.md, DEPLOYMENT.md, SECURITY.md, PRODUCTION_CHECKLIST.md
