"""Run async code from synchronous Celery tasks.

Why not ``asyncio.run()`` / a fresh loop per task?
Pooled async resources (asyncpg connections in the SQLAlchemy pool, the Redis
pool, httpx/Qdrant clients) are bound to the event loop that created them.
If every task creates and closes its own loop, the *second* task on a worker
process reuses pooled connections from a dead loop and fails with
"attached to a different loop" / "Event loop is closed".

Instead, each worker process keeps ONE long-lived loop and runs every task's
coroutine on it. Celery's prefork pool runs one task at a time per process,
so this is safe.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any, TypeVar

T = TypeVar("T")

_loop: asyncio.AbstractEventLoop | None = None


def get_process_loop() -> asyncio.AbstractEventLoop:
    """Return this process's persistent event loop, creating it if needed."""
    global _loop  # noqa: PLW0603
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
        asyncio.set_event_loop(_loop)
    return _loop


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """Run ``coro`` to completion on the process-wide event loop."""
    return get_process_loop().run_until_complete(coro)


def reset_process_loop() -> None:
    """Drop the inherited loop reference (call in a freshly forked child)."""
    global _loop  # noqa: PLW0603
    _loop = None
