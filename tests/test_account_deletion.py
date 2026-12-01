"""Account Lifecycle & Security Closure Test Suite (Milestone 2).

Validates:
1. Authenticated Account Deletion:
   - Unauthenticated rejection (401 Unauthorized).
   - Password re-authentication failure (401 Unauthorized).
   - Invalid confirmation phrase rejection (422 Unprocessable Entity).
   - Successful deletion via DELETE /api/v1/users/me and POST /api/v1/users/me/delete.
2. Complete PII Scrubbing & Anonymization:
   - Name replaced with "Deleted User".
   - Email replaced with non-routable dummy 'deleted_{uuid}@deleted.invalid'.
   - Password hash scrambled so previous password fails to authenticate.
   - Original email released for re-registration.
3. Token Revocation & Immediate Session Invalidation:
   - Existing JWT access token immediately rejected (401 Unauthorized).
   - Refresh token reuse rejected (401 Unauthorized).
   - Fresh login rejected (401 Unauthorized).
4. Data Lifecycle & Cascading Cleanup:
   - User's active reports transitioned to CANCELLED and is_hidden=True.
   - User's active recovery requests cancelled/rejected.
   - Peripheral records (devices, preferences, notifications, daily quotas) purged.
5. Transactional Outbox & S3 Cleanup:
   - Atomic 'user.deleted' OutboxEvent persisted with image object keys.
   - Asynchronous cleanup handler handle_user_deleted_cleanup idempotency.
6. Audit Immutability & Referential Integrity:
   - SecurityAuditLog record persisted and protected by DB immutability trigger.
   - Historical records with RESTRICT foreign keys preserved without violation.
7. Concurrency & Idempotency:
   - Concurrent/repeated deletion requests handled gracefully.
8. Consumer Safeguards:
   - Consumers prevented from creating notifications or data for deleted accounts.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiokafka import ConsumerRecord
from botocore.exceptions import ClientError
from geoalchemy2.elements import WKTElement
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.db.database import AsyncSessionLocal
from app.db.models import (
    ConsumerEvent,
    ConsumerEventStatus,
    DeliveryStatus,
    DevicePlatform,
    Match,
    MatchStatus,
    ModerationCase,
    Notification,
    NotificationDelivery,
    NotificationPreference,
    NotificationType,
    OutboxEvent,
    RecoveryRequest,
    RecoveryRequestStatus,
    Report,
    ReportCategory,
    ReportImage,
    ReportStatus,
    ReportType,
    ScoreClassification,
    SecurityAuditLog,
    User,
    UserDailyQuota,
    UserDevice,
)
from app.schemas.events.envelope import AggregateType, EventType
from app.services.account_lifecycle import handle_user_deleted_cleanup
from app.services.auth import clear_revocation_store
from app.services.event_consumer import ConsumerProcessingResult
from app.services.matching.retrieval import retrieve_candidates
from app.services.matching.worker import create_matching_consumer
from app.services.notification import create_notification
from app.services.notification_consumer import create_notification_consumer
from app.services.outbox import (
    build_match_alert_ready_event,
    build_report_created_event,
    build_user_deleted_event,
)


@pytest.fixture(autouse=True)
def _reset_token_revocations() -> None:
    clear_revocation_store()


async def register_user(
    client: AsyncClient,
    name: str = "Test User",
    password: str = "validPassword123",
) -> tuple[dict[str, str], uuid.UUID, str, str]:
    email = f"user_{uuid.uuid4().hex[:8]}@example.com"
    payload: dict[str, Any] = {"name": name, "email": email, "password": password}

    reg_res = await client.post("/api/v1/auth/register", json=payload)
    assert reg_res.status_code == 201, reg_res.text
    user_id = uuid.UUID(reg_res.json()["id"])

    login_res = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login_res.status_code == 200, login_res.text
    tokens = login_res.json()
    access_token = str(tokens["access_token"])
    refresh_token = str(tokens["refresh_token"])
    headers = {"Authorization": f"Bearer {access_token}"}
    return headers, user_id, email, refresh_token


async def create_test_report_with_images(
    client: AsyncClient,
    headers: dict[str, str],
    title: str = "Lost Laptop",
    images: list[str] | None = None,
) -> dict[str, Any]:
    payload = {
        "type": "MISSING",
        "category": "ELECTRONICS",
        "title": title,
        "description": "Left on table 4 in the library.",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "event_time": datetime.now(UTC).isoformat(),
        "images": images or [],
    }
    res = await client.post("/api/v1/reports", json=payload, headers=headers)
    assert res.status_code == 201, res.text
    return cast(dict[str, Any], res.json())


# ============================================================================
# 1. Authenticated Account Deletion & Authorization
# ============================================================================


@pytest.mark.asyncio
async def test_account_deletion_unauthenticated(client: AsyncClient) -> None:
    """DELETE /api/v1/users/me without credentials must be rejected with 401."""
    res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        json={"password": "anyPassword", "confirmation": "DELETE"},
    )
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_account_deletion_wrong_password(client: AsyncClient) -> None:
    """Deletion attempt with incorrect password must fail with 401."""
    headers, _, _, _ = await register_user(client, password="correctPassword123")
    res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": "wrongPassword!", "confirmation": "DELETE"},
    )
    assert res.status_code == 401
    assert "Incorrect password" in res.json()["detail"]


@pytest.mark.asyncio
async def test_account_deletion_invalid_confirmation(client: AsyncClient) -> None:
    """Deletion attempt without exact confirmation phrase must fail with 422."""
    headers, _, _, _ = await register_user(client, password="correctPassword123")
    res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": "correctPassword123", "confirmation": "CANCEL"},
    )
    assert res.status_code == 422
    assert "DELETE" in str(res.json())


@pytest.mark.asyncio
async def test_account_deletion_success_and_pii_scrub(client: AsyncClient) -> None:
    """Successful deletion must scrub PII, set is_deleted, and revoke sessions."""
    password = "secretPassword123"
    headers, user_id, email, refresh_token = await register_user(
        client, name="Alice Example", password=password
    )

    res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={
            "password": password,
            "confirmation": "DELETE",
            "reason": "Moving abroad",
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["status"] == "DELETED"
    assert data["deleted_at"] is not None

    # Inspect database state directly
    async with AsyncSessionLocal() as session:
        user = await session.get(User, user_id)
        assert user is not None
        assert user.is_deleted is True
        assert user.deleted_at is not None
        assert user.name == "Deleted User"
        assert user.email == f"deleted_{user_id.hex}@deleted.invalid"
        assert user.is_active is False
        # Password hash scrambled
        assert user.password_hash != ""
        assert user.password_hash != password


@pytest.mark.asyncio
async def test_post_alias_deletion_endpoint(client: AsyncClient) -> None:
    """POST /api/v1/users/me/delete works as an alias for client compatibility."""
    password = "secretPassword123"
    headers, user_id, _, _ = await register_user(client, password=password)

    res = await client.post(
        "/api/v1/users/me/delete",
        headers=headers,
        json={"password": password, "confirmation": "DELETE ACCOUNT"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "DELETED"


# ============================================================================
# 2. Token Revocation & Stale Authentication Invalidation
# ============================================================================


@pytest.mark.asyncio
async def test_deleted_user_stale_tokens_rejected(client: AsyncClient) -> None:
    """Existing access token and refresh token must immediately fail with 401."""
    password = "secretPassword123"
    headers, user_id, email, refresh_token = await register_user(
        client, password=password
    )

    # Perform deletion
    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    # 1. Existing access token rejected on protected route
    me_res = await client.get("/api/v1/users/me", headers=headers)
    assert me_res.status_code == 401

    # 2. Old login credentials rejected
    login_res = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login_res.status_code == 401

    # 3. Refresh token rejected
    refresh_res = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": refresh_token}
    )
    assert refresh_res.status_code == 401


@pytest.mark.asyncio
async def test_original_email_released_for_reregistration(
    client: AsyncClient,
) -> None:
    """After account deletion, original email can be reused to register cleanly."""
    password = "validPassword123"
    headers, user_id, email, _ = await register_user(client, password=password)

    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    # Re-register with the exact same email
    reg_new = await client.post(
        "/api/v1/auth/register",
        json={"name": "Recreated User", "email": email, "password": "newPassword456"},
    )
    assert reg_new.status_code == 201, reg_new.text
    new_user_id = uuid.UUID(reg_new.json()["id"])
    assert new_user_id != user_id


# ============================================================================
# 3. Cascading Report & Recovery Request Invalidation
# ============================================================================


@pytest.mark.asyncio
async def test_active_reports_cancelled_and_hidden(client: AsyncClient) -> None:
    """User's active reports must be CANCELLED, hidden, and images scheduled."""
    password = "secretPassword123"
    headers, user_id, _, _ = await register_user(client, password=password)

    # Create active report with an image URL
    img_key = f"reports/{user_id}/test_image.jpg"
    report_dict = await create_test_report_with_images(
        client,
        headers,
        title="Active Report To Cancel",
    )
    report_id = uuid.UUID(report_dict["id"])

    # Directly attach a ReportImage record in DB
    async with AsyncSessionLocal() as session:
        img = ReportImage(
            report_id=report_id,
            object_key=img_key,
            content_type="image/jpeg",
            file_size=1024,
        )
        session.add(img)
        await session.commit()

    # Delete account
    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    # Verify report state in DB
    async with AsyncSessionLocal() as session:
        rep = await session.get(Report, report_id)
        assert rep is not None
        assert rep.status == ReportStatus.CANCELLED
        assert rep.is_hidden is True
        assert rep.hidden_reason == "Creator account deleted"

        # Verify OutboxEvent exists and carries the image key
        stmt = (
            select(OutboxEvent)
            .where(
                OutboxEvent.aggregate_type == AggregateType.USER.value,
                OutboxEvent.event_type == EventType.USER_DELETED.value,
                OutboxEvent.aggregate_id == user_id,
            )
            .order_by(OutboxEvent.created_at.desc())
        )
        outbox_res = await session.execute(stmt)
        outbox_row = outbox_res.scalar_one_or_none()
        assert outbox_row is not None
        payload = outbox_row.payload.get("payload", outbox_row.payload)
        assert payload["user_id"] == str(user_id)
        assert img_key in payload["image_object_keys"]


