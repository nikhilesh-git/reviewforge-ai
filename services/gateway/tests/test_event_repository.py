"""Unit tests for EventRepository duplicate handling."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.event_repository import DuplicateEventError, EventRepository
from shared.domain.enums import EventProcessingStatus

pytestmark = pytest.mark.asyncio


def _repo_with_insert_noop(existing_by_delivery):
    """Repo whose INSERT ... ON CONFLICT DO NOTHING inserted nothing."""
    session = AsyncMock()
    insert_result = MagicMock()
    insert_result.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=insert_result)
    repo = EventRepository(session)
    repo.get_by_delivery_id = AsyncMock(return_value=existing_by_delivery)
    return repo


async def _save(repo: EventRepository) -> None:
    await repo.save_received(
        delivery_id="new-delivery",
        event_type="pull_request",
        action="opened",
        repository_full_name="o/r",
        pr_number=1,
        head_sha="a" * 40,
        base_sha="b" * 40,
        author_login="dev",
        installation_id=None,
        unique_key="o/r#1@" + "a" * 40 + ":opened",
        raw_payload={},
    )


async def test_new_delivery_same_unique_key_is_duplicate() -> None:
    """Conflict on unique_key (different delivery_id) → DuplicateEventError, not a 500."""
    repo = _repo_with_insert_noop(existing_by_delivery=None)
    with pytest.raises(DuplicateEventError):
        await _save(repo)


async def test_redelivery_of_queued_event_is_duplicate() -> None:
    existing = MagicMock(processing_status=EventProcessingStatus.QUEUED)
    repo = _repo_with_insert_noop(existing_by_delivery=existing)
    with pytest.raises(DuplicateEventError):
        await _save(repo)


async def test_redelivery_of_failed_event_is_reprocessed() -> None:
    existing = MagicMock(processing_status=EventProcessingStatus.FAILED)
    repo = _repo_with_insert_noop(existing_by_delivery=existing)
    await _save(repo)  # no exception → gateway will re-queue it
