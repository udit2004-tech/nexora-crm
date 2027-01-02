# NEXORA CRM — Enterprise AI-Powered CRM

![NEXORA CRM logo](crm/static/crm/logo.png)

Django 5.2.20 LTS + Django REST Framework, SQLite for local dev (PostgreSQL via `DATABASE_URL`), premium dark-navy UI, multi-tenant RBAC, AI in pure Python (explainable, no ML libs required).

## What's new in v2
- **Branding:** Udit's official NEXORA logo (`crm/static/crm/logo.png`, byte-identical to the image he supplied; favicon is a 64×64 crop of the same image) everywhere; per-company branding in **Settings** (logo upload, tagline, GSTIN, currency, address) shown on invoices/quotations.
- **Nexora AI — one agent** (`/ai-agent/` + `/api/v1/ai-agent/`): daily briefing, pipeline/invoice/ticket summaries, creates leads & tasks by chatting, summarises customers, drafts emails. Local engine by default; real OpenAI "enhanced" answers only when `OPENAI_API_KEY` is set (labelled, never faked).
- **Public signup** creates a new tenant + CompanyAdmin; **public lead-capture form** `/capture/<tenant-slug>/` with embed code in Settings; **notifications centre** (bell + unread count); **customer portal** (`/portal/`, own invoices/tickets only); **customers CSV import**; **lead duplicate merge** (audit-logged).
- **Live on PythonAnywhere:** the live host is https://nexoracrm.pythonanywhere.com/, live since 2026-12-19, with Force HTTPS enabled and the free-site extension to 1 Feb 2027. The current production release was deployed on 2027-01-02 on Django 5.2.20 with migrations 0004 and 0005 applied. Render, Vercel and Docker are alternative hosts — see DEPLOYMENT.md. The live DB starts empty — `seed_demo` is local-only.

## Quick start
```bash
./run.sh        # venv, install, migrate, seed, serve http://127.0.0.1:8000
```
Or manually: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python manage.py migrate && .venv/bin/python manage.py seed_demo && .venv/bin/python manage.py runserver`

## Testing

The test suite has 162 tests. Run it with:

```bash
python manage.py test crm
```

## Demo logins (local only, labelled DEMO data)
`seed_demo` refuses to run outside local development (DEBUG on or
`NEXORA_ALLOW_DEMO_SEED=true`). It creates usernames admin / manager /
sales / support with passwords from `DEMO_<USER>_PASSWORD` env vars, or
randomly generated and printed once in the local command output. There
are no known demo passwords, and demo users are never seeded in
production, Docker or Vercel.

## Modules
Identity/RBAC, Leads (scoring, duplicates, import/export, bulk, convert), Customers 360°, Sales pipeline/forecast/targets, Products/Inventory/Quotations (real ReportLab PDF, typed e-signature, GST), Orders/Invoices/Payments/Credit notes/Expenses, Tasks/Kanban/Calendar/Projects, Campaigns (console email in dev — messages printed, NOT delivered; SMTP required for real delivery), Tickets/SLA/Knowledge/CSAT, HR/Attendance/Leave, Workflows/Webhooks (admin-only, ping-only with SSRF guard, records HTTP status; event delivery not implemented yet), Audit log, AI Hub (lead score breakdown, forecast, churn, sentiment heuristic, NL search, email drafts), Reports (CSV + real .xlsx), SaaS Admin (plans display-only — limits not enforced; API keys stored only — nx_ keys do not authenticate the API, use /api/v1/token/; feature flags stored only — toggling changes nothing), API v1 (see API.md).

## WhatsApp click-to-chat (weekly feature, 2026-12-19)
- **WhatsApp button** on lead detail/list, customer detail (per contact), customers list and contacts list wherever a phone number exists; rows without a phone show a disabled "WhatsApp (no phone)" state with the reason.
- Clicking opens a **template picker**: General greeting, Follow-up, Quotation sent, Payment reminder, Meeting reminder — pre-filled with the lead/contact name and your company name, fully editable before sending.
- "Open WhatsApp chat" opens a real `https://wa.me/<number>?text=<message>` link in a new tab. Phone numbers are normalized automatically (10-digit Indian numbers get `91`, `0`-prefixed numbers are corrected, `+91`/other country codes are kept; invalid numbers show a clear error instead of opening a broken link).
- Each opened chat is logged in **Activities** as "WhatsApp chat opened" with the template used. Tenant isolation applies: you can only WhatsApp your own workspace's leads/contacts.
- **Honest note:** this is click-to-chat via wa.me — WhatsApp opens with the message pre-filled and the user presses send inside WhatsApp. It is **not** the WhatsApp Business API, needs no key, and never sends automatically.

