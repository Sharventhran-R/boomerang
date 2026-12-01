import enum
import uuid
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as pg_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.database import Base


class ConsumerEventStatus(enum.StrEnum):
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    QUARANTINED = "QUARANTINED"


class OutboxStatus(enum.StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"
    DEAD_LETTER = "DEAD_LETTER"


class ReportType(enum.StrEnum):
    MISSING = "MISSING"
    FOUND = "FOUND"


class ReportCategory(enum.StrEnum):
    ELECTRONICS = "ELECTRONICS"
    DOCUMENT = "DOCUMENT"
    WALLET = "WALLET"
    BAG = "BAG"
    KEYS = "KEYS"
    JEWELRY = "JEWELRY"
    PET = "PET"
    VEHICLE = "VEHICLE"
    CLOTHING = "CLOTHING"
    OTHER = "OTHER"


class ReportStatus(enum.StrEnum):
    ACTIVE = "ACTIVE"
    RESOLVED = "RESOLVED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class RecoveryRequestStatus(enum.StrEnum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"


class MatchStatus(enum.StrEnum):
    ACTIVE = "ACTIVE"
    SUPPRESSED = "SUPPRESSED"
    RESOLVED = "RESOLVED"
    DISQUALIFIED = "DISQUALIFIED"


class ScoreClassification(enum.StrEnum):
    HIGH_PRIORITY = "HIGH_PRIORITY"
    POSSIBLE_MATCH = "POSSIBLE_MATCH"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    DISQUALIFIED = "DISQUALIFIED"


class NotificationType(enum.StrEnum):
    MATCH_DETECTED = "MATCH_DETECTED"
    MATCH_HIGH_PRIORITY = "MATCH_HIGH_PRIORITY"
    MATCH_UPDATED = "MATCH_UPDATED"
    RECOVERY_REQUEST_RECEIVED = "RECOVERY_REQUEST_RECEIVED"
    RECOVERY_REQUEST_ACCEPTED = "RECOVERY_REQUEST_ACCEPTED"
    RECOVERY_REQUEST_REJECTED = "RECOVERY_REQUEST_REJECTED"
    RECOVERY_REQUEST_COMPLETED = "RECOVERY_REQUEST_COMPLETED"
    REPORT_STATUS_CHANGED = "REPORT_STATUS_CHANGED"
    REPORT_EXPIRING = "REPORT_EXPIRING"


class NotificationPriority(enum.StrEnum):
    HIGH = "HIGH"
    DEFAULT = "DEFAULT"
    LOW = "LOW"


class DevicePlatform(enum.StrEnum):
    ANDROID = "ANDROID"
    IOS = "IOS"
    WEB = "WEB"


class DeliveryStatus(enum.StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SENT = "SENT"
    FAILED = "FAILED"
    PERMANENTLY_FAILED = "PERMANENTLY_FAILED"
    EXPIRED = "EXPIRED"


class UserTrustTier(enum.StrEnum):
    NEW = "NEW"
    ESTABLISHED = "ESTABLISHED"
    TRUSTED = "TRUSTED"


class UserRole(enum.StrEnum):
    USER = "USER"
    ADMIN = "ADMIN"


class ModerationSubjectType(enum.StrEnum):
    REPORT = "REPORT"
    USER = "USER"
    RECOVERY_REQUEST = "RECOVERY_REQUEST"


class ModerationCategory(enum.StrEnum):
    FRAUD = "FRAUD"
    SPAM = "SPAM"
    DUPLICATE = "DUPLICATE"
    HARASSMENT = "HARASSMENT"
    POLICY_VIOLATION = "POLICY_VIOLATION"


class ModerationCaseStatus(enum.StrEnum):
    OPEN = "OPEN"
    UNDER_REVIEW = "UNDER_REVIEW"
    ACTION_TAKEN = "ACTION_TAKEN"
    DISMISSED = "DISMISSED"


class ModerationActionType(enum.StrEnum):
    HIDE_REPORT = "HIDE_REPORT"
    RESTORE_REPORT = "RESTORE_REPORT"
    SUSPEND_USER = "SUSPEND_USER"
    UNSUSPEND_USER = "UNSUSPEND_USER"
    DISMISS = "DISMISS"
    ADD_NOTE = "ADD_NOTE"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str] = mapped_column(String, unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    trust_tier: Mapped[UserTrustTier] = mapped_column(
        Enum(UserTrustTier, name="user_trust_tier_enum"),
        default=UserTrustTier.NEW,
        nullable=False,
    )
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role_enum"),
        default=UserRole.USER,
        nullable=False,
        server_default=UserRole.USER.value,
    )
    is_suspended: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false"
    )
    suspended_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    suspension_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false", index=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    @property
    def is_currently_suspended(self) -> bool:
        """Determines whether the user is actively suspended.

        If suspended_until is past, the temporary suspension has expired.
        """
        if not self.is_suspended:
            return False
        if self.suspended_until is not None:
            now = datetime.now(UTC)
            susp_dt = (
                self.suspended_until.replace(tzinfo=UTC)
                if self.suspended_until.tzinfo is None
                else self.suspended_until
            )
            if susp_dt <= now:
                return False
        return True

    @property
    def is_active(self) -> bool:
        """Determines whether the account is active (not deleted or suspended)."""
        return not self.is_deleted and not self.is_currently_suspended

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    reports: Mapped[list["Report"]] = relationship(
        "Report", back_populates="created_by", cascade="all, delete-orphan"
    )
    recovery_requests_sent: Mapped[list["RecoveryRequest"]] = relationship(
        "RecoveryRequest",
        foreign_keys="[RecoveryRequest.requester_id]",
        back_populates="requester",
        cascade="all, delete-orphan",
    )
    recovery_requests_received: Mapped[list["RecoveryRequest"]] = relationship(
        "RecoveryRequest",
        foreign_keys="[RecoveryRequest.recipient_id]",
        back_populates="recipient",
        cascade="all, delete-orphan",
    )
    sessions: Mapped[list["UserSession"]] = relationship(
        "UserSession", back_populates="user", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["Notification"]] = relationship(
        "Notification", back_populates="user"
    )
    devices: Mapped[list["UserDevice"]] = relationship(
        "UserDevice", back_populates="user"
    )
    notification_preferences: Mapped["NotificationPreference | None"] = relationship(
        "NotificationPreference",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    daily_quotas: Mapped[list["UserDailyQuota"]] = relationship(
        "UserDailyQuota", back_populates="user", cascade="all, delete-orphan"
    )


class UserDailyQuota(Base):
    __tablename__ = "user_daily_quotas"

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    quota_date: Mapped[date] = mapped_column(Date, nullable=False)
    missing_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    found_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", back_populates="daily_quotas")

    __table_args__ = (
        UniqueConstraint("user_id", "quota_date", name="uq_user_daily_quota_date"),
        Index("ix_user_daily_quotas_user_date", "user_id", "quota_date"),
    )


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    refresh_token_hash: Mapped[str] = mapped_column(String, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped["User"] = relationship("User", back_populates="sessions")


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("reward_amount >= 0", name="chk_reward_amount_positive"),
        Index(
            "ix_reports_status_hidden_created_at",
            "status",
            "is_hidden",
            "created_at",
        ),
        Index(
            "ix_reports_user_created_at",
            "created_by_user_id",
            "created_at",
        ),
        Index(
            "ix_reports_matching_filter",
            "type",
            "status",
            "is_hidden",
            "category",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[ReportType] = mapped_column(
        Enum(ReportType, name="report_type_enum"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[ReportCategory] = mapped_column(
        Enum(ReportCategory, name="report_category_enum"), nullable=False, index=True
    )

    # Geography type automatically creates a spatial GiST index
    location = mapped_column(
        Geography(geometry_type="POINT", srid=4326), nullable=False
    )

    event_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    reward_amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus, name="report_status_enum"),
        nullable=False,
        default=ReportStatus.ACTIVE,
        index=True,
    )
    is_hidden: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false", index=True
    )
    hidden_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    hidden_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    created_by: Mapped["User"] = relationship("User", back_populates="reports")
    images: Mapped[list["ReportImage"]] = relationship(
        "ReportImage", back_populates="report", cascade="all, delete-orphan"
    )
    recovery_requests: Mapped[list["RecoveryRequest"]] = relationship(
        "RecoveryRequest", back_populates="report", cascade="all, delete-orphan"
    )
    matches_as_missing: Mapped[list["Match"]] = relationship(
        "Match",
        foreign_keys="[Match.report_missing_id]",
        back_populates="report_missing",
    )
    matches_as_found: Mapped[list["Match"]] = relationship(
        "Match",
        foreign_keys="[Match.report_found_id]",
        back_populates="report_found",
    )


class ReportImage(Base):
    __tablename__ = "report_images"

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    object_key: Mapped[str] = mapped_column(String, nullable=False)
    content_type: Mapped[str] = mapped_column(String, nullable=False)
    file_size: Mapped[int] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    report: Mapped["Report"] = relationship("Report", back_populates="images")


class RecoveryRequest(Base):
    __tablename__ = "recovery_requests"
    __table_args__ = (
        CheckConstraint(
            "requester_id != recipient_id", name="chk_requester_not_recipient"
        ),
        Index(
            "ix_recovery_requests_requester_created",
            "requester_id",
            "created_at",
        ),
        Index(
            "ix_recovery_requests_recipient_created",
            "recipient_id",
            "created_at",
        ),
        Index(
            "ix_recovery_requests_report_status",
            "report_id",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requester_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recipient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    status: Mapped[RecoveryRequestStatus] = mapped_column(
        Enum(RecoveryRequestStatus, name="recovery_request_status_enum"),
        nullable=False,
        default=RecoveryRequestStatus.PENDING,
        index=True,
    )
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    requester_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    recipient_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    report: Mapped["Report"] = relationship(
        "Report", back_populates="recovery_requests"
    )
    requester: Mapped["User"] = relationship(
        "User", foreign_keys=[requester_id], back_populates="recovery_requests_sent"
    )
    recipient: Mapped["User"] = relationship(
        "User", foreign_keys=[recipient_id], back_populates="recovery_requests_received"
    )


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_status_next_retry",
            "status",
            "next_retry_at",
            "created_at",
        ),
        Index("ix_outbox_events_aggregate", "aggregate_type", "aggregate_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), unique=True, nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    event_version: Mapped[int] = mapped_column(nullable=False, default=1)
    aggregate_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), nullable=False, index=True
    )
    topic: Mapped[str] = mapped_column(String(255), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    status: Mapped[OutboxStatus] = mapped_column(
        Enum(OutboxStatus, name="outbox_status_enum"),
        nullable=False,
        default=OutboxStatus.PENDING,
        index=True,
    )
    retry_count: Mapped[int] = mapped_column(nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(nullable=False, default=5)

    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    next_retry_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ConsumerEvent(Base):
    __tablename__ = "consumer_events"
    __table_args__ = (
        UniqueConstraint(
            "consumer_name",
            "event_id",
            name="uq_consumer_events_consumer_event",
        ),
        Index(
            "ix_consumer_events_status_retry",
            "consumer_name",
            "status",
            "created_at",
        ),
        Index(
            "ix_consumer_events_topic_partition_offset",
            "topic",
            "partition",
            "offset",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    consumer_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    event_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    aggregate_type: Mapped[str] = mapped_column(String(50), nullable=False)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), nullable=False, index=True
    )
    topic: Mapped[str] = mapped_column(String(255), nullable=False)
    partition: Mapped[int] = mapped_column(nullable=False)
    offset: Mapped[int] = mapped_column(BigInteger, nullable=False)

    status: Mapped[ConsumerEventStatus] = mapped_column(
        Enum(ConsumerEventStatus, name="consumer_event_status_enum"),
        nullable=False,
        default=ConsumerEventStatus.COMPLETED,
        index=True,
    )
    retry_count: Mapped[int] = mapped_column(nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(nullable=False, default=3)

    error_category: Mapped[str | None] = mapped_column(String(50), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[Any | None] = mapped_column(JSONB, nullable=True)

    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint(
            "report_missing_id",
            "report_found_id",
            name="uq_matches_missing_found",
        ),
        CheckConstraint(
            "report_missing_id != report_found_id",
            name="chk_matches_distinct_reports",
        ),
        CheckConstraint(
            "composite_score >= 0.0 AND composite_score <= 100.0",
            name="chk_matches_composite_score",
        ),
        CheckConstraint(
            "raw_composite_score >= 0.0 AND raw_composite_score <= 100.0",
            name="chk_matches_raw_composite_score",
        ),
        CheckConstraint(
            "score_identity >= 0.0 AND score_identity <= 100.0",
            name="chk_matches_score_identity",
        ),
        CheckConstraint(
            "score_characteristics >= 0.0 AND score_characteristics <= 100.0",
            name="chk_matches_score_characteristics",
        ),
        CheckConstraint(
            "score_distance >= 0.0 AND score_distance <= 100.0",
            name="chk_matches_score_distance",
        ),
        CheckConstraint(
            "score_time >= 0.0 AND score_time <= 100.0",
            name="chk_matches_score_time",
        ),
        CheckConstraint(
            "contradiction_penalty >= 0.0",
            name="chk_matches_contradiction_penalty",
        ),
        CheckConstraint("scoring_version > 0", name="chk_matches_scoring_version"),
        Index("ix_matches_status_composite_score", "status", "composite_score"),
        Index("ix_matches_alert_eligible", "status", "alert_eligible"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    report_missing_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    report_found_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    status: Mapped[MatchStatus] = mapped_column(
        Enum(MatchStatus, name="match_status_enum"),
        nullable=False,
        default=MatchStatus.ACTIVE,
        index=True,
    )

    composite_score: Mapped[float] = mapped_column(Float, nullable=False)
    score_identity: Mapped[float] = mapped_column(Float, nullable=False)
    score_characteristics: Mapped[float] = mapped_column(Float, nullable=False)
    score_distance: Mapped[float] = mapped_column(Float, nullable=False)
    score_time: Mapped[float] = mapped_column(Float, nullable=False)
    raw_composite_score: Mapped[float] = mapped_column(Float, nullable=False)
    contradiction_penalty: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0
    )

    classification: Mapped[ScoreClassification] = mapped_column(
        Enum(ScoreClassification, name="score_classification_enum"),
        nullable=False,
        index=True,
    )
    alert_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    minimum_evidence_satisfied: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )

    evidence_summary: Mapped[str] = mapped_column(Text, nullable=False)
    explainability_details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )

    scoring_version: Mapped[int] = mapped_column(nullable=False, default=1)
    last_scored_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    report_missing: Mapped["Report"] = relationship(
        "Report", foreign_keys=[report_missing_id], back_populates="matches_as_missing"
    )
    report_found: Mapped["Report"] = relationship(
        "Report", foreign_keys=[report_found_id], back_populates="matches_as_found"
    )


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "deduplication_key", name="uq_notifications_user_dedup"
        ),
        Index(
            "ix_notifications_user_read_created",
            "user_id",
            "is_read",
            "created_at",
        ),
        Index(
            "ix_notifications_user_created_expires",
            "user_id",
            "created_at",
            "expires_at",
        ),
        Index("ix_notifications_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    type: Mapped[NotificationType] = mapped_column(
        Enum(NotificationType, name="notification_type_enum"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    priority: Mapped[NotificationPriority] = mapped_column(
        Enum(NotificationPriority, name="notification_priority_enum"),
        nullable=False,
        default=NotificationPriority.DEFAULT,
    )
    is_read: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deduplication_key: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    user: Mapped["User"] = relationship("User", back_populates="notifications")
    deliveries: Mapped[list["NotificationDelivery"]] = relationship(
        "NotificationDelivery",
        back_populates="notification",
    )


class UserDevice(Base):
    __tablename__ = "user_devices"
    __table_args__ = (
        UniqueConstraint("user_id", "device_id", name="uq_user_devices_user_device"),
        Index("ix_user_devices_user_active", "user_id", "is_active"),
        Index("ix_user_devices_fcm_token", "fcm_token"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    device_id: Mapped[str] = mapped_column(String(100), nullable=False)
    fcm_token: Mapped[str] = mapped_column(Text, nullable=False)
    platform: Mapped[DevicePlatform] = mapped_column(
        Enum(DevicePlatform, name="device_platform_enum"), nullable=False
    )
    device_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, index=True
    )

    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", back_populates="devices")
    deliveries: Mapped[list["NotificationDelivery"]] = relationship(
        "NotificationDelivery",
        back_populates="device",
    )


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"
    __table_args__ = (
        CheckConstraint(
            "match_min_score >= 0.0 AND match_min_score <= 100.0",
            name="chk_notif_pref_match_min_score",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    push_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    in_app_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    match_alerts_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    match_min_score: Mapped[float] = mapped_column(Float, nullable=False, default=75.0)
    match_high_priority_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    recovery_updates_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    report_status_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    quiet_hours_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    quiet_hours_start: Mapped[time | None] = mapped_column(Time, nullable=True)
    quiet_hours_end: Mapped[time | None] = mapped_column(Time, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship(
        "User", back_populates="notification_preferences"
    )


class NotificationDelivery(Base):
    __tablename__ = "notification_deliveries"
    __table_args__ = (
        UniqueConstraint(
            "notification_id",
            "user_device_id",
            name="uq_notification_deliveries_notif_device",
        ),
        Index("ix_notification_deliveries_status_retry", "status", "next_retry_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    notification_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("notifications.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    user_device_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_devices.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[DeliveryStatus] = mapped_column(
        Enum(DeliveryStatus, name="delivery_status_enum"),
        nullable=False,
        default=DeliveryStatus.PENDING,
        index=True,
    )
    retry_count: Mapped[int] = mapped_column(nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(nullable=False, default=3)
    fcm_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    notification: Mapped["Notification"] = relationship(
        "Notification", back_populates="deliveries"
    )
    device: Mapped["UserDevice"] = relationship(
        "UserDevice", back_populates="deliveries"
    )


class ModerationCase(Base):
    __tablename__ = "moderation_cases"
    __table_args__ = (
        Index("ix_moderation_cases_subject", "subject_type", "subject_id"),
        Index("ix_moderation_cases_status_created_at", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    subject_type: Mapped[ModerationSubjectType] = mapped_column(
        Enum(ModerationSubjectType, name="moderation_subject_type_enum"),
        nullable=False,
        index=True,
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), nullable=False, index=True
    )
    reported_user_id: Mapped[uuid.UUID | None] = mapped_column(
        pg_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    category: Mapped[ModerationCategory] = mapped_column(
        Enum(ModerationCategory, name="moderation_category_enum"),
        nullable=False,
        index=True,
    )
    status: Mapped[ModerationCaseStatus] = mapped_column(
        Enum(ModerationCaseStatus, name="moderation_case_status_enum"),
        default=ModerationCaseStatus.OPEN,
        nullable=False,
        index=True,
    )
    priority: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reporter_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    internal_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    action_taken: Mapped[ModerationActionType | None] = mapped_column(
        Enum(ModerationActionType, name="moderation_action_type_enum"),
        nullable=True,
    )
    assigned_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        pg_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    complaints: Mapped[list["ModerationComplaint"]] = relationship(
        "ModerationComplaint",
        back_populates="case",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    audit_logs: Mapped[list["SecurityAuditLog"]] = relationship(
        "SecurityAuditLog", back_populates="case", lazy="selectin"
    )


class ModerationComplaint(Base):
    __tablename__ = "moderation_complaints"
    __table_args__ = (
        UniqueConstraint(
            "reporter_user_id",
            "subject_type",
            "subject_id",
            name="uq_moderation_complaint_reporter_subject",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True),
        ForeignKey("moderation_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reporter_user_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subject_type: Mapped[ModerationSubjectType] = mapped_column(
        Enum(ModerationSubjectType, name="moderation_subject_type_enum"),
        nullable=False,
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), nullable=False, index=True
    )
    category: Mapped[ModerationCategory] = mapped_column(
        Enum(ModerationCategory, name="moderation_category_enum"),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    case: Mapped["ModerationCase"] = relationship(
        "ModerationCase", back_populates="complaints"
    )
    reporter: Mapped["User"] = relationship("User", foreign_keys=[reporter_user_id])


class SecurityAuditLog(Base):
    __tablename__ = "security_audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    admin_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    target_id: Mapped[uuid.UUID] = mapped_column(
        pg_UUID(as_uuid=True), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        pg_UUID(as_uuid=True),
        ForeignKey("moderation_cases.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    before_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    admin: Mapped["User"] = relationship("User", foreign_keys=[admin_id])
    case: Mapped["ModerationCase | None"] = relationship(
        "ModerationCase", back_populates="audit_logs"
    )