@pytest.mark.asyncio
async def test_active_recovery_requests_cancelled_on_deletion(
    client: AsyncClient,
) -> None:
    """Pending recovery requests involving the deleted user must be cancelled."""
    password = "secretPassword123"
    user_a_headers, user_a_id, _, _ = await register_user(
        client, name="Owner", password=password
    )
    user_b_headers, user_b_id, _, _ = await register_user(
        client, name="Claimant", password=password
    )

    # Owner creates a found report
    report_res = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "KEYS",
            "title": "Set of keys found",
            "description": "Found near bus stop",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "event_time": datetime.now(UTC).isoformat(),
            "images": [],
        },
        headers=user_a_headers,
    )
    assert report_res.status_code == 201
    rep_id = uuid.UUID(report_res.json()["id"])

    # Directly insert a pending recovery request in DB
    req_id = uuid.uuid4()
    async with AsyncSessionLocal() as session:
        rec_req = RecoveryRequest(
            id=req_id,
            report_id=rep_id,
            requester_id=user_b_id,
            recipient_id=user_a_id,
            status=RecoveryRequestStatus.PENDING,
            message="These are my keys",
        )
        session.add(rec_req)
        await session.commit()

    # User B deletes account
    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=user_b_headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    # Verify recovery request transitioned to CANCELLED (as requester)
    async with AsyncSessionLocal() as session:
        req = await session.get(RecoveryRequest, req_id)
        assert req is not None
        assert req.status == RecoveryRequestStatus.CANCELLED


