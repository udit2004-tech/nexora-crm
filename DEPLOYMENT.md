# Deployment — NEXORA CRM v2

## Local (free)
```bash
./run.sh        # venv, install, migrate, seed demo, serve http://127.0.0.1:8000
```
Demo logins after local `seed_demo`: usernames admin/manager/sales/support; passwords come from `DEMO_<USER>_PASSWORD` env vars or are generated and printed once locally. No known demo passwords exist.

## Render — free Web Service (exact steps)
1. Push this folder to a GitHub repo (public or private).
2. In Render: **New → Web Service → Build and deploy from a Git repository** → pick the repo.
3. Render reads `render.yaml`: Python 3.12, region Singapore, plan **free**,
   build `pip install -r requirements.txt && python manage.py collectstatic --noinput`,
   start `gunicorn config.wsgi:application`.
   It also creates a free PostgreSQL database `nexora-db` and wires `DATABASE_URL`.
   `Procfile` (`release: python manage.py migrate`) runs migrations on each deploy.
4. After the first deploy, open the `https://nexora-crm-XXXX.onrender.com` URL and
   click **Start free — create your workspace** (public signup). That creates a NEW
   tenant + CompanyAdmin — the live DB starts EMPTY on purpose.
   **Do NOT run `seed_demo` on the live service** — it is for local demo only.
5. Optional env vars in Render → Environment: `OPENAI_API_KEY` (Nexora AI enhanced
   answers), SMTP vars (`EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` +
   `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`), Twilio/WhatsApp keys.
6. Health check: `https://<your-app>.onrender.com/health/` returns `{"status":"ok","db":"ok"}`.

## Free-tier limits (honest)
- Free Web Service **sleeps after ~15 min idle**; first visit after sleep takes 30–60s to wake.
- Free PostgreSQL: Render's free-plan expiry/retention changes — **verify on Render's
  current docs** before relying on it. Back up with `pg_dump` regularly.
- No real SMS/WhatsApp/email until provider keys are set; Nexora AI enhanced answers
  need `OPENAI_API_KEY` (paid OpenAI account) — without it the local engine runs.

## Docker
`docker compose up --build` (web + Postgres 16 + Redis). NOTE: the Celery worker service is commented out — no Celery app exists, so `celery -A config worker` will not start. Web runs
migrations + gunicorn on :8000 and never seeds demo data. Set a strong `SECRET_KEY` and a strong `POSTGRES_PASSWORD` in `.env` first (compose refuses to start without either — generate the password with `openssl rand -hex 32`; never commit a real value).

## Backups
Postgres `pg_dump` regularly; `media/` is user uploads (logos, documents) — back it up
with the DB. Audit logs are in the DB (`crm_auditlog`).

## Production environment (required)
With `DEBUG=False` the app refuses to start unless `SECRET_KEY` is a strong
unique value (32+ chars) and `ALLOWED_HOSTS` is set explicitly. On
PythonAnywhere set in the WSGI/env: `DEBUG=False`, `SECRET_KEY=...`,
`ALLOWED_HOSTS=nexoracrm.pythonanywhere.com`,
`CSRF_TRUSTED_ORIGINS=https://nexoracrm.pythonanywhere.com`. Secure cookies,
SSL redirect, HSTS and CSP then apply by default.
