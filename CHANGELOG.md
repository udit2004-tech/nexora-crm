# Changelog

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