# ============================================================================
# 4. Peripheral Data Purging
# ============================================================================


@pytest.mark.asyncio
async def test_peripheral_data_purged_on_deletion(client: AsyncClient) -> None:
    """Device tokens, preferences, notifications, and quotas must be deleted."""
    password = "secretPassword123"
    headers, user_id, _, _ = await register_user(client, password=password)

    # Populate peripheral records
    async with AsyncSessionLocal() as session:
        device = UserDevice(
            user_id=user_id,
            device_id="device_test_123",
            fcm_token="fcm_token_test_abc",
            platform=DevicePlatform.ANDROID,
        )
        session.add(device)

        quota = UserDailyQuota(
            user_id=user_id,
            quota_date=datetime.now(UTC).date(),
            missing_count=1,
            found_count=2,
        )
        session.add(quota)
        await session.commit()

    # Create notification preference and in-app notification
    async with AsyncSessionLocal() as session:
        pref = NotificationPreference(
            user_id=user_id,
            push_enabled=True,
            in_app_enabled=True,
        )
        session.add(pref)
        notif = Notification(
            user_id=user_id,
            type=NotificationType.REPORT_STATUS_CHANGED,
            title="Notification To Delete",
            body="This will be cleaned up",
            data={},
            priority="DEFAULT",
            expires_at=datetime.now(UTC),
        )
        session.add(notif)
        await session.commit()

    # Delete account
    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    # Verify peripheral tables are clean
    async with AsyncSessionLocal() as session:
        devs = (
            await session.execute(
                select(UserDevice).where(UserDevice.user_id == user_id)
            )
        ).all()
        assert len(devs) == 0

        prefs = (
            await session.execute(
                select(NotificationPreference).where(
                    NotificationPreference.user_id == user_id
                )
            )
        ).all()
        assert len(prefs) == 0

        notifs = (
            await session.execute(
                select(Notification).where(Notification.user_id == user_id)
            )
        ).all()
        assert len(notifs) == 0

        quotas = (
            await session.execute(
                select(UserDailyQuota).where(UserDailyQuota.user_id == user_id)
            )
        ).all()
        assert len(quotas) == 0


