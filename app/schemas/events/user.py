"""Payload and event schemas for user account lifecycle events."""

import uuid

from pydantic import BaseModel, Field

from app.schemas.events.common import UtcDatetime
from app.schemas.events.envelope import EventEnvelope


class UserDeletedPayload(BaseModel):
    """Payload for 'user.deleted' event (v1).

    Emitted when a user account is deleted and PII is scrubbed.
    Downstream consumers: Object Storage Cleanup Worker, Notification Dispatcher.
    """

    user_id: uuid.UUID = Field(
        ...,
        description="Unique identifier of the deleted user.",
    )
    deleted_at: UtcDatetime = Field(
        ...,
        description="Timezone-aware UTC timestamp when the user account was deleted.",
    )
    image_object_keys: list[str] = Field(
        default_factory=list,
        description=(
            "List of S3 object keys associated with the user's cancelled "
            "reports to purge."
        ),
    )


class UserDeletedEvent(EventEnvelope[UserDeletedPayload]):
    """Event emitted when a user account has been deleted."""
