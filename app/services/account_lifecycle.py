"""Account Lifecycle Service (Milestone 2).

Manages secure authenticated user account deletion, PII anonymization,
session revocation, device token cleanup, active report/recovery request cancellation,
image object-storage deletion scheduling via transactional outbox, and audit logging.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    Match,
    MatchStatus,
    Notification,
    NotificationDelivery,
    NotificationPreference,
    RecoveryRequest,
    RecoveryRequestStatus,
    Report,
    ReportStatus,
    SecurityAuditLog,
    User,
    UserDailyQuota,
    UserDevice,
    UserSession,
)
from app.schemas.auth import AccountDeleteRequest, AccountDeleteResponse
from app.schemas.events.user import UserDeletedEvent
from app.services.auth import revoke_user_tokens, verify_password
from app.services.outbox import build_user_deleted_event, create_outbox_event
from app.services.storage import delete_image_from_s3

logger = logging.getLogger(__name__)

VALID_CONFIRMATION_PHRASES: frozenset[str] = frozenset(
    {"DELETE", "DELETE ACCOUNT", "DELETE MY ACCOUNT"}
)


async def delete_user_account(
    db: AsyncSession,
    user_id: uuid.UUID,
    delete_in: AccountDeleteRequest,
    current_user: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AccountDeleteResponse:
    """Executes atomic, authenticated, and idempotent user account deletion.

    Enforces:
    1. Ownership: Caller can only delete their own account.
    2. Re-authentication: Requires valid password verification.
    3. Explicit Confirmation: Requires explicit confirmation phrase.
    4. Concurrency Safety: Acquires row-level database lock (SELECT ... FOR UPDATE).
    5. Idempotency: Duplicate deletion calls return success without side effects.
    6. Complete PII Scrubbing: Name, email, and password hash are anonymized.
    7. Session Revocation: Active sessions are terminated immediately.
    8. Peripheral Cleanup: Device tokens, preferences, and notifications are purged.
    9. Report & Recovery Cancellation: Active reports and pending requests cancelled.
    10. Transactional Outbox: Emits 'user.deleted' domain event for S3 cleanup.
    11. Immutable Audit Logging: Commits SecurityAuditLog record.
    """
    # 1. Authorization & Ownership verification
    if current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unauthorized to delete another user's account.",
        )

    # 2. Re-authentication via password check
    if not verify_password(delete_in.password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password for account deletion.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 3. Explicit confirmation phrase verification
    confirmation_clean = delete_in.confirmation.strip().upper()
    if confirmation_clean not in VALID_CONFIRMATION_PHRASES:
        raise HTTPException(
            status_code=422,
            detail=(
                "Explicit confirmation required: enter 'DELETE' or "
                "'DELETE ACCOUNT' to confirm."
            ),
        )

    # 4. Concurrency lock on User row
    stmt = select(User).where(User.id == user_id).with_for_update()
    res = await db.execute(stmt)
    target_user = res.scalar_one_or_none()

    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    # 5. Idempotency check
    if target_user.is_deleted:
        logger.info(
            "Account deletion idempotent call for already deleted user %s", user_id
        )
        return AccountDeleteResponse(
            status="DELETED",
            message="Account has already been deleted.",
            deleted_at=target_user.deleted_at or datetime.now(UTC),
        )

    now = datetime.now(UTC)
    previous_role = target_user.role.value

    # 6. Irreversible PII scrubbing & deletion flags
    target_user.is_deleted = True
    target_user.deleted_at = now
    target_user.name = "Deleted User"
    # Anonymize email with unique collision-proof format; frees original email
    target_user.email = f"deleted_{target_user.id.hex}@deleted.invalid"
    target_user.password_hash = "DELETED_ACCOUNT_UNUSABLE_HASH"
    target_user.is_suspended = True
    target_user.suspended_until = None
    target_user.suspension_reason = "Account deleted by user"

    # 7. Session revocation
    await db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == target_user.id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    revoke_user_tokens(target_user.id)

    # 8. Peripheral data cleanup: Deliveries, devices, preferences,
    #    notifications, daily quotas.
    #    NotificationDelivery holds RESTRICT FKs to notifications and user_devices,
    #    so delivery rows must be removed first to preserve FK integrity.
    user_device_ids_subq = select(UserDevice.id).where(
        UserDevice.user_id == target_user.id
    )
    user_notif_ids_subq = select(Notification.id).where(
        Notification.user_id == target_user.id
    )
    await db.execute(
        delete(NotificationDelivery).where(
            or_(
                NotificationDelivery.user_device_id.in_(user_device_ids_subq),
                NotificationDelivery.notification_id.in_(user_notif_ids_subq),
            )
        )
    )
    await db.execute(delete(UserDevice).where(UserDevice.user_id == target_user.id))
    await db.execute(
        delete(NotificationPreference).where(
            NotificationPreference.user_id == target_user.id
        )
    )
    await db.execute(delete(Notification).where(Notification.user_id == target_user.id))
    await db.execute(
        delete(UserDailyQuota).where(UserDailyQuota.user_id == target_user.id)
    )

    # 9. Handle Reports, active Matches & Image object keys collection
    reports_stmt = (
        select(Report)
        .options(selectinload(Report.images))
        .where(Report.created_by_user_id == target_user.id)
        .with_for_update()
    )
    reports_res = await db.execute(reports_stmt)
    user_reports = reports_res.scalars().all()
    image_keys_raw: list[str] = []
    user_report_ids: list[uuid.UUID] = []

    for report in user_reports:
        user_report_ids.append(report.id)
        if report.status == ReportStatus.ACTIVE:
            report.status = ReportStatus.CANCELLED
        if not report.is_hidden:
            report.is_hidden = True
            report.hidden_reason = "Creator account deleted"
            report.hidden_at = now
        elif not report.hidden_reason:
            report.hidden_reason = "Creator account deleted"
        for img in report.images:
            image_keys_raw.append(img.object_key)

    image_keys_to_delete = list(dict.fromkeys(image_keys_raw))

    if user_report_ids:
        await db.execute(
            update(Match)
            .where(
                or_(
                    Match.report_missing_id.in_(user_report_ids),
                    Match.report_found_id.in_(user_report_ids),
                ),
                Match.status.in_([MatchStatus.ACTIVE, MatchStatus.SUPPRESSED]),
            )
            .values(
                status=MatchStatus.DISQUALIFIED,
                alert_eligible=False,
                updated_at=now,
            )
        )

    # 10. Handle Recovery Requests: cancel active requests and scrub ALL recovery
    #     verification secrets & private claim metadata across all statuses.
    # Requester side (active)
    await db.execute(
        update(RecoveryRequest)
        .where(
            RecoveryRequest.requester_id == target_user.id,
            RecoveryRequest.status.in_(
                [RecoveryRequestStatus.PENDING, RecoveryRequestStatus.ACCEPTED]
            ),
        )
        .values(
            status=RecoveryRequestStatus.CANCELLED,
            verification_response=None,
            message=None,
        )
    )
    # Recipient side (pending -> rejected, accepted -> cancelled)
    await db.execute(
        update(RecoveryRequest)
        .where(
            RecoveryRequest.recipient_id == target_user.id,
            RecoveryRequest.status == RecoveryRequestStatus.PENDING,
        )
        .values(
            status=RecoveryRequestStatus.REJECTED,
            verification_response=None,
            message=None,
        )
    )
    await db.execute(
        update(RecoveryRequest)
        .where(
            RecoveryRequest.recipient_id == target_user.id,
            RecoveryRequest.status == RecoveryRequestStatus.ACCEPTED,
        )
        .values(
            status=RecoveryRequestStatus.CANCELLED,
            verification_response=None,
            message=None,
        )
    )
    # Scrub verification secrets and private messages on ALL historical/terminal
    # recovery requests involving the deleted user.
    await db.execute(
        update(RecoveryRequest)
        .where(
            or_(
                RecoveryRequest.requester_id == target_user.id,
                RecoveryRequest.recipient_id == target_user.id,
            )
        )
        .values(
            verification_response=None,
            message=None,
        )
    )

    # 11. Transactional Outbox Event: 'user.deleted'
    outbox_event = build_user_deleted_event(
        user_id=target_user.id,
        deleted_at=now,
        image_object_keys=image_keys_to_delete,
    )
    await create_outbox_event(db, outbox_event)

    # 12. Security Audit Log (Append-only & immutable)
    audit_entry = SecurityAuditLog(
        admin_id=target_user.id,
        action="ACCOUNT_DELETED",
        target_type="USER",
        target_id=target_user.id,
        case_id=None,
        reason=delete_in.reason or "Self-service account deletion",
        before_state={"is_deleted": False, "role": previous_role},
        after_state={
            "is_deleted": True,
            "deleted_at": now.isoformat(),
            "reports_cancelled": len(user_reports),
            "images_scheduled_for_deletion": len(image_keys_to_delete),
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.add(audit_entry)

    await db.commit()
    logger.info("Successfully deleted user account %s", target_user.id)

    return AccountDeleteResponse(
        status="DELETED",
        message="Account successfully deleted and data scrubbed.",
        deleted_at=now,
    )


async def handle_user_deleted_cleanup(
    event: UserDeletedEvent,
    session: AsyncSession,
) -> None:
    """Asynchronous outbox consumer handler for 'user.deleted' events.

    Purges S3 image objects associated with the deleted user's reports.
    Designed to be completely idempotent and retryable:
    - S3 DeleteObject on already deleted objects returns success.
    - If S3 call fails due to network or service outage, raising an exception
      allows the transactional outbox / consumer retry worker to backoff and retry.
    """
    keys = event.payload.image_object_keys
    logger.info(
        "Processing user.deleted cleanup for user %s: %d image keys to purge",
        event.payload.user_id,
        len(keys),
    )

    for key in keys:
        try:
            await delete_image_from_s3(key)
        except Exception as exc:
            logger.error("Failed to delete S3 image %s: %s", key, exc)
            raise exc
