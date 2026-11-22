"""Phase 10.5 — Recovery Claim & Resolution Verification Security Test Suite.

Verifies:
1. Two-party mutual in-app confirmation workflow (Option B).
2. Requester confirms first, recipient confirms second -> COMPLETED + Report RESOLVED.
3. Recipient confirms first, requester confirms second -> COMPLETED + Report RESOLVED.
4. Independent confirmation cannot be forged by single party (idempotent no-op).
5. Direct client PATCH status=COMPLETED is strictly rejected (422).
6. Non-participants cannot confirm handover (403 Forbidden).
7. Cannot confirm handover on non-ACCEPTED requests (PENDING, CANCELLED,
   COMPLETED) (422).
8. Cannot confirm handover if associated report is not ACTIVE (422).
9. Either party can cancel an ACCEPTED request -> CANCELLED, report stays ACTIVE.
10. Input validation & sanitization (rejects null bytes, strips HTML).
11. Sliding-window rate limiting on recovery endpoints (429 on exceeding quota).
"""

import asyncio
import uuid

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select

from app.db.database import AsyncSessionLocal
from app.db.models import (
    OutboxEvent,
    RecoveryRequest,
    RecoveryRequestStatus,
    Report,
    ReportStatus,
)


async def register_and_login(client: AsyncClient, name: str) -> dict[str, str]:
    email = f"user_{uuid.uuid4()}@example.com"
    password = "password123"
    await client.post(
        "/api/v1/auth/register",
        json={"name": name, "email": email, "password": password},
    )
    login_res = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    token = str(login_res.json()["access_token"])
    return {"Authorization": f"Bearer {token}"}


async def create_test_report(
    client: AsyncClient,
    headers: dict[str, str],
    report_type: str = "MISSING",
) -> str:
    res = await client.post(
        "/api/v1/reports",
        headers=headers,
        json={
            "type": report_type,
            "title": f"Test {report_type} Item {uuid.uuid4()}",
            "description": "Lost or found item for recovery security verification",
            "category": "ELECTRONICS",
            "latitude": 50.4501,
            "longitude": 30.5234,
            "event_time": "2026-11-18T10:00:00Z",
        },
    )
    assert res.status_code == 201
    return str(res.json()["id"])


@pytest.mark.asyncio
async def test_two_party_mutual_confirmation_requester_first(
    client: AsyncClient,
) -> None:
    """Requester confirms first, recipient confirms second -> COMPLETED & RESOLVED."""
    owner_headers = await register_and_login(client, "Owner RequesterFirst")
    finder_headers = await register_and_login(client, "Finder RequesterFirst")

    report_id = await create_test_report(client, owner_headers, "MISSING")

    # Finder submits recovery request
    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={
            "report_id": report_id,
            "message": "I found your item with matching serial.",
        },
    )
    assert req_res.status_code == 201
    req_id = req_res.json()["id"]

    # Owner accepts recovery request
    accept_res = await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=owner_headers,
        json={"status": "ACCEPTED", "verification_response": "Details verified."},
    )
    assert accept_res.status_code == 200
    assert accept_res.json()["status"] == "ACCEPTED"
    assert accept_res.json()["requester_confirmed_at"] is None
    assert accept_res.json()["recipient_confirmed_at"] is None

    # Step 1: Requester (Finder) confirms handover
    confirm_b1 = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=finder_headers,
    )
    assert confirm_b1.status_code == 200
    data_b1 = confirm_b1.json()
    assert data_b1["status"] == "ACCEPTED"  # Still ACCEPTED awaiting recipient
    assert data_b1["requester_confirmed_at"] is not None
    assert data_b1["recipient_confirmed_at"] is None
    assert data_b1["is_awaiting_counterparty_confirmation"] is True

    # Underlying report remains ACTIVE
    rep_res1 = await client.get(f"/api/v1/reports/{report_id}", headers=owner_headers)
    assert rep_res1.json()["status"] == "ACTIVE"

    # Step 2: Requester calls confirm-handover again (idempotent / no duplicate effect)
    confirm_b2 = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=finder_headers,
    )
    assert confirm_b2.status_code == 200
    assert confirm_b2.json()["status"] == "ACCEPTED"
    assert confirm_b2.json()["recipient_confirmed_at"] is None

    # Step 3: Recipient confirms handover -> atomically COMPLETED and RESOLVED
    confirm_a = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=owner_headers,
    )
    assert confirm_a.status_code == 200
    data_a = confirm_a.json()
    assert data_a["status"] == "COMPLETED"
    assert data_a["requester_confirmed_at"] is not None
    assert data_a["recipient_confirmed_at"] is not None
    assert data_a["is_awaiting_counterparty_confirmation"] is False

    # Underlying report is now RESOLVED
    rep_res2 = await client.get(f"/api/v1/reports/{report_id}", headers=owner_headers)
    assert rep_res2.json()["status"] == "RESOLVED"

    # Verify Outbox table contains report.resolved event
    async with AsyncSessionLocal() as session:
        events = (
            await session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.aggregate_id == report_id,
                    OutboxEvent.event_type == "report.resolved",
                )
            )
        ).all()
        assert len(events) >= 1


