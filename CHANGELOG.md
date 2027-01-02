# Changelog

## Phase 6 — P6-S-06 email verification + SMTP — 2027-01-02

- SMTP is environment-only (`EMAIL_HOST`/`EMAIL_PORT`/`EMAIL_HOST_USER`/
  `EMAIL_HOST_PASSWORD`/`EMAIL_USE_TLS`/`DEFAULT_FROM_EMAIL`); console
  backend is DEBUG-only fallback. In production without SMTP,
  password reset honestly reports email is not configured (503)
  instead of pretending to send; SMTP backend without credentials
  refuses to start.
- Email verification on registration: signed 3-day link, GET confirm
  page + POST verify, rate-limited generic resend. Enforced when SMTP
  is configured; existing users grandfathered verified by migration
  `0005` (after `0004`), new profiles start unverified.
- Owner must still supply an SMTP provider + credentials via host env
  before production use. Local only; not deployed.

## Phase 6 — Django 5.2 LTS upgrade — 2027-01-02

- Upgraded Django 5.1 → 5.2.20 (LTS, security support until April 2028).
  No code changes were needed: no removed/deprecated APIs are used.
- Upgraded reportlab 4.2.5 → 4.4.4: 4.2.5 touches deprecated
  `ast.NameConstant` (removed in Python 3.14) and fails the suite when
  warnings are errors; 4.4.4 is clean.
- Test suite: 146/146 pass on Django 5.2.20, including with
  `-W error::DeprecationWarning`.
- `manage.py check --deploy` (test secret): 0 errors, 3 pre-existing
  warnings (HSTS include-subdomains/preload deliberately off on the
  shared pythonanywhere.com subdomain; test-key length warning only).
- `makemigrations --check --dry-run`: no changes detected.

## Phase 5 — 2027-01-01

- Added MIT License (LICENSE).
- Added GitHub Actions CI (`.github/workflows/ci.yml`): runs the test suite
  on push and pull requests to `main`.
- Added `.dockerignore` to keep test files, caches, databases and local
  environment files out of Docker builds.

## Phase 2 — 2027-01-01

- Corrections to the Phase 2 build; test suite at 146 tests
  (`python manage.py test crm`).

## P0 security fixes — 2027-01-01

- Security fixes deployed to the live site (see SECURITY.md).
