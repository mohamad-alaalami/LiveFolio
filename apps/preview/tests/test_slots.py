import pytest

from livefolio_preview.models import PreviewSlot
from livefolio_preview.slots import InMemorySlotAllocator


def test_slot_pool_enforces_hard_capacity_and_reuses_released_slot() -> None:
    allocator = InMemorySlotAllocator(
        [PreviewSlot(slotId="slot-01", distributionDomain="d111.cloudfront.net")]
    )
    slot = allocator.claim("preview-one", "portfolio-one", "project-one")
    assert slot.distributionDomain == "d111.cloudfront.net"

    with pytest.raises(RuntimeError, match="capacity limit"):
        allocator.claim("preview-two", "portfolio-two", "project-two")

    allocator.release("slot-01", "preview-one")
    reused = allocator.claim("preview-two", "portfolio-two", "project-two")
    assert reused.slotId == "slot-01"