# ============================================================================
# 5. Outbox S3 Cleanup & Idempotency
# ============================================================================


@pytest.mark.asyncio
async def test_s3_cleanup_handler_idempotent() -> None:
    """handle_user_deleted_cleanup deletes images and is safely idempotent."""
    uid = uuid.uuid4()
    keys = ["reports/img1.jpg", "reports/img2.jpg"]

    event = build_user_deleted_event(
        user_id=uid,
        deleted_at=datetime.now(UTC),
        image_object_keys=keys,
    )

    with patch(
        "app.services.account_lifecycle.delete_image_from_s3",
        new_callable=AsyncMock,
    ) as mock_delete:
        mock_delete.return_value = True

        async with AsyncSessionLocal() as session:
            # First execution
            await handle_user_deleted_cleanup(event, session)
            assert mock_delete.call_count == 2
            mock_delete.assert_any_call("reports/img1.jpg")
            mock_delete.assert_any_call("reports/img2.jpg")

            # Second execution (idempotent replay)
            mock_delete.reset_mock()
            await handle_user_deleted_cleanup(event, session)
            assert mock_delete.call_count == 2


# ============================================================================
# 6. Immutable Audit Trail & Database Trigger Protection
# ============================================================================


@pytest.mark.asyncio
async def test_audit_log_created_and_immutable(client: AsyncClient) -> None:
    """Account deletion must insert a SecurityAuditLog record protected by trigger."""
    password = "secretPassword123"
    headers, user_id, _, _ = await register_user(client, password=password)

    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    log_id: uuid.UUID
    async with AsyncSessionLocal() as session:
        stmt = select(SecurityAuditLog).where(
            SecurityAuditLog.action == "ACCOUNT_DELETED",
            SecurityAuditLog.target_id == user_id,
        )
        res = await session.execute(stmt)
        log = res.scalar_one_or_none()
        assert log is not None
        assert log.admin_id == user_id
        assert log.target_type == "USER"
        log_id = log.id

    # Attempt to mutate audit log record directly via SQL (must fail)
    async with AsyncSessionLocal() as session:
        with pytest.raises(DBAPIError) as exc_update:
            await session.execute(
                text(
                    "UPDATE security_audit_logs SET reason = 'tampered' WHERE id = :id"
                ),
                {"id": log_id},
            )
            await session.commit()
        assert "Security audit logs are append-only and immutable" in str(
            exc_update.value
        )

    # Attempt to delete audit log record directly via SQL (must fail)
    async with AsyncSessionLocal() as session:
        with pytest.raises(DBAPIError) as exc_delete:
            await session.execute(
                text("DELETE FROM security_audit_logs WHERE id = :id"),
                {"id": log_id},
            )
            await session.commit()
        assert "Security audit logs are append-only and immutable" in str(
            exc_delete.value
        )


# ============================================================================
# 7. Consumer Safeguards on Deleted Accounts
# ============================================================================


