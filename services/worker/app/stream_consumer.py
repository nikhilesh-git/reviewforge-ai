"""Redis Stream → Celery bridge.

The gateway publishes events to Redis Streams; Celery workers consume Celery
queues. This small long-running process connects the two:

    pr:events        ──XREADGROUP──►  send_task("app.tasks.review_pr",    queue="review")
    pr:events:learn  ──XREADGROUP──►  send_task("app.tasks.learn_from_pr", queue="learn")

Delivery guarantees (at-least-once):
1. Read with a consumer group, so several consumer replicas share the load.
2. Dispatch the Celery task, THEN ``XACK``. If we crash in between, the entry
   stays in this consumer's Pending Entries List and is re-dispatched on
   restart (we first drain our own pending entries with ID ``0``).
   ``review_pr`` is idempotent per job_id, so a rare double dispatch is safe.
3. Malformed ("poison") entries are logged and ACKed so they can't block
   the stream forever.

Run with:  python -m app.stream_consumer
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import signal
import socket
from typing import TYPE_CHECKING

import structlog
from celery import Celery

from shared.infrastructure.logging import configure_logging
from shared.infrastructure.redis_client import (
    close_redis,
    ensure_consumer_group,
    get_redis_client,
    init_redis,
    stream_acknowledge,
    stream_read_group,
)

from .config import get_settings

if TYPE_CHECKING:
    from .config import WorkerSettings

logger = structlog.get_logger(__name__)


def _build_routes(settings: WorkerSettings) -> dict[str, tuple[str, str, str]]:
    """Stream name → (consumer group, celery task name, celery queue)."""
    return {
        settings.redis_stream_name: (
            settings.redis_stream_consumer_group,
            "app.tasks.review_pr",
            "review",
        ),
        f"{settings.redis_stream_name}:learn": (
            settings.redis_learn_consumer_group,
            "app.tasks.learn_from_pr",
            "learn",
        ),
    }


async def _dispatch(
    celery: Celery,
    stream: str,
    group: str,
    task_name: str,
    queue: str,
    entry_id: str,
    fields: dict[str, str],
) -> None:
    """Send one stream entry to Celery and ACK it."""
    client = get_redis_client()
    log = logger.bind(stream=stream, entry_id=entry_id, task=task_name)

    try:
        event_data = json.loads(fields["data"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        log.error("Poison stream entry — acknowledging and skipping", error=str(exc))
        await stream_acknowledge(client, stream, group, entry_id)
        return

    # send_task is a blocking kombu call — keep the event loop free.
    await asyncio.to_thread(celery.send_task, task_name, args=[event_data], queue=queue)
    await stream_acknowledge(client, stream, group, entry_id)
    log.info("Dispatched stream entry to Celery", queue=queue)


async def run_consumer(stop: asyncio.Event) -> None:
    """Main consume loop; returns when ``stop`` is set."""
    settings = get_settings()
    configure_logging(
        log_level=settings.log_level,
        json_output=settings.is_production,
        service_name="pr-review-stream-consumer",
    )
    init_redis(settings.redis_url, max_connections=5)
    client = get_redis_client()

    celery = Celery(broker=settings.celery_broker_url)
    consumer_name = f"consumer-{socket.gethostname()}"
    routes = _build_routes(settings)

    for stream, (group, _task, _queue) in routes.items():
        await ensure_consumer_group(client, stream, group)

    logger.info("Stream consumer started", consumer=consumer_name, streams=list(routes))

    # 1) Recover: re-dispatch anything we read but never ACKed before a crash.
    for stream, (group, task, queue) in routes.items():
        pending = await stream_read_group(
            client, stream, group, consumer_name, count=100, block_ms=None, start_id="0"
        )
        for entry_id, fields in pending:
            if fields:  # entries trimmed by MAXLEN come back with empty fields
                await _dispatch(celery, stream, group, task, queue, entry_id, fields)
            else:
                await stream_acknowledge(client, stream, group, entry_id)

    # 2) Steady state: block for new entries on each stream in turn.
    try:
        while not stop.is_set():
            for stream, (group, task, queue) in routes.items():
                try:
                    entries = await stream_read_group(
                        client, stream, group, consumer_name, count=10, block_ms=1000
                    )
                    for entry_id, fields in entries:
                        await _dispatch(
                            celery, stream, group, task, queue, entry_id, fields
                        )
                except Exception as exc:  # noqa: PERF203  # — keep the consumer alive
                    logger.error("Stream consume error", stream=stream, error=str(exc))
                    await asyncio.sleep(2)
    finally:
        await close_redis()
        logger.info("Stream consumer stopped")


def main() -> None:
    """Entry point: run the consumer until SIGINT/SIGTERM."""
    stop = asyncio.Event()

    async def _runner() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            # add_signal_handler is unsupported on Windows event loops.
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, stop.set)
        await run_consumer(stop)

    asyncio.run(_runner())


if __name__ == "__main__":
    main()
