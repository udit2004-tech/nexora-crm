# Celery stub: broker configured in settings; tasks run eagerly (CELERY_TASK_ALWAYS_EAGER=True) when Redis is absent.
# Start a real worker with: celery -A config worker -l info  (see docker-compose.yml)
# Phase 2: Celery is NOT wired up — no Celery app, no tasks, no beat.
# docker-compose worker is disabled until a real Celery app is built.
