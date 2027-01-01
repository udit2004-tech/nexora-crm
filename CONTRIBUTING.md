# Contributing to NEXORA CRM

## Running tests

```bash
python manage.py test crm
```

All tests must pass before a change is pushed.

## Rules

- Never commit secrets: no passwords, API keys, tokens, or real credentials
  of any kind. Use environment variables and keep `.env` out of git.
- Never commit demo passwords. Demo users are seeded locally only, with
  passwords from environment variables or randomly generated at seed time.
- Keep changes honest: label demo data as demo, and do not claim features
  or integrations that are not implemented.
- Small, focused commits with a clear message.
