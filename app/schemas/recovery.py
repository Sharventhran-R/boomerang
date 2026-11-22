import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.models import (
    RecoveryRequestStatus,
    ReportCategory,
    ReportStatus,
    ReportType,
)


def validate_clean_text(v: str | None) -> str | None:
    """Validates and cleans user-submitted text fields.

    Rejects null bytes and inappropriate control characters, and strips HTML tags.
    """
    if v is None:
        return None
    if "\x00" in v:
        raise ValueError("Null bytes are not permitted in text fields.")
    for ch in v:
        if ord(ch) < 32 and ch not in ("\n", "\r", "\t"):
            raise ValueError("Inappropriate control characters are not permitted.")
    # Strip any potential HTML tags to ensure text is purely plain text
    stripped = re.sub(r"<[^>]*>", "", v)
    return stripped.strip()


class CreateRecoveryRequest(BaseModel):
    report_id: uuid.UUID
    message: str | None = Field(default=None, max_length=2000)

    @field_validator("message")
    @classmethod
    def validate_message(cls, v: str | None) -> str | None:
        return validate_clean_text(v)


class UpdateRecoveryRequestStatus(BaseModel):
    status: RecoveryRequestStatus
    verification_response: str | None = Field(default=None, max_length=2000)

    @field_validator("status")
    @classmethod
    def disallow_client_completed(
        cls, v: RecoveryRequestStatus
    ) -> RecoveryRequestStatus:
        if v == RecoveryRequestStatus.COMPLETED:
            raise ValueError(
                "Direct transition to COMPLETED via status update is forbidden. "
                "Both participants must independently confirm physical handover "
                "via the confirm-handover action."
            )
        return v

    @field_validator("verification_response")
    @classmethod
    def validate_verification_response(cls, v: str | None) -> str | None:
        return validate_clean_text(v)


class RecoveryRequestUserResponse(BaseModel):
    id: uuid.UUID
    name: str
    email: str

    model_config = ConfigDict(from_attributes=True)


class RecoveryRequestReportResponse(BaseModel):
    id: uuid.UUID
    title: str
    type: ReportType
    category: ReportCategory
    status: ReportStatus

    model_config = ConfigDict(from_attributes=True)


class RecoveryRequestResponse(BaseModel):
    id: uuid.UUID
    report_id: uuid.UUID
    requester_id: uuid.UUID
    recipient_id: uuid.UUID
    status: RecoveryRequestStatus
    message: str | None = None
    verification_response: str | None = None
    requester_confirmed_at: datetime | None = None
    recipient_confirmed_at: datetime | None = None
    is_awaiting_counterparty_confirmation: bool = False
    created_at: datetime
    updated_at: datetime
    report: RecoveryRequestReportResponse | None = None
    requester: RecoveryRequestUserResponse | None = None
    recipient: RecoveryRequestUserResponse | None = None

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def compute_awaiting_status(self) -> "RecoveryRequestResponse":
        if self.status == RecoveryRequestStatus.ACCEPTED:
            req_c = self.requester_confirmed_at is not None
            rec_c = self.recipient_confirmed_at is not None
            self.is_awaiting_counterparty_confirmation = req_c != rec_c
        else:
            self.is_awaiting_counterparty_confirmation = False
        return self


class RecoveryRequestListResponse(BaseModel):
    items: list[RecoveryRequestResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