@pytest.mark.asyncio
async def test_two_party_mutual_confirmation_recipient_first(
    client: AsyncClient,
) -> None:
    """Recipient confirms first, requester confirms second -> COMPLETED & RESOLVED."""
    owner_headers = await register_and_login(client, "Owner RecipientFirst")
    finder_headers = await register_and_login(client, "Finder RecipientFirst")

    report_id = await create_test_report(client, owner_headers, "MISSING")

    # Finder submits request
    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={"report_id": report_id, "message": "Item located."},
    )
    req_id = req_res.json()["id"]

    # Owner accepts
    await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=owner_headers,
        json={"status": "ACCEPTED"},
    )

    # Step 1: Recipient (Owner) confirms first
    confirm_a = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=owner_headers,
    )
    assert confirm_a.status_code == 200
    assert confirm_a.json()["status"] == "ACCEPTED"
    assert confirm_a.json()["recipient_confirmed_at"] is not None
    assert confirm_a.json()["requester_confirmed_at"] is None
    assert confirm_a.json()["is_awaiting_counterparty_confirmation"] is True

    # Step 2: Requester (Finder) confirms second -> COMPLETED
    confirm_b = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=finder_headers,
    )
    assert confirm_b.status_code == 200
    assert confirm_b.json()["status"] == "COMPLETED"
    assert confirm_b.json()["recipient_confirmed_at"] is not None
    assert confirm_b.json()["requester_confirmed_at"] is not None

    rep_res = await client.get(f"/api/v1/reports/{report_id}", headers=owner_headers)
    assert rep_res.json()["status"] == "RESOLVED"


@pytest.mark.asyncio
async def test_two_party_confirmation_on_found_report(client: AsyncClient) -> None:
    """Verify mutual confirmation works when the report is FOUND."""
    finder_headers = await register_and_login(client, "Finder FoundReport")
    owner_headers = await register_and_login(client, "Owner FoundReport")

    report_id = await create_test_report(client, finder_headers, "FOUND")

    # Owner requests claim on FOUND report
    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=owner_headers,
        json={"report_id": report_id, "message": "That is my item."},
    )
    req_id = req_res.json()["id"]

    # Finder accepts claim
    await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=finder_headers,
        json={"status": "ACCEPTED"},
    )

    # Owner (requester) confirms
    res1 = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=owner_headers,
    )
    assert res1.status_code == 200
    assert res1.json()["status"] == "ACCEPTED"

    # Finder (recipient) confirms -> COMPLETED
    res2 = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=finder_headers,
    )
    assert res2.status_code == 200
    assert res2.json()["status"] == "COMPLETED"

    rep_res = await client.get(f"/api/v1/reports/{report_id}", headers=finder_headers)
    assert rep_res.json()["status"] == "RESOLVED"


@pytest.mark.asyncio
async def test_client_patch_completed_rejected(client: AsyncClient) -> None:
    """Direct client PATCH with status=COMPLETED is strictly rejected with HTTP 422."""
    owner_headers = await register_and_login(client, "Owner PatchRejected")
    finder_headers = await register_and_login(client, "Finder PatchRejected")

    report_id = await create_test_report(client, owner_headers, "MISSING")
    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={"report_id": report_id, "message": "Found it."},
    )
    req_id = req_res.json()["id"]

    # Try setting COMPLETED directly via PATCH
    patch_res = await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=owner_headers,
        json={"status": "COMPLETED"},
    )
    assert patch_res.status_code == 422
    assert (
        "Direct transition to COMPLETED via status update is forbidden"
        in patch_res.text
    )


