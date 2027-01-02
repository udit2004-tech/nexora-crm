# Architecture
- **Backend:** Django 5.2 LTS + DRF, single `crm` app (well-organised models/views/api/ai), Token + Session auth.
- **Frontend:** Django templates + premium CSS (dark navy #0B1220, electric blue/violet, light/dark toggle, EN/HI toggle (demo only — only the dashboard heading changes; no translations, no LocaleMiddleware)), Chart.js dashboards. React starter in `frontend/` (Vite + TS, calls /api/v1/) — scaffolding incomplete, no Vite entry/config, does not run as-is. Flutter in `mobile/` likewise has no Android/iOS runners.
- **Mobile:** Flutter starter in `mobile/` (calls /api/v1/ with Token).
- **Data:** SQLite dev; PostgreSQL via DATABASE_URL; Redis/Celery NOT wired up (no app/tasks/beat; worker will not start).
- **Multi-tenancy:** every business model inherits TenantScoped (tenant FK); TenantMiddleware resolves tenant from Membership; API viewsets filter by tenant; tests prove cross-tenant 404.
- **RBAC:** Membership.role (SuperAdmin/CompanyAdmin/Manager/Sales/Support/Employee/Customer); SaaS admin restricted to admins.
- **Automation:** WorkflowRule triggers (lead_created/deal_won/ticket_created) run in views; Webhook ping does a real HTTP POST and records status.
- **AI:** `crm/ai.py` — explainable weighted lead score, stage-based conversion probability, moving-average forecast, inactivity churn, keyword sentiment (labelled heuristic), NL query parser, template email drafts.
- **Audit:** AuditLog on API create/update/delete + key web actions.
