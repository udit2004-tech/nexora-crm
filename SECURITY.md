# Security checklist
- [x] CSRF protection on all POST forms; session cookie HttpOnly.
- [x] Password validators (min 8, common-password check); passwords hashed (Django PBKDF2).
- [x] Tenant isolation enforced in querysets + API viewsets; tested cross-tenant 404.
- [x] API Token auth; API keys stored as SHA-256 hash only, shown once, revocable.
- [x] AuditLog for API create/update/delete.
- [x] No secrets in repo — `.env.example` only; real keys via env.
- [ ] Production: set DEBUG=False, strong SECRET_KEY, HTTPS, ALLOWED_HOSTS, SMTP, rate limiting (add django-ratelimit / reverse proxy), regular backups.
- [ ] Rotate demo passwords before any public deployment; seed_demo is for local demo only.