@pytest.mark.asyncio
async def test_confirm_handover_authorization(client: AsyncClient) -> None:
    """Unauthenticated or unrelated users cannot confirm handover."""
    owner_headers = await register_and_login(client, "Owner AuthTest")
    finder_headers = await register_and_login(client, "Finder AuthTest")
    stranger_headers = await register_and_login(client, "Stranger AuthTest")

    report_id = await create_test_report(client, owner_headers, "MISSING")
    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={"report_id": report_id, "message": "Found it."},
    )
    req_id = req_res.json()["id"]

    await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=owner_headers,
        json={"status": "ACCEPTED"},
    )

    # 1. Unauthenticated -> 401
    unauth_res = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover"
    )
    assert unauth_res.status_code == 401

    # 2. Third party -> 403 Forbidden
    stranger_res = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=stranger_headers,
    )
    assert stranger_res.status_code == 403
    assert "Not authorized to confirm handover" in stranger_res.text


@pytest.mark.asyncio
async def test_confirm_handover_invalid_states(client: AsyncClient) -> None:
    """Cannot confirm handover if request is PENDING, CANCELLED, or COMPLETED."""
    owner_headers = await register_and_login(client, "Owner InvalidStates")
    finder_headers = await register_and_login(client, "Finder InvalidStates")

    report_id = await create_test_report(client, owner_headers, "MISSING")
    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={"report_id": report_id, "message": "Found it."},
    )
    req_id = req_res.json()["id"]

    # 1. Attempt while PENDING -> 422
    pending_res = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=finder_headers,
    )
    assert pending_res.status_code == 422
    assert (
        "Cannot confirm handover before recovery request is accepted"
        in pending_res.text
    )

    # Accept request
    await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=owner_headers,
        json={"status": "ACCEPTED"},
    )

    # Confirm by both
    await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=finder_headers,
    )
    await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=owner_headers,
    )

    # 2. Attempt while COMPLETED -> 422
    completed_res = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=finder_headers,
    )
    assert completed_res.status_code == 422
    assert "Cannot confirm handover on completed recovery request" in completed_res.text


@pytest.mark.asyncio
async def test_cancellation_from_accepted_state(client: AsyncClient) -> None:
    """Either participant can cancel an ACCEPTED request; confirm fails after."""
    owner_headers = await register_and_login(client, "Owner CancelTest")
    finder_headers = await register_and_login(client, "Finder CancelTest")

    report_id = await create_test_report(client, owner_headers, "MISSING")
    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={"report_id": report_id, "message": "Found item."},
    )
    req_id = req_res.json()["id"]

    # Accept
    await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=owner_headers,
        json={"status": "ACCEPTED"},
    )

    # Requester cancels
    cancel_res = await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=finder_headers,
        json={"status": "CANCELLED"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "CANCELLED"

    # Confirm handover must now fail
    confirm_res = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=owner_headers,
    )
    assert confirm_res.status_code == 422
    assert "Cannot confirm handover on cancelled recovery request" in confirm_res.text

    # Report remains ACTIVE
    rep_res = await client.get(f"/api/v1/reports/{report_id}", headers=owner_headers)
    assert rep_res.json()["status"] == "ACTIVE"


@pytest.mark.asyncio
async def test_cannot_confirm_handover_on_non_active_report(
    client: AsyncClient,
) -> None:
    """Cannot confirm handover or modify recovery request if report is not ACTIVE."""
    owner_headers = await register_and_login(client, "Owner NonActiveRep")
    finder_headers = await register_and_login(client, "Finder NonActiveRep")

    report_id = await create_test_report(client, owner_headers, "MISSING")
    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={"report_id": report_id, "message": "Found item."},
    )
    req_id = req_res.json()["id"]

    # Accept
    await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=owner_headers,
        json={"status": "ACCEPTED"},
    )

    # Owner cancels report directly
    rep_cancel = await client.patch(
        f"/api/v1/reports/{report_id}",
        headers=owner_headers,
        json={"status": "CANCELLED"},
    )
    assert rep_cancel.status_code == 200
    assert rep_cancel.json()["status"] == "CANCELLED"

    # Attempt to confirm handover -> 422
    confirm_res = await client.post(
        f"/api/v1/recovery-requests/{req_id}/confirm-handover",
        headers=finder_headers,
    )
    assert confirm_res.status_code == 422
    assert "Cannot confirm handover on cancelled report" in confirm_res.text


