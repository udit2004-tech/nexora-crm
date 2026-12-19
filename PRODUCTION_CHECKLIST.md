# Production readiness checklist
- [x] Tests 37/0 in place + clean-room verified (see parent report for clean counts)
- [x] Migrations run on fresh DB; seed_demo idempotent
- [x] Docker + compose, gunicorn, .env.example
- [x] API docs page, README run instructions, demo logins
- [ ] Set production SECRET_KEY / DEBUG=False / ALLOWED_HOSTS
- [ ] Provision Postgres + Redis; run Celery worker
- [ ] Configure SMTP, Twilio/WhatsApp keys if messaging is needed
- [ ] Enable HTTPS + backups + monitoring
- [ ] Change/remove demo accounts before public launch
