from threading import RLock
from typing import Any

from botocore.exceptions import ClientError

from .models import PreviewSlot


class InMemorySlotAllocator:
    def __init__(self, slots: list[PreviewSlot]) -> None:
        self.slots = slots
        self.owners: dict[str, str] = {}
        self.lock = RLock()

    def claim(self, owner_session_id: str, portfolio_id: str, project_id: str) -> PreviewSlot:
        del portfolio_id, project_id
        with self.lock:
            for slot in self.slots:
                owner = self.owners.get(slot.slotId)
                if owner in {None, owner_session_id}:
                    self.owners[slot.slotId] = owner_session_id
                    return slot
        raise RuntimeError("preview capacity limit reached")

    def release(self, slot_id: str, owner_session_id: str) -> None:
        with self.lock:
            if self.owners.get(slot_id) == owner_session_id:
                self.owners.pop(slot_id, None)


class DynamoSlotAllocator:
    def __init__(self, table: Any, slots: list[PreviewSlot]) -> None:
        self.table = table
        self.slots = slots

    def claim(self, owner_session_id: str, portfolio_id: str, project_id: str) -> PreviewSlot:
        for slot in self.slots:
            try:
                self.table.put_item(
                    Item={
                        "entityKey": f"SLOT#{slot.slotId}",
                        "entityType": "PREVIEW_SLOT",
                        "payload": {
                            "slotId": slot.slotId,
                            "distributionDomain": slot.distributionDomain,
                            "ownerSessionId": owner_session_id,
                            "portfolioId": portfolio_id,
                            "projectId": project_id,
                        },
                    },
                    ConditionExpression=(
                        "attribute_not_exists(payload.ownerSessionId) OR "
                        "payload.ownerSessionId = :owner"
                    ),
                    ExpressionAttributeValues={":owner": owner_session_id},
                )
                return slot
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                    raise
        raise RuntimeError("preview capacity limit reached")

    def release(self, slot_id: str, owner_session_id: str) -> None:
        try:
            self.table.update_item(
                Key={"entityKey": f"SLOT#{slot_id}"},
                UpdateExpression=(
                    "REMOVE payload.ownerSessionId, payload.portfolioId, payload.projectId"
                ),
                ConditionExpression="payload.ownerSessionId = :owner",
                ExpressionAttributeValues={":owner": owner_session_id},
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise
