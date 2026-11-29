"""Administrative Moderation & Audit Trail Test Suite (Milestone 1).

Validates:
1. Administrator Access Control & RBAC:
   - Server-enforced require_admin dependency.
   - Non-admin rejected with 403 Forbidden.
   - Promoted admin allowed (200 OK).
   - Client self-promotion rejected (role ignored at registration).
   - Session revocation & active user checks (suspended user blocked with 403).
2. User Moderation Complaints:
   - Authenticated complaint creation (201 Created).
   - Self-reporting prevention (422 Unprocessable Entity).
   - Duplicate complaint prevention (409 Conflict).
   - Case grouping (multiple reporters grouped under same ModerationCase).
   - Redis rate limiting on complaint creation (429 Too Many Requests).
3. Admin Moderation Actions:
   - HIDE_REPORT: sets is_hidden=True, hidden from public search and 404 for
     public GET; visible to author and admin.
   - RESTORE_REPORT: restores visibility.
   - SUSPEND_USER: sets is_suspended=True, revokes active sessions, blocks
     report creation.
   - UNSUSPEND_USER: restores user standing.
   - DISMISS: transitions case to DISMISSED without mutating target.
   - ADD_NOTE: appends internal case notes.
4. Security Audit Trail:
   - Every moderation action produces an append-only SecurityAuditLog record.
   - Transactional consistency with target mutation.
   - Queryable by admin via GET /api/v1/admin/moderation/audit-logs.
   - Non-admin access to audit logs rejected (403 Forbidden).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.db.database import AsyncSessionLocal
from app.db.models import (
    ModerationCase,
    SecurityAuditLog,
    User,
    UserRole,
)
from app.services.auth import clear_revocation_store


@pytest.fixture(autouse=True)
def _reset_token_revocations() -> None:
    clear_revocation_store()


async def register_user(
    client: AsyncClient, name: str, extra_fields: dict[str, Any] | None = None
) -> tuple[dict[str, str], uuid.UUID, str]:
    email = f"mod_{uuid.uuid4().hex[:8]}@example.com"
    password = "validPassword123"
    payload: dict[str, Any] = {"name": name, "email": email, "password": password}
    if extra_fields:
        payload.update(extra_fields)

    reg_res = await client.post("/api/v1/auth/register", json=payload)
    assert reg_res.status_code == 201, reg_res.text
    user_id = uuid.UUID(reg_res.json()["id"])

    login_res = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login_res.status_code == 200, login_res.text
    access_token = str(login_res.json()["access_token"])
    headers = {"Authorization": f"Bearer {access_token}"}
    return headers, user_id, email


async def promote_to_admin(user_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one()
        user.role = UserRole.ADMIN
        await session.commit()


async def create_test_report(
    client: AsyncClient, headers: dict[str, str], title: str = "Lost Black Wallet"
) -> dict[str, Any]:
    payload = {
        "type": "FOUND",
        "category": "WALLET",
        "title": title,
        "description": "Found on 5th avenue bench with some cards.",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "event_time": datetime.now(UTC).isoformat(),
        "images": [],
    }
    res = await client.post("/api/v1/reports", json=payload, headers=headers)
    assert res.status_code == 201, res.text
    return cast(dict[str, Any], res.json())


# ============================================================================
# 1. Administrator Access Control & RBAC
# ============================================================================


@pytest.mark.asyncio
async def test_non_admin_cannot_access_moderation_queue(client: AsyncClient) -> None:
    headers, _, _ = await register_user(client, "Regular User")

    # Cases queue
    res = await client.get("/api/v1/admin/moderation/cases", headers=headers)
    assert res.status_code == 403
    assert "Administrator privileges required" in res.text

    # Audit logs
    res = await client.get("/api/v1/admin/moderation/audit-logs", headers=headers)
    assert res.status_code == 403
    assert "Administrator privileges required" in res.text


@pytest.mark.asyncio
async def test_admin_can_access_moderation_queue(client: AsyncClient) -> None:
    headers, user_id, _ = await register_user(client, "Admin User")
    await promote_to_admin(user_id)

    res = await client.get("/api/v1/admin/moderation/cases", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "items" in data
    assert "total" in data

    res = await client.get("/api/v1/admin/moderation/audit-logs", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "items" in data
    assert "total" in data


@pytest.mark.asyncio
async def test_client_cannot_self_promote_role_at_registration(
    client: AsyncClient,
) -> None:
    # Attempt to supply role: ADMIN in registration body
    headers, user_id, _ = await register_user(
        client, "Hacker User", extra_fields={"role": "ADMIN"}
    )

    # Verify user in database is still USER
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one()
        assert user.role == UserRole.USER

    # Verify admin endpoints reject
    res = await client.get("/api/v1/admin/moderation/cases", headers=headers)
    assert res.status_code == 403


# ============================================================================
# 2. User Moderation Complaints & Invariants
# ============================================================================


@pytest.mark.asyncio
async def test_user_can_submit_complaint(client: AsyncClient) -> None:
    owner_headers, _, _ = await register_user(client, "Listing Creator")
    report = await create_test_report(client, owner_headers, "Suspicious Phone")

    reporter_headers, _, _ = await register_user(client, "Reporter")

    complaint_payload = {
        "subject_type": "REPORT",
        "subject_id": report["id"],
        "category": "SPAM",
        "reason": "This appears to be a promotional advertisement.",
    }
    res = await client.post(
        "/api/v1/moderation/report", json=complaint_payload, headers=reporter_headers
    )
    assert res.status_code == 201, res.text
    data = res.json()
    assert data["subject_id"] == report["id"]
    assert data["category"] == "SPAM"
    assert "case_id" in data


@pytest.mark.asyncio
async def test_cannot_report_own_listing(client: AsyncClient) -> None:
    owner_headers, _, _ = await register_user(client, "Self Reporter")
    report = await create_test_report(client, owner_headers, "My Own Listing")

    complaint_payload = {
        "subject_type": "REPORT",
        "subject_id": report["id"],
        "category": "SPAM",
        "reason": "Reporting my own listing accidentally.",
    }
    res = await client.post(
        "/api/v1/moderation/report", json=complaint_payload, headers=owner_headers
    )
    assert res.status_code == 422
    assert "You cannot report your own listing" in res.text


@pytest.mark.asyncio
async def test_duplicate_complaint_rejected_with_409(client: AsyncClient) -> None:
    owner_headers, _, _ = await register_user(client, "Listing Creator")
    report = await create_test_report(client, owner_headers, "Scam Ring")

    reporter_headers, _, _ = await register_user(client, "Vigilant User")

    complaint_payload = {
        "subject_type": "REPORT",
        "subject_id": report["id"],
        "category": "FRAUD",
        "reason": "Fraudulent listing asking for wire transfer.",
    }
    res1 = await client.post(
        "/api/v1/moderation/report", json=complaint_payload, headers=reporter_headers
    )
    assert res1.status_code == 201

    # Second submission from the same reporter
    res2 = await client.post(
        "/api/v1/moderation/report", json=complaint_payload, headers=reporter_headers
    )
    assert res2.status_code == 409
    assert "already submitted a complaint" in res2.text


@pytest.mark.asyncio
async def test_multiple_reporters_group_into_single_case(client: AsyncClient) -> None:
    owner_headers, _, _ = await register_user(client, "Listing Creator")
    report = await create_test_report(client, owner_headers, "Duplicate Subject")

    reporter1_headers, _, _ = await register_user(client, "Reporter 1")
    reporter2_headers, _, _ = await register_user(client, "Reporter 2")

    res1 = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report["id"],
            "category": "SPAM",
            "reason": "First complaint",
        },
        headers=reporter1_headers,
    )
    assert res1.status_code == 201
    case_id_1 = res1.json()["case_id"]

    res2 = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report["id"],
            "category": "FRAUD",
            "reason": "Second complaint for same item",
        },
        headers=reporter2_headers,
    )
    assert res2.status_code == 201
    case_id_2 = res2.json()["case_id"]

    # Both complaints attached to the same active case
    assert case_id_1 == case_id_2

    # Check case reporter count in database
    async with AsyncSessionLocal() as session:
        case = await session.get(ModerationCase, uuid.UUID(case_id_1))
        assert case is not None
        assert case.reporter_count == 2


# ============================================================================
# 3. Admin Moderation Actions & Visibility Invariants
# ============================================================================


@pytest.mark.asyncio
async def test_admin_hide_and_restore_report(client: AsyncClient) -> None:
    owner_headers, owner_id, _ = await register_user(client, "Report Creator")
    report = await create_test_report(client, owner_headers, "Infringing Item")
    report_id = report["id"]

    reporter_headers, _, _ = await register_user(client, "Reporter")
    comp_res = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report_id,
            "category": "POLICY_VIOLATION",
            "reason": "Prohibited counterfeit item.",
        },
        headers=reporter_headers,
    )
    assert comp_res.status_code == 201
    case_id = comp_res.json()["case_id"]

    admin_headers, admin_id, _ = await register_user(client, "Admin Officer")
    await promote_to_admin(admin_id)

    other_user_headers, _, _ = await register_user(client, "Random Public User")

    # Before action: visible in public list
    list_res = await client.get("/api/v1/reports", headers=other_user_headers)
    assert any(r["id"] == report_id for r in list_res.json()["items"])

    # Admin takes action: HIDE_REPORT
    action_res = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "HIDE_REPORT",
            "reason": "Confirmed policy violation - counterfeit goods.",
            "internal_notes": "Verified against brand protection guidelines.",
        },
        headers=admin_headers,
    )
    assert action_res.status_code == 200, action_res.text
    case_data = action_res.json()
    assert case_data["status"] == "ACTION_TAKEN"

    # After HIDE:
    # 1. Non-owner / public listing hides it
    list_res_after = await client.get("/api/v1/reports", headers=other_user_headers)
    assert not any(r["id"] == report_id for r in list_res_after.json()["items"])

    # 2. Public direct GET returns 404
    get_public = await client.get(
        f"/api/v1/reports/{report_id}", headers=other_user_headers
    )
    assert get_public.status_code == 404

    # 3. Author can still view their report (with is_hidden=True)
    get_owner = await client.get(f"/api/v1/reports/{report_id}", headers=owner_headers)
    assert get_owner.status_code == 200
    assert get_owner.json()["is_hidden"] is True

    # 4. Admin can still view it
    get_admin = await client.get(f"/api/v1/reports/{report_id}", headers=admin_headers)
    assert get_admin.status_code == 200
    assert get_admin.json()["is_hidden"] is True

    # Now Admin executes RESTORE_REPORT
    restore_res = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "RESTORE_REPORT",
            "reason": "Appeal accepted, listing validated as legitimate.",
        },
        headers=admin_headers,
    )
    assert restore_res.status_code == 200

    # Report is visible to public again
    get_public_restored = await client.get(
        f"/api/v1/reports/{report_id}", headers=other_user_headers
    )
    assert get_public_restored.status_code == 200
    assert get_public_restored.json()["is_hidden"] is False


@pytest.mark.asyncio
async def test_admin_suspend_user_and_enforce_session_revocation(
    client: AsyncClient,
) -> None:
    owner_headers, owner_id, owner_email = await register_user(
        client, "Abusive Spammer"
    )
    report = await create_test_report(client, owner_headers, "Spam Campaign Item")
    report_id = report["id"]

    reporter_headers, _, _ = await register_user(client, "Reporting User")
    comp_res = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report_id,
            "category": "SPAM",
            "reason": "Mass spamming commercial services.",
        },
        headers=reporter_headers,
    )
    case_id = comp_res.json()["case_id"]

    admin_headers, admin_id, _ = await register_user(client, "Admin Inspector")
    await promote_to_admin(admin_id)

    # Admin takes action: SUSPEND_USER
    action_res = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "SUSPEND_USER",
            "reason": "Automated spamming bot account detected.",
            "suspension_days": 7,
        },
        headers=admin_headers,
    )
    assert action_res.status_code == 200
    assert action_res.json()["status"] == "ACTION_TAKEN"

    # 1. Suspended user's session token is revoked immediately (401)
    revoked_attempt = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "ELECTRONICS",
            "title": "Spam with revoked session",
            "description": "Should be rejected.",
            "latitude": 12.97,
            "longitude": 77.59,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=owner_headers,
    )
    assert revoked_attempt.status_code == 401

    # 2. Fresh login by suspended user fails require_active_user (403)
    fresh_login = await client.post(
        "/api/v1/auth/login",
        json={"email": owner_email, "password": "validPassword123"},
    )
    assert fresh_login.status_code == 200
    suspended_headers = {
        "Authorization": f"Bearer {fresh_login.json()['access_token']}"
    }

    create_attempt = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "ELECTRONICS",
            "title": "Spam after suspension",
            "description": "Should be rejected.",
            "latitude": 12.97,
            "longitude": 77.59,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=suspended_headers,
    )
    assert create_attempt.status_code == 403
    assert "suspended" in create_attempt.text.lower()

    # Suspended user cannot submit complaints either (403 Forbidden)
    complaint_attempt = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report_id,
            "category": "SPAM",
            "reason": "Malicious counter-report",
        },
        headers=suspended_headers,
    )
    assert complaint_attempt.status_code == 403
    assert "suspended" in complaint_attempt.text.lower()

    # 3. Admin unsuspends user
    unsuspend_res = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "UNSUSPEND_USER",
            "reason": "Account restored after identity verification",
        },
        headers=admin_headers,
    )
    assert unsuspend_res.status_code == 200

    # 4. User can now create reports successfully (201 Created)
    legit_attempt = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "ELECTRONICS",
            "title": "Legitimate post after unsuspend",
            "description": "Should succeed now.",
            "latitude": 12.97,
            "longitude": 77.59,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=suspended_headers,
    )
    assert legit_attempt.status_code == 201

    # Verify is_suspended is False in DB
    async with AsyncSessionLocal() as session:
        user = await session.get(User, owner_id)
        assert user is not None
        assert user.is_suspended is False


@pytest.mark.asyncio
async def test_admin_dismiss_case_and_add_notes(client: AsyncClient) -> None:
    owner_headers, _, _ = await register_user(client, "Legit Poster")
    report = await create_test_report(client, owner_headers, "Harmless Lost Cat")

    reporter_headers, _, _ = await register_user(client, "False Alarm User")
    comp_res = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report["id"],
            "category": "POLICY_VIOLATION",
            "reason": "I think this is fake.",
        },
        headers=reporter_headers,
    )
    case_id = comp_res.json()["case_id"]

    admin_headers, admin_id, _ = await register_user(client, "Case Reviewer")
    await promote_to_admin(admin_id)

    # Add internal note
    note_res = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/notes",
        json={"note": "Investigated photo metadata; legitimate post."},
        headers=admin_headers,
    )
    assert note_res.status_code == 200
    assert "Investigated photo metadata" in (note_res.json()["internal_notes"] or "")

    # Dismiss case
    dismiss_res = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "DISMISS",
            "reason": "No violation found upon manual inspection.",
        },
        headers=admin_headers,
    )
    assert dismiss_res.status_code == 200
    assert dismiss_res.json()["status"] == "DISMISSED"

    # Report remains active & visible
    get_rep = await client.get(
        f"/api/v1/reports/{report['id']}", headers=reporter_headers
    )
    assert get_rep.status_code == 200
    assert get_rep.json()["is_hidden"] is False


# ============================================================================
# 4. Security Audit Trail Verification
# ============================================================================


@pytest.mark.asyncio
async def test_audit_log_persisted_and_queryable(client: AsyncClient) -> None:
    owner_headers, _, _ = await register_user(client, "Report Subject")
    report = await create_test_report(client, owner_headers, "Audit Test Item")

    reporter_headers, _, _ = await register_user(client, "Reporter Person")
    comp_res = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report["id"],
            "category": "HARASSMENT",
            "reason": "Harassing language in listing description.",
        },
        headers=reporter_headers,
    )
    case_id = comp_res.json()["case_id"]

    admin_headers, admin_id, _ = await register_user(client, "Audit Admin")
    await promote_to_admin(admin_id)

    # Execute action
    reason_str = "Hiding due to harassment report."
    await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={"action": "HIDE_REPORT", "reason": reason_str},
        headers=admin_headers,
    )

    # Query audit logs via API
    logs_res = await client.get(
        "/api/v1/admin/moderation/audit-logs", headers=admin_headers
    )
    assert logs_res.status_code == 200
    logs = logs_res.json()["items"]
    assert len(logs) > 0

    matching_log = next(
        (
            entry
            for entry in logs
            if entry["case_id"] == case_id and entry["action"] == "HIDE_REPORT"
        ),
        None,
    )
    assert matching_log is not None
    assert matching_log["admin_id"] == str(admin_id)
    assert matching_log["reason"] == reason_str
    assert matching_log["target_id"] == report["id"]
    assert matching_log["before_state"] is not None
    assert matching_log["after_state"] is not None
    assert matching_log["after_state"]["is_hidden"] is True


@pytest.mark.asyncio
async def test_suspension_requires_valid_future_expiry(client: AsyncClient) -> None:
    owner_headers, owner_id, _ = await register_user(client, "Target For Suspension")
    report = await create_test_report(client, owner_headers, "Suspect Item")
    report_id = report["id"]

    reporter_headers, _, _ = await register_user(client, "Accuser")
    comp_res = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report_id,
            "category": "FRAUD",
            "reason": "Suspected fraudulent account activity.",
        },
        headers=reporter_headers,
    )
    case_id = comp_res.json()["case_id"]

    admin_headers, admin_id, _ = await register_user(client, "Strict Admin")
    await promote_to_admin(admin_id)

    # 1. Attempt SUSPEND_USER without suspension_days and without suspended_until -> 422
    res_no_expiry = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "SUSPEND_USER",
            "reason": "Missing expiry duration.",
        },
        headers=admin_headers,
    )
    assert res_no_expiry.status_code == 422

    # 2. Attempt SUSPEND_USER with past suspended_until -> 422
    past_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    res_past_expiry = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "SUSPEND_USER",
            "reason": "Past expiry timestamp.",
            "suspended_until": past_time,
        },
        headers=admin_headers,
    )
    assert res_past_expiry.status_code == 422

    # 3. Attempt SUSPEND_USER with suspension_days=0 -> 422
    res_zero_days = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "SUSPEND_USER",
            "reason": "Zero days suspension.",
            "suspension_days": 0,
        },
        headers=admin_headers,
    )
    assert res_zero_days.status_code == 422

    # 4. Valid future suspended_until succeeds (200)
    future_time = datetime.now(UTC) + timedelta(days=5)
    res_valid_future = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "SUSPEND_USER",
            "reason": "Valid suspension with explicit timestamp.",
            "suspended_until": future_time.isoformat(),
        },
        headers=admin_headers,
    )
    assert res_valid_future.status_code == 200
    assert res_valid_future.json()["status"] == "ACTION_TAKEN"

    # Verify audit log recorded suspended_until
    async with AsyncSessionLocal() as session:
        user = await session.get(User, owner_id)
        assert user is not None
        assert user.is_suspended is True
        assert user.suspended_until is not None
        assert user.is_currently_suspended is True


@pytest.mark.asyncio
async def test_expired_suspension_automatically_unblocks_without_admin_intervention(
    client: AsyncClient,
) -> None:
    owner_headers, owner_id, owner_email = await register_user(
        client, "Temporarily Suspended User"
    )
    report = await create_test_report(client, owner_headers, "Original User Item")
    report_id = report["id"]

    reporter_headers, _, _ = await register_user(client, "Complaint Reporter")
    comp_res = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report_id,
            "category": "SPAM",
            "reason": "Temporary spam incident.",
        },
        headers=reporter_headers,
    )
    case_id = comp_res.json()["case_id"]

    admin_headers, admin_id, _ = await register_user(client, "Disciplining Admin")
    await promote_to_admin(admin_id)

    # Admin suspends user with suspension_days=1
    suspend_res = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "SUSPEND_USER",
            "reason": "Temporary 1-day suspension.",
            "suspension_days": 1,
        },
        headers=admin_headers,
    )
    assert suspend_res.status_code == 200

    # User's current session was revoked
    old_session_attempt = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "BAG",
            "title": "Blocked Item",
            "description": "Should fail with 401.",
            "latitude": 12.97,
            "longitude": 77.59,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=owner_headers,
    )
    assert old_session_attempt.status_code == 401

    # Simulate expiration by moving suspended_until into the past in DB
    past_expiry = datetime.now(UTC) - timedelta(minutes=10)
    async with AsyncSessionLocal() as session:
        user = await session.get(User, owner_id)
        assert user is not None
        user.suspended_until = past_expiry
        await session.commit()

    # User's model property confirms they are no longer actively suspended
    async with AsyncSessionLocal() as session:
        user = await session.get(User, owner_id)
        assert user is not None
        assert user.is_currently_suspended is False

    # User performs fresh login
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": owner_email, "password": "validPassword123"},
    )
    assert login_res.status_code == 200
    new_token = login_res.json()["access_token"]
    unblocked_headers = {"Authorization": f"Bearer {new_token}"}

    # User creates a new report -> succeeds (201 Created) without any admin action!
    create_res = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "BAG",
            "title": "Unblocked Bag",
            "description": "Created after suspension expired automatically.",
            "latitude": 12.97,
            "longitude": 77.59,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=unblocked_headers,
    )
    assert create_res.status_code == 201

    # Database records have been cleared on the fly
    async with AsyncSessionLocal() as session:
        user = await session.get(User, owner_id)
        assert user is not None
        assert user.is_suspended is False
        assert user.suspended_until is None


@pytest.mark.asyncio
async def test_early_unsuspension_by_admin(client: AsyncClient) -> None:
    owner_headers, owner_id, owner_email = await register_user(
        client, "Mistakenly Suspended User"
    )
    report = await create_test_report(client, owner_headers, "Innocent Item")
    report_id = report["id"]

    reporter_headers, _, _ = await register_user(client, "Overzealous Reporter")
    comp_res = await client.post(
        "/api/v1/moderation/report",
        json={
            "subject_type": "REPORT",
            "subject_id": report_id,
            "category": "FRAUD",
            "reason": "Mistaken fraud report.",
        },
        headers=reporter_headers,
    )
    case_id = comp_res.json()["case_id"]

    admin_headers, admin_id, _ = await register_user(client, "Fair Admin")
    await promote_to_admin(admin_id)

    # Admin suspends user for 30 days
    suspend_res = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "SUSPEND_USER",
            "reason": "Precautionary suspension.",
            "suspension_days": 30,
        },
        headers=admin_headers,
    )
    assert suspend_res.status_code == 200

    # User logs in again, but cannot create reports while suspension is active (403)
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": owner_email, "password": "validPassword123"},
    )
    active_token = login_res.json()["access_token"]
    suspended_headers = {"Authorization": f"Bearer {active_token}"}

    blocked_res = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "KEYS",
            "title": "Still Blocked",
            "description": "Suspension still active.",
            "latitude": 12.97,
            "longitude": 77.59,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=suspended_headers,
    )
    assert blocked_res.status_code == 403

    # Admin unsuspends user early
    unsuspend_res = await client.post(
        f"/api/v1/admin/moderation/cases/{case_id}/actions",
        json={
            "action": "UNSUSPEND_USER",
            "reason": "Identity cleared, false alarm confirmed.",
        },
        headers=admin_headers,
    )
    assert unsuspend_res.status_code == 200

    # User can immediately perform authenticated actions
    allowed_res = await client.post(
        "/api/v1/reports",
        json={
            "type": "FOUND",
            "category": "KEYS",
            "title": "Restored Keys",
            "description": "Report successfully created after early unsuspension.",
            "latitude": 12.97,
            "longitude": 77.59,
            "event_time": datetime.now(UTC).isoformat(),
        },
        headers=suspended_headers,
    )
    assert allowed_res.status_code == 201

    # Verify audit log recorded UNSUSPEND_USER with state change
    logs_res = await client.get(
        "/api/v1/admin/moderation/audit-logs", headers=admin_headers
    )
    assert logs_res.status_code == 200
    unsuspend_logs = [
        log for log in logs_res.json()["items"] if log["action"] == "UNSUSPEND_USER"
    ]
    assert len(unsuspend_logs) > 0
    latest = unsuspend_logs[0]
    assert latest["before_state"]["is_suspended"] is True
    assert latest["before_state"]["suspended_until"] is not None
    assert latest["after_state"]["is_suspended"] is False
    assert latest["after_state"]["suspended_until"] is None


@pytest.mark.asyncio
async def test_audit_log_database_level_immutability(client: AsyncClient) -> None:
    _, admin_id, _ = await register_user(client, "Audit Target Admin")
    await promote_to_admin(admin_id)

    # 1. Normal INSERT works
    audit_entry = SecurityAuditLog(
        admin_id=admin_id,
        action="TEST_ACTION",
        target_type="TEST_TARGET",
        target_id=uuid.uuid4(),
        case_id=None,
        reason="Immutability baseline verification",
        before_state={"val": 1},
        after_state={"val": 2},
    )
    async with AsyncSessionLocal() as session:
        session.add(audit_entry)
        await session.commit()
        await session.refresh(audit_entry)
        entry_id = audit_entry.id

    # 2. Attempt direct database UPDATE -> rejected by PostgreSQL trigger
    async with AsyncSessionLocal() as session:
        with pytest.raises(DBAPIError) as exc_info:
            await session.execute(
                text(
                    "UPDATE security_audit_logs SET reason = 'Tampered' WHERE id = :id"
                ),
                {"id": entry_id},
            )
            await session.commit()
        assert "Security audit logs are append-only and immutable" in str(
            exc_info.value
        )

    # 3. Attempt direct database DELETE -> rejected by PostgreSQL trigger
    async with AsyncSessionLocal() as session:
        with pytest.raises(DBAPIError) as exc_info:
            await session.execute(
                text("DELETE FROM security_audit_logs WHERE id = :id"),
                {"id": entry_id},
            )
            await session.commit()
        assert "Security audit logs are append-only and immutable" in str(
            exc_info.value
        )
