import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.models import (
    ModerationActionType,
    ModerationCaseStatus,
    ModerationCategory,
    ModerationSubjectType,
)


class ComplaintCreate(BaseModel):
    subject_type: ModerationSubjectType
    subject_id: uuid.UUID
    category: ModerationCategory
    reason: str | None = Field(None, max_length=500)


class ComplaintResponse(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    subject_type: ModerationSubjectType
    subject_id: uuid.UUID
    category: ModerationCategory
    reason: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ModerationCaseAction(BaseModel):
    action: ModerationActionType
    reason: str = Field(..., min_length=3, max_length=500)
    internal_notes: str | None = Field(None, max_length=2000)
    suspension_days: int | None = Field(None, ge=1, le=365)
    suspended_until: datetime | None = None

    @model_validator(mode="after")
    def validate_suspension_expiry(self) -> "ModerationCaseAction":
        if self.action == ModerationActionType.SUSPEND_USER:
            if self.suspension_days is None and self.suspended_until is None:
                raise ValueError(
                    "Either suspension_days (>= 1) or a future suspended_until "
                    "timestamp is required for SUSPEND_USER"
                )
            if self.suspended_until is not None:
                now = datetime.now(UTC)
                target_dt = (
                    self.suspended_until.replace(tzinfo=UTC)
                    if self.suspended_until.tzinfo is None
                    else self.suspended_until
                )
                if target_dt <= now:
                    raise ValueError("suspended_until must be in the future")
        return self


class ModerationCaseNoteCreate(BaseModel):
    note: str = Field(..., min_length=1, max_length=2000)


class ModerationCaseResponse(BaseModel):
    id: uuid.UUID
    subject_type: ModerationSubjectType
    subject_id: uuid.UUID
    reported_user_id: uuid.UUID | None
    category: ModerationCategory
    status: ModerationCaseStatus
    priority: int
    reporter_count: int
    internal_notes: str | None
    resolution_reason: str | None
    action_taken: ModerationActionType | None
    assigned_admin_id: uuid.UUID | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    complaints: list[ComplaintResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class ModerationCaseListResponse(BaseModel):
    items: list[ModerationCaseResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class SecurityAuditLogResponse(BaseModel):
    id: uuid.UUID
    admin_id: uuid.UUID
    action: str
    target_type: str
    target_id: uuid.UUID
    case_id: uuid.UUID | None
    reason: str
    before_state: dict[str, Any] | None
    after_state: dict[str, Any] | None
    ip_address: str | None
    user_agent: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SecurityAuditLogListResponse(BaseModel):
    items: list[SecurityAuditLogResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
