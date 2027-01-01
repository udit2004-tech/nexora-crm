# API v1 — `/api/v1/`
Auth: Session or Token (`POST /api/v1/token/` username+password). Pagination 20/page. Filtering via `?status=`, `?stage=`, search via `?search=`, ordering via `?ordering=`.
Endpoints: `leads, customers, contacts, deals, products, orders, invoices, tasks, tickets, campaigns, health/`.
Example: `curl -H "Authorization: Token <token>" http://127.0.0.1:8000/api/v1/leads/`
All endpoints are tenant-scoped: a user only sees their own tenant's records (tested — cross-tenant detail returns 404). Validation errors return 400 with field messages; unauthenticated returns 403.

## Phase 2 notes
- `nx_` API keys (SaaS Admin) do NOT authenticate any endpoint — they are stored only. Use `POST /api/v1/token/` (DRF token) or session auth.
- Invoice `share_token` is absent from the API (not readable/writable).
- Unauthenticated API access returns 401/403 depending on the endpoint (DRF default).