## Excel import (weekly feature, 2026-12-21)
- **Import leads and customers from Excel (.xlsx) or CSV** — Leads → *Import Excel / CSV*, Customers → *Import Excel / CSV*. The first row must be the headers; header names are flexible and case-insensitive (e.g. `Full Name`, `Mobile Number`, `Email Address`, `Company Name` are understood). A downloadable **sample Excel template** (headers + one clearly marked EXAMPLE row) is on each import page.
- Lead columns: `name, email, phone, company, city, source, status, follow_up, value, notes` (aliases like `mobile`, `amount`, `lead source` also work). Customer columns: `name, type, industry, city, tags, segment, contact_name, contact_email, contact_phone, contact_role` — when contact fields are filled, a contact is created under the customer.
- **Validation & duplicates:** name is required; invalid email/phone rows are rejected as bad rows. Duplicates by email or phone (leads) / customer name or contact email (customers) — including duplicates inside the file itself — are skipped, never created twice. Empty rows are ignored; numbers stored as numbers in Excel (phone/value) and date cells are handled.
- **Report:** after import you see exactly how many rows were added, how many duplicates were skipped and how many rows were bad, with row numbers and reasons (first 20 listed). Every import is audit-logged.
- **Limits:** maximum 5,000 rows and 5 MB per file; corrupt or non-Excel/CSV files are rejected with a clear error. Customer-role users cannot import; imports only ever touch your own workspace.

## Invoice share link (weekly feature, 2026-12-28)
- **Share any invoice with a secure link** — open an invoice → *Share link* → *Create share link*, then *Copy share link* (real clipboard copy with a select-and-copy fallback) and send it to your customer by WhatsApp, email or SMS. The invoices list also shows a *Copy share link* button for already-shared invoices.
- The customer opens `/share/invoice/<token>/` in their browser **without logging in** and sees a clean, print-friendly, read-only invoice: your company name/logo (from Settings branding), invoice number, customer, dates, subtotal, GST, total, paid and outstanding amounts, and the current status — it always reflects the latest status, unlike a PDF or screenshot.
- **You stay in control:** *Revoke link* disables the link immediately (the old URL then shows "not found"); *Regenerate link* creates a new link and invalidates the old one. Tokens are unguessable (`secrets.token_urlsafe(32)`), the public page is marked `noindex`, and unknown/revoked tokens return a plain 404 that reveals nothing. Create/regenerate/revoke are audit-logged; only workspace team members can manage links (Customer-role users cannot), and you can only share your own workspace's invoices.
- **Honest note:** anyone who has the link can view that one invoice — treat it like the invoice itself and revoke/regenerate if it is forwarded somewhere it should not be. No payment is collected on the shared page.

## Honest limits
- SMS / WhatsApp Business API: NOT_CONNECTED until keys in `.env`; even with keys set, sending is NOT implemented — no SMS/WhatsApp sending code exists. (WhatsApp click-to-chat above works without any key.)
- Email: email-verification and password-reset support is in the code, but SMTP is deferred by the owner and is not configured in production yet, so no email is delivered and verification is not enforced until a mail provider is configured. Without SMTP, the password-reset page says so honestly instead of pretending a link was sent.
- AI: Nexora AI local engine is pure-Python rules/heuristic, labelled as such. Enhanced answers need a real `OPENAI_API_KEY` (paid OpenAI account). TensorFlow/PyTorch/scikit-learn are an optional extension, not installed.
- OTP: demo time-based code shown on screen; real SMS OTP needs a provider.
- React (`frontend/`) and Flutter (`mobile/`) are real starter shells wired to `/api/v1/`, not full apps.
- Celery stub present (crm/celery.py), not wired up — no worker/beat tasks. Background work is synchronous in views. PostgreSQL via `DATABASE_URL`.
- PWA/desktop: Django templates are responsive; no packaged desktop binary is included.
- Render free tier (alternative host): service sleeps after ~15 min idle; free Postgres terms change — verify on Render's current docs.

## Docs
ARCHITECTURE.md, DATABASE.md (ER diagram), API.md, DEPLOYMENT.md, SECURITY.md, PRODUCTION_CHECKLIST.md
