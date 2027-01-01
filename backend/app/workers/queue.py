"""Hands work to Celery. Services use this instead of importing the task module."""

import logging

from kombu.exceptions import OperationalError

from app.core.errors import NotConfigured

log = logging.getLogger(__name__)


def enqueue(task: str, *args, countdown: int | None = None) -> str:
    from app.workers.celery_app import celery_app

    try:
        if celery_app.conf.task_always_eager:
            return celery_app.tasks[f"careersync.{task}"].apply(args=args).id
        return celery_app.send_task(f"careersync.{task}", args=args, countdown=countdown).id
    except (OperationalError, OSError) as exc:
        log.error("could not queue %s: %s", task, exc)
        raise NotConfigured(
            "Background workers are unavailable (Redis is not reachable)", code="queue_unavailable"
        ) from exc