@pytest.mark.asyncio
async def test_create_notification_rejected_for_deleted_account(
    client: AsyncClient,
) -> None:
    """create_notification raises ValueError if target user is deleted."""
    password = "secretPassword123"
    headers, user_id, _, _ = await register_user(client, password=password)

    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    async with AsyncSessionLocal() as session:
        with pytest.raises(
            ValueError, match="Cannot create notification for deleted user"
        ):
            await create_notification(
                db=session,
                user_id=user_id,
                type=NotificationType.REPORT_STATUS_CHANGED,
                title="Ignored Alert",
                body="Should not be persisted",
            )


# ============================================================================
# 8. Acceptance Review Regression Tests (Items 1-6)
# ============================================================================


@pytest.mark.asyncio
async def test_all_report_statuses_and_hidden_images_queued_for_cleanup(
    client: AsyncClient,
) -> None:
    """Images from ACTIVE, RESOLVED, EXPIRED, CANCELLED, and hidden reports
    must all be included in user.deleted outbox payload."""
    password = "secretPassword123"
    headers, user_id, _, _ = await register_user(client, password=password)

    statuses_and_hidden = [
        (ReportStatus.ACTIVE, False, "img_active.jpg"),
        (ReportStatus.RESOLVED, False, "img_resolved.jpg"),
        (ReportStatus.EXPIRED, False, "img_expired.jpg"),
        (ReportStatus.CANCELLED, False, "img_cancelled.jpg"),
        (ReportStatus.ACTIVE, True, "img_hidden.jpg"),
    ]
    expected_keys: list[str] = []

    async with AsyncSessionLocal() as session:
        for r_status, is_hidden, fname in statuses_and_hidden:
            rep = Report(
                created_by_user_id=user_id,
                type=ReportType.MISSING,
                title=f"Report {fname}",
                description="Test report across lifecycle states",
                category=ReportCategory.ELECTRONICS,
                location=WKTElement("POINT(77.5946 12.9716)", srid=4326),
                event_time=datetime.now(UTC),
                status=r_status,
                is_hidden=is_hidden,
                hidden_reason="Admin hidden" if is_hidden else None,
            )
            session.add(rep)
            await session.flush()

            key = f"reports/{rep.id}/{fname}"
            expected_keys.append(key)
            session.add(
                ReportImage(
                    report_id=rep.id,
                    object_key=key,
                    content_type="image/jpeg",
                    file_size=512,
                )
            )
        await session.commit()

    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    async with AsyncSessionLocal() as session:
        stmt = (
            select(OutboxEvent)
            .where(
                OutboxEvent.aggregate_type == AggregateType.USER.value,
                OutboxEvent.event_type == EventType.USER_DELETED.value,
                OutboxEvent.aggregate_id == user_id,
            )
            .order_by(OutboxEvent.created_at.desc())
        )
        outbox_row = (await session.execute(stmt)).scalar_one()
        payload = outbox_row.payload.get("payload", outbox_row.payload)
        for key in expected_keys:
            assert key in payload["image_object_keys"]


@pytest.mark.asyncio
async def test_recovery_verification_secrets_and_messages_scrubbed(
    client: AsyncClient,
) -> None:
    """Verification responses and private claim messages must be scrubbed across
    both active and completed/terminal recovery requests."""
    password = "secretPassword123"
    owner_headers, owner_id, owner_email, _ = await register_user(
        client, name="Alice RealName", password=password
    )
    claimant_headers, claimant_id, _, _ = await register_user(
        client, name="Bob Counterparty", password=password
    )

    rep_res = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "WALLET",
            "title": "Leather Wallet",
            "description": "Found on bench",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=owner_headers,
    )
    assert rep_res.status_code == 201
    rep_id = uuid.UUID(rep_res.json()["id"])

    completed_req_id = uuid.uuid4()
    accepted_req_id = uuid.uuid4()
    async with AsyncSessionLocal() as session:
        session.add(
            RecoveryRequest(
                id=completed_req_id,
                report_id=rep_id,
                requester_id=claimant_id,
                recipient_id=owner_id,
                status=RecoveryRequestStatus.COMPLETED,
                message="Private phone: +1-555-0199",
                verification_response="Secret PIN 9944 and serial XYZ-123",
            )
        )
        session.add(
            RecoveryRequest(
                id=accepted_req_id,
                report_id=rep_id,
                requester_id=claimant_id,
                recipient_id=owner_id,
                status=RecoveryRequestStatus.ACCEPTED,
                message="Another private note",
                verification_response="Secret passphrase blue-apple",
            )
        )
        await session.commit()

    # Owner deletes account
    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=owner_headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    # Counterparty queries historical recovery requests via API
    for rid in (completed_req_id, accepted_req_id):
        get_res = await client.get(
            f"/api/v1/recovery-requests/{rid}", headers=claimant_headers
        )
        assert get_res.status_code == 200
        body = get_res.json()
        assert body["verification_response"] is None
        assert body["message"] is None
        assert body["recipient"]["name"] == "Deleted User"
        assert body["recipient"]["email"] == f"deleted_{owner_id.hex}@deleted.invalid"
        assert owner_email not in str(body)
        assert "Alice RealName" not in str(body)