@pytest.mark.asyncio
async def test_recovery_text_sanitization(client: AsyncClient) -> None:
    """Reject null bytes and strip HTML tags from recovery input fields."""
    owner_headers = await register_and_login(client, "Owner Sanitize")
    finder_headers = await register_and_login(client, "Finder Sanitize")

    report_id = await create_test_report(client, owner_headers, "MISSING")

    # 1. Null byte in message -> 422
    null_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={"report_id": report_id, "message": "Bad string\x00with null"},
    )
    assert null_res.status_code == 422
    assert "Null bytes are not permitted" in null_res.text

    # 2. HTML injection in message -> stripped
    html_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={
            "report_id": report_id,
            "message": "Found near <b>Central Fountain</b> <script>alert(1)</script>",
        },
    )
    assert html_res.status_code == 201
    sanitized_msg = html_res.json()["message"]
    assert "<b>" not in sanitized_msg
    assert "<script>" not in sanitized_msg
    assert "Central Fountain" in sanitized_msg
    req_id = html_res.json()["id"]

    # 3. HTML in verification response -> stripped
    verify_res = await client.patch(
        f"/api/v1/recovery-requests/{req_id}",
        headers=owner_headers,
        json={
            "status": "ACCEPTED",
            "verification_response": (
                "Verified <i>blue cover</i> <img src=x onerror=alert(1)>"
            ),
        },
    )
    assert verify_res.status_code == 200
    sanitized_resp = verify_res.json()["verification_response"]
    assert "<i>" not in sanitized_resp
    assert "<img" not in sanitized_resp
    assert "blue cover" in sanitized_resp


@pytest.mark.asyncio
async def test_recovery_rate_limiting(client: AsyncClient) -> None:
    """Exceeding 10 recovery requests per minute triggers HTTP 429 Too Many Requests."""
    owner_headers = await register_and_login(client, "Owner RateLimit")
    finder_headers = await register_and_login(client, "Finder RateLimit")

    report_id = await create_test_report(client, owner_headers, "MISSING")

    # Limit is 10 requests / 60 seconds
    responses = []
    for i in range(12):
        res = await client.post(
            "/api/v1/recovery-requests",
            headers=finder_headers,
            json={"report_id": report_id, "message": f"Attempt {i}"},
        )
        responses.append(res)

    status_codes = [r.status_code for r in responses]
    assert 429 in status_codes
    rate_limited_resp = next(r for r in responses if r.status_code == 429)
    assert "Retry-After" in rate_limited_resp.headers


