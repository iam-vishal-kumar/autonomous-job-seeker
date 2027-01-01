"""Celery application: broker settings, limits, periodic jobs and dead-letter handling."""

import logging

from celery import Celery
from celery.schedules import crontab
from celery.signals import setup_logging, task_failure

from app.core.config import get_settings
from app.core.logging import configure_logging, redact

log = logging.getLogger(__name__)
settings = get_settings()

celery_app = Celery(
    "careersync", broker=settings.redis_url, backend=settings.redis_url, include=["app.workers.tasks"]
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    # A task is acknowledged after it finishes, so a crashed worker's task runs again. Tasks are idempotent.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    result_expires=24 * 3600,
    # Hard limits need the prefork pool (Linux, Docker). On Windows each network call still has its own timeout.
    task_soft_time_limit=45 * 60,
    task_time_limit=50 * 60,
    broker_transport_options={"visibility_timeout": 2 * 3600, "socket_connect_timeout": 3},
    broker_connection_retry_on_startup=True,
    task_publish_retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_max": 0.5},
    beat_schedule={
        "start-due-automations": {"task": "careersync.start_due_automations", "schedule": 60.0},
        "sweep-runs": {"task": "careersync.sweep_runs", "schedule": 300.0},
        "expire-approvals": {"task": "careersync.expire_approvals", "schedule": 600.0},
        "interview-reminders": {"task": "careersync.interview_reminders", "schedule": 900.0},
        "sync-mailboxes": {"task": "careersync.sync_mailboxes", "schedule": 1800.0},
        "expire-jobs": {"task": "careersync.expire_jobs", "schedule": crontab(hour=3, minute=15)},
        "delete-old-data": {"task": "careersync.delete_old_data", "schedule": crontab(hour=3, minute=45)},
    },
)


@setup_logging.connect
def _logging(**_):
    configure_logging(settings.log_level, settings.log_json)


@task_failure.connect
def _dead_letter(sender=None, task_id=None, exception=None, args=None, kwargs=None, **_):
    """Celery sends this only when a task is out of retries. Keep it so it can be inspected and replayed."""
    from app.core.db import session_scope
    from app.models import DeadLetterTask

    try:
        with session_scope() as db:
            db.add(DeadLetterTask(
                task_id=task_id, task_name=sender.name, arguments={"args": list(args or []), "kwargs": kwargs or {}},
                error=redact(f"{type(exception).__name__}: {exception}")[:2000], retries=sender.request.retries or 0,
            ))  # fmt: skip
    except Exception:
        log.exception("could not record the dead letter for %s", task_id)