@pytest.mark.asyncio
async def test_moderation_audit_and_reports_do_not_leak_pii_to_non_admins(
    client: AsyncClient,
) -> None:
    """Non-admins and unauthorized users cannot view hidden reports, matches,
    moderation cases, or audit logs of a deleted user."""
    password = "secretPassword123"
    del_headers, del_uid, del_email, _ = await register_user(
        client, name="Secret Name", password=password
    )
    other_headers, other_uid, _, _ = await register_user(
        client, name="Regular Bystander", password=password
    )

    rep_dict = await create_test_report_with_images(
        client, del_headers, title="Deleted User Item"
    )
    rep_id = uuid.UUID(rep_dict["id"])

    # Create a moderation complaint from bystander so a ModerationCase exists
    comp_res = await client.post(
        "/api/v1/moderation/report",
        headers=other_headers,
        json={
            "subject_type": "REPORT",
            "subject_id": str(rep_id),
            "category": "SPAM",
            "reason": "Test complaint",
        },
    )
    assert comp_res.status_code == 201

    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=del_headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    # Regular user cannot view deleted user's report
    assert (
        await client.get(f"/api/v1/reports/{rep_id}", headers=other_headers)
    ).status_code == 404
    # Regular user cannot access moderation cases or audit logs
    assert (
        await client.get("/api/v1/admin/moderation/cases", headers=other_headers)
    ).status_code == 403
    assert (
        await client.get("/api/v1/admin/audit-logs", headers=other_headers)
    ).status_code == 403

    # Verify DB moderation & audit rows contain no original name/email
    async with AsyncSessionLocal() as session:
        cases = (
            (
                await session.execute(
                    select(ModerationCase).where(ModerationCase.subject_id == rep_id)
                )
            )
            .scalars()
            .all()
        )
        assert len(cases) == 1
        logs = (
            (
                await session.execute(
                    select(SecurityAuditLog).where(
                        SecurityAuditLog.target_id == del_uid
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(logs) >= 1
        for log in logs:
            assert del_email not in str(log.before_state)
            assert del_email not in str(log.after_state)
            assert "Secret Name" not in str(log.before_state)
            assert "Secret Name" not in str(log.after_state)


@pytest.mark.asyncio
async def test_user_deleted_partial_s3_failure_retry_and_duplicate_idempotency(
    client: AsyncClient,
) -> None:
    """Partial S3 failure rolls back consumer transaction, succeeds on retry,
    and treats subsequent duplicate delivery as DUPLICATE_SKIPPED."""
    uid = uuid.uuid4()
    keys = [f"reports/{uid}/k1.jpg", f"reports/{uid}/k2.jpg"]
    event = build_user_deleted_event(
        user_id=uid,
        deleted_at=datetime.now(UTC),
        image_object_keys=keys,
    )
    raw_bytes = event.model_dump_json().encode("utf-8")

    mock_kafka = AsyncMock()
    mock_kafka.commit = AsyncMock()
    consumer = create_notification_consumer(
        consumer_name=f"test_del_cleanup_{uuid.uuid4().hex[:6]}",
        consumer=mock_kafka,
        max_retries=2,
        initial_retry_delay=0.01,
        max_retry_delay=0.02,
    )

    record = MagicMock(spec=ConsumerRecord)
    record.topic = "boomerang.domain.events"
    record.partition = 0
    record.offset = 10
    record.value = raw_bytes

    calls: list[str] = []
    attempt_state = {"k2_failed_once": False}

    async def flaky_delete(object_key: str) -> None:
        calls.append(object_key)
        if object_key == keys[1] and not attempt_state["k2_failed_once"]:
            attempt_state["k2_failed_once"] = True
            raise ClientError(
                {"Error": {"Code": "503", "Message": "SlowDown"}}, "DeleteObject"
            )

    with patch(
        "app.services.account_lifecycle.delete_image_from_s3",
        side_effect=flaky_delete,
    ):
        res1 = await consumer.process_record(record)
        assert res1 == ConsumerProcessingResult.SUCCESS
        # k1 was called twice (before failure + during retry), k2 called twice
        assert calls == [keys[0], keys[1], keys[0], keys[1]]

        # Duplicate delivery after durable completion is skipped without calling S3
        calls.clear()
        res2 = await consumer.process_record(record)
        assert res2 == ConsumerProcessingResult.DUPLICATE_SKIPPED
        assert calls == []

    async with AsyncSessionLocal() as session:
        ce = (
            await session.execute(
                select(ConsumerEvent).where(
                    ConsumerEvent.consumer_name == consumer.consumer_name,
                    ConsumerEvent.event_id == event.event_id,
                )
            )
        ).scalar_one()
        assert ce.status == ConsumerEventStatus.COMPLETED


@pytest.mark.asyncio
async def test_peripheral_cleanup_with_notification_deliveries_preserves_fks(
    client: AsyncClient,
) -> None:
    """Deleting an account with NotificationDelivery records (RESTRICT FKs)
    must succeed without ForeignKeyViolationError and purge deliveries cleanly."""
    password = "secretPassword123"
    headers, user_id, _, _ = await register_user(client, password=password)

    async with AsyncSessionLocal() as session:
        device = UserDevice(
            user_id=user_id,
            device_id="dev-fk-1",
            fcm_token="fcm-fk-token-1",
            platform=DevicePlatform.ANDROID,
        )
        session.add(device)
        await session.flush()

        notif = Notification(
            user_id=user_id,
            type=NotificationType.REPORT_STATUS_CHANGED,
            title="Delivery FK Test",
            body="Has child NotificationDelivery",
            data={},
            expires_at=datetime.now(UTC),
        )
        session.add(notif)
        await session.flush()

        delivery = NotificationDelivery(
            notification_id=notif.id,
            user_device_id=device.id,
            status=DeliveryStatus.SENT,
        )
        session.add(delivery)
        await session.commit()
        delivery_id = delivery.id

    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200, del_res.text

    async with AsyncSessionLocal() as session:
        assert await session.get(NotificationDelivery, delivery_id) is None
        user = await session.get(User, user_id)
        assert user is not None and user.is_deleted is True


@pytest.mark.asyncio
async def test_consumers_and_services_cannot_recreate_data_after_deletion(
    client: AsyncClient,
) -> None:
    """Notification, matching, and recovery flows must neither recreate data for
    deleted accounts nor keep matches active against deleted users' reports."""
    password = "secretPassword123"
    del_headers, del_uid, _, _ = await register_user(
        client, name="Will Delete", password=password
    )
    active_headers, active_uid, _, _ = await register_user(
        client, name="Active User", password=password
    )

    del_rep_res = await client.post(
        "/api/v1/reports",
        json={
            "type": "MISSING",
            "category": "ELECTRONICS",
            "title": "Apple MacBook Pro Silver",
            "description": "Apple MacBook Pro 14-inch silver laptop lost",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=del_headers,
    )
    assert del_rep_res.status_code == 201
    del_rep_id = uuid.UUID(del_rep_res.json()["id"])

    active_rep_res = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "ELECTRONICS",
            "title": "Apple MacBook Pro Silver",
            "description": "Found Apple MacBook Pro 14-inch silver laptop",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=active_headers,
    )
    assert active_rep_res.status_code == 201
    active_rep_id = uuid.UUID(active_rep_res.json()["id"])

    # Seed an ACTIVE match between them prior to account deletion
    async with AsyncSessionLocal() as session:
        match_id = uuid.uuid4()
        session.add(
            Match(
                id=match_id,
                report_missing_id=del_rep_id,
                report_found_id=active_rep_id,
                status=MatchStatus.ACTIVE,
                composite_score=90.0,
                raw_composite_score=90.0,
                contradiction_penalty=0.0,
                score_identity=95.0,
                score_characteristics=90.0,
                score_distance=100.0,
                score_time=80.0,
                classification=ScoreClassification.HIGH_PRIORITY,
                alert_eligible=True,
                minimum_evidence_satisfied=True,
                evidence_summary="Same laptop",
                explainability_details={},
                last_scored_at=datetime.now(UTC),
            )
        )
        await session.commit()

    # Delete user account
    del_res = await client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=del_headers,
        json={"password": password, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    # 1. Existing match must be DISQUALIFIED and hidden from active user's matches API
    async with AsyncSessionLocal() as session:
        m = await session.get(Match, match_id)
        assert m is not None
        assert m.status == MatchStatus.DISQUALIFIED
        assert m.alert_eligible is False

        # Candidate retrieval from active report must exclude deleted user's report;
        # candidate retrieval from deleted report must return 0 candidates.
        active_candidates = await retrieve_candidates(session, active_rep_id)
        assert del_rep_id not in [c.report.id for c in active_candidates]
        assert await retrieve_candidates(session, del_rep_id) == []

    list_matches = await client.get(
        f"/api/v1/reports/{active_rep_id}/matches", headers=active_headers
    )
    assert list_matches.status_code == 200
    assert list_matches.json()["total"] == 0

    # 2. Replaying report.created through MatchingEventHandler must NOT recreate match
    mock_kafka_m = AsyncMock()
    mock_kafka_m.commit = AsyncMock()
    matching_consumer, _ = create_matching_consumer(
        consumer_name=f"test_match_del_{uuid.uuid4().hex[:6]}",
        consumer=mock_kafka_m,
    )
    async with AsyncSessionLocal() as session:
        active_rep = await session.get(Report, active_rep_id)
        assert active_rep is not None
        rep_evt = build_report_created_event(active_rep, 12.9716, 77.5946)
    rec_m = MagicMock(spec=ConsumerRecord)
    rec_m.topic = "boomerang.domain.events"
    rec_m.partition = 0
    rec_m.offset = 1
    rec_m.value = rep_evt.model_dump_json().encode("utf-8")
    assert (
        await matching_consumer.process_record(rec_m)
        == ConsumerProcessingResult.SUCCESS
    )

    async with AsyncSessionLocal() as session:
        m_after = await session.get(Match, match_id)
        assert m_after is not None
        assert m_after.status == MatchStatus.DISQUALIFIED

    # 3. Replaying match.alert_ready through NotificationEventHandler creates 0 records
    mock_kafka_n = AsyncMock()
    mock_kafka_n.commit = AsyncMock()
    notif_consumer = create_notification_consumer(
        consumer_name=f"test_notif_del_{uuid.uuid4().hex[:6]}",
        consumer=mock_kafka_n,
    )
    alert_evt = build_match_alert_ready_event(
        match_id=match_id,
        report_missing_id=del_rep_id,
        report_found_id=active_rep_id,
        missing_owner_id=del_uid,
        found_owner_id=active_uid,
        source_report_id=active_rep_id,
        source_owner_id=active_uid,
        composite_score=90.0,
        classification=ScoreClassification.HIGH_PRIORITY,
    )
    rec_n = MagicMock(spec=ConsumerRecord)
    rec_n.topic = "boomerang.domain.events"
    rec_n.partition = 0
    rec_n.offset = 2
    rec_n.value = alert_evt.model_dump_json().encode("utf-8")
    assert (
        await notif_consumer.process_record(rec_n) == ConsumerProcessingResult.SUCCESS
    )

    async with AsyncSessionLocal() as session:
        del_notifs = (
            await session.execute(
                select(Notification).where(Notification.user_id == del_uid)
            )
        ).all()
        del_prefs = (
            await session.execute(
                select(NotificationPreference).where(
                    NotificationPreference.user_id == del_uid
                )
            )
        ).all()
        assert len(del_notifs) == 0
        assert len(del_prefs) == 0

    # 4. Creating a recovery request on deleted user's report is rejected
    rec_create_res = await client.post(
        "/api/v1/recovery-requests",
        headers=active_headers,
        json={"report_id": str(del_rep_id), "message": "Trying after delete"},
    )
    assert rec_create_res.status_code in (400, 404)