@pytest.mark.asyncio
async def test_concurrent_handover_confirmations(client: AsyncClient) -> None:
    """Database-backed concurrency test for simultaneous handover confirmations.

    Verifies:
    1. Simultaneous execution of requester and recipient handover confirmations.
    2. Both confirmation timestamps persist correctly in PostgreSQL.
    3. Exactly one transition to COMPLETED occurs.
    4. Underlying report transitions to RESOLVED exactly once.
    5. Exactly one 'report.resolved' event is emitted in the transactional outbox.
    """
    owner_headers = await register_and_login(client, "Owner Concurrent")
    finder_headers = await register_and_login(client, "Finder Concurrent")

    report_id_str = await create_test_report(client, owner_headers, "MISSING")
    report_id = uuid.UUID(report_id_str)

    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={"report_id": report_id_str, "message": "I have found the item."},
    )
    assert req_res.status_code == 201
    req_id_str = req_res.json()["id"]
    req_id = uuid.UUID(req_id_str)

    # Owner accepts recovery request
    accept_res = await client.patch(
        f"/api/v1/recovery-requests/{req_id_str}",
        headers=owner_headers,
        json={"status": "ACCEPTED"},
    )
    assert accept_res.status_code == 200

    # Execute simultaneous confirmation calls using asyncio.gather
    res_finder, res_owner = await asyncio.gather(
        client.post(
            f"/api/v1/recovery-requests/{req_id_str}/confirm-handover",
            headers=finder_headers,
        ),
        client.post(
            f"/api/v1/recovery-requests/{req_id_str}/confirm-handover",
            headers=owner_headers,
        ),
    )

    assert res_finder.status_code == 200
    assert res_owner.status_code == 200

    # One arrives first (ACCEPTED), and the second finalizes (COMPLETED)
    statuses = {res_finder.json()["status"], res_owner.json()["status"]}
    assert "COMPLETED" in statuses

    # Verify authoritative database state
    async with AsyncSessionLocal() as session:
        rec_row = await session.get(RecoveryRequest, req_id)
        assert rec_row is not None
        assert rec_row.status == RecoveryRequestStatus.COMPLETED
        assert rec_row.requester_confirmed_at is not None
        assert rec_row.recipient_confirmed_at is not None

        rep_row = await session.get(Report, report_id)
        assert rep_row is not None
        assert rep_row.status == ReportStatus.RESOLVED

        # Verify transactional outbox events: exactly ONE report.resolved event
        resolved_events = (
            await session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.aggregate_id == report_id,
                    OutboxEvent.event_type == "report.resolved",
                )
            )
        ).all()
        assert len(resolved_events) == 1

        # Check recovery_request.updated event exists for completion
        rec_events = (
            await session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.aggregate_id == req_id,
                    OutboxEvent.event_type == "recovery_request.updated",
                )
            )
        ).all()
        assert len(rec_events) >= 1


@pytest.mark.asyncio
async def test_concurrent_multi_attempt_handover_race(client: AsyncClient) -> None:
    """Verifies simultaneous burst confirmation calls from both participants.

    Ensures no duplicate report resolution or outbox duplication occurs under race
    conditions.
    """
    owner_headers = await register_and_login(client, "Owner MultiRace")
    finder_headers = await register_and_login(client, "Finder MultiRace")

    report_id_str = await create_test_report(client, owner_headers, "MISSING")
    report_id = uuid.UUID(report_id_str)

    req_res = await client.post(
        "/api/v1/recovery-requests",
        headers=finder_headers,
        json={"report_id": report_id_str, "message": "Burst test item."},
    )
    assert req_res.status_code == 201
    req_id_str = req_res.json()["id"]
    req_id = uuid.UUID(req_id_str)

    await client.patch(
        f"/api/v1/recovery-requests/{req_id_str}",
        headers=owner_headers,
        json={"status": "ACCEPTED"},
    )

    # 4 concurrent requests (2 from requester, 2 from recipient)
    responses = await asyncio.gather(
        client.post(
            f"/api/v1/recovery-requests/{req_id_str}/confirm-handover",
            headers=finder_headers,
        ),
        client.post(
            f"/api/v1/recovery-requests/{req_id_str}/confirm-handover",
            headers=owner_headers,
        ),
        client.post(
            f"/api/v1/recovery-requests/{req_id_str}/confirm-handover",
            headers=finder_headers,
        ),
        client.post(
            f"/api/v1/recovery-requests/{req_id_str}/confirm-handover",
            headers=owner_headers,
        ),
        return_exceptions=True,
    )

    # All responses must be either 200 OK (confirmed / idempotent no-op)
    # or 422 if arriving after the request was marked COMPLETED
    for r in responses:
        assert isinstance(r, Response)
        assert r.status_code in (200, 422)

    # Verify database state
    async with AsyncSessionLocal() as session:
        rec_row = await session.get(RecoveryRequest, req_id)
        assert rec_row is not None
        assert rec_row.status == RecoveryRequestStatus.COMPLETED
        assert rec_row.requester_confirmed_at is not None
        assert rec_row.recipient_confirmed_at is not None

        rep_row = await session.get(Report, report_id)
        assert rep_row is not None
        assert rep_row.status == ReportStatus.RESOLVED

        # Exactly ONE report.resolved event
        resolved_events = (
            await session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.aggregate_id == report_id,
                    OutboxEvent.event_type == "report.resolved",
                )
            )
        ).all()
        assert len(resolved_events) == 1
