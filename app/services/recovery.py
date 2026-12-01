import math
import uuid
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import HTTPException, status
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    RecoveryRequest,
    RecoveryRequestStatus,
    Report,
    ReportStatus,
    User,
)
from app.schemas.recovery import (
    CreateRecoveryRequest,
    RecoveryRequestListResponse,
    UpdateRecoveryRequestStatus,
)
from app.services.outbox import (
    build_recovery_request_created_event,
    build_recovery_request_updated_event,
    build_report_resolved_event,
    create_outbox_event,
)


async def get_recovery_request_by_id(
    db: AsyncSession, request_id: uuid.UUID
) -> RecoveryRequest | None:
    query = (
        select(RecoveryRequest)
        .options(
            selectinload(RecoveryRequest.report),
            selectinload(RecoveryRequest.requester),
            selectinload(RecoveryRequest.recipient),
        )
        .where(RecoveryRequest.id == request_id)
    )
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def create_recovery_request(
    db: AsyncSession, requester_id: uuid.UUID, request_in: CreateRecoveryRequest
) -> RecoveryRequest:
    # 1. Row-lock parent report to serialize concurrent recovery claims for this report
    report_query = (
        select(Report).where(Report.id == request_in.report_id).with_for_update()
    )
    report = (await db.execute(report_query)).scalar_one_or_none()
    if not report or report.is_hidden:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found",
        )

    if report.created_by_user_id == requester_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot initiate recovery request on your own report",
        )

    if report.status != ReportStatus.ACTIVE:
        rep_status = report.status.value.lower()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot initiate recovery request on {rep_status} report",
        )

    # Verify neither requester nor report owner account was deleted
    users_res = await db.execute(
        select(User.id, User.is_deleted).where(
            User.id.in_([requester_id, report.created_by_user_id])
        )
    )
    deleted_map = {row.id: row.is_deleted for row in users_res.all()}
    if deleted_map.get(requester_id, True) or deleted_map.get(
        report.created_by_user_id, True
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot initiate recovery request involving a deleted account",
        )

    # 2. Check for existing pending or accepted request under row lock
    existing_query = select(RecoveryRequest).where(
        RecoveryRequest.report_id == request_in.report_id,
        RecoveryRequest.requester_id == requester_id,
        RecoveryRequest.status.in_(
            [RecoveryRequestStatus.PENDING, RecoveryRequestStatus.ACCEPTED]
        ),
    )
    res = await db.execute(existing_query)
    if res.scalars().first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A pending or accepted recovery request already exists for this report"
            ),
        )

    recovery_req = RecoveryRequest(
        report_id=request_in.report_id,
        requester_id=requester_id,
        recipient_id=report.created_by_user_id,
        status=RecoveryRequestStatus.PENDING,
        message=request_in.message,
    )
    db.add(recovery_req)
    await db.flush()

    # 3. Enqueue recovery_request.created in the exact same database transaction
    event = build_recovery_request_created_event(recovery_req)
    await create_outbox_event(db, event)

    await db.commit()

    loaded = await get_recovery_request_by_id(db, recovery_req.id)
    assert loaded is not None
    return loaded


async def list_recovery_requests(
    db: AsyncSession,
    user_id: uuid.UUID,
    filter_type: str | None = None,
    req_status: RecoveryRequestStatus | None = None,
    report_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> RecoveryRequestListResponse:
    conditions = []

    if filter_type == "received":
        conditions.append(RecoveryRequest.recipient_id == user_id)
    elif filter_type == "sent":
        conditions.append(RecoveryRequest.requester_id == user_id)
    else:
        conditions.append(
            or_(
                RecoveryRequest.recipient_id == user_id,
                RecoveryRequest.requester_id == user_id,
            )
        )

    if req_status:
        conditions.append(RecoveryRequest.status == req_status)

    if report_id:
        conditions.append(RecoveryRequest.report_id == report_id)

    count_query = select(func.count(RecoveryRequest.id)).where(*conditions)
    total_result = await db.execute(count_query)
    total = total_result.scalar_one()

    total_pages = math.ceil(total / page_size) if total > 0 else 1

    query = (
        select(RecoveryRequest)
        .options(
            selectinload(RecoveryRequest.report),
            selectinload(RecoveryRequest.requester),
            selectinload(RecoveryRequest.recipient),
        )
        .where(*conditions)
        .order_by(desc(RecoveryRequest.created_at))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    result = await db.execute(query)
    items = list(result.scalars().all())

    return RecoveryRequestListResponse(
        items=cast(list[Any], items),
        page=page,
        page_size=page_size,
        total=total,
        total_pages=total_pages,
    )


async def update_recovery_request_status(
    db: AsyncSession,
    recovery_req: RecoveryRequest,
    current_user: User,
    update_in: UpdateRecoveryRequestStatus,
) -> RecoveryRequest:
    # 1. Row-lock RecoveryRequest to prevent concurrent contradictory updates
    req_query = (
        select(RecoveryRequest)
        .where(RecoveryRequest.id == recovery_req.id)
        .with_for_update()
    )
    locked_req = (await db.execute(req_query)).scalar_one_or_none()
    if not locked_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recovery request not found",
        )

    # 2. Row-lock associated Report
    report_query = (
        select(Report).where(Report.id == locked_req.report_id).with_for_update()
    )
    report = (await db.execute(report_query)).scalar_one_or_none()

    # 3. Ownership / Participant authorization check
    if current_user.id not in (locked_req.requester_id, locked_req.recipient_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update this recovery request",
        )

    current_status = locked_req.status
    target_status = update_in.status

    # 4. Check terminal states
    terminal_statuses = {
        RecoveryRequestStatus.REJECTED,
        RecoveryRequestStatus.CANCELLED,
        RecoveryRequestStatus.COMPLETED,
    }
    if current_status in terminal_statuses:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Cannot transition from terminal status '{current_status.value}'",
        )

    # 5. Associated report must still be ACTIVE and not hidden
    if not report or report.is_hidden or report.status != ReportStatus.ACTIVE:
        rep_status = report.status.value.lower() if report else "deleted"
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Cannot update recovery request on {rep_status} report",
        )

    # 6. Forbid direct transition to COMPLETED via status update
    if target_status == RecoveryRequestStatus.COMPLETED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Direct transition to COMPLETED via status update is forbidden. "
                "Both participants must independently confirm physical handover "
                "via the confirm-handover action."
            ),
        )

    # Same-status update (e.g. updating verification response)
    if current_status == target_status:
        if update_in.verification_response is not None:
            locked_req.verification_response = update_in.verification_response
            await db.commit()
            loaded = await get_recovery_request_by_id(db, locked_req.id)
            assert loaded is not None
            return loaded
        return locked_req

    # 7. Transition matrix
    if current_status == RecoveryRequestStatus.PENDING:
        if current_user.id == locked_req.recipient_id:
            if target_status not in (
                RecoveryRequestStatus.ACCEPTED,
                RecoveryRequestStatus.REJECTED,
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=(
                        f"Recipient cannot transition request from PENDING to "
                        f"'{target_status.value}'"
                    ),
                )
        elif current_user.id == locked_req.requester_id:
            if target_status != RecoveryRequestStatus.CANCELLED:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=(
                        f"Requester cannot transition request from PENDING to "
                        f"'{target_status.value}'"
                    ),
                )
    elif current_status == RecoveryRequestStatus.ACCEPTED:
        # Either participant may cancel prior to mutual handover confirmation
        if target_status != RecoveryRequestStatus.CANCELLED:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Cannot transition request from ACCEPTED to "
                    f"'{target_status.value}'. To complete recovery, "
                    f"both participants must confirm handover."
                ),
            )

    locked_req.status = target_status
    if update_in.verification_response is not None:
        locked_req.verification_response = update_in.verification_response

    db.add(locked_req)

    # 8. Enqueue recovery_request.updated event
    status_updated_event = build_recovery_request_updated_event(
        recovery_req=locked_req,
        previous_status=current_status,
        new_status=target_status,
    )
    await create_outbox_event(db, status_updated_event)

    await db.commit()
    loaded = await get_recovery_request_by_id(db, locked_req.id)
    assert loaded is not None
    return loaded


async def confirm_recovery_handover(
    db: AsyncSession,
    request_id: uuid.UUID,
    current_user: User,
) -> RecoveryRequest:
    """Independently records physical handover confirmation.

    Two-Party Mutual Confirmation Guarantee:
    - First confirmation: Sets the participant's timestamp (requester_confirmed_at or
      recipient_confirmed_at) and remains in ACCEPTED status.
    - Second confirmation: Once both timestamps are persisted, atomically marks the
      recovery request COMPLETED and the associated report RESOLVED.
    - Both rows are locked via SELECT ... FOR UPDATE to eliminate concurrency races.
    """
    # 1. Row-lock RecoveryRequest
    req_query = (
        select(RecoveryRequest)
        .where(RecoveryRequest.id == request_id)
        .with_for_update()
    )
    recovery_req = (await db.execute(req_query)).scalar_one_or_none()
    if not recovery_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recovery request not found",
        )

    # 2. Row-lock associated Report
    report_query = (
        select(Report).where(Report.id == recovery_req.report_id).with_for_update()
    )
    report = (await db.execute(report_query)).scalar_one_or_none()
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Associated report not found",
        )

    # 3. Ownership / Participant authorization check
    if current_user.id not in (recovery_req.requester_id, recovery_req.recipient_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to confirm handover for this recovery request",
        )

    # 4. Check terminal states
    if recovery_req.status in (
        RecoveryRequestStatus.REJECTED,
        RecoveryRequestStatus.CANCELLED,
        RecoveryRequestStatus.COMPLETED,
    ):
        status_str = recovery_req.status.value.lower()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Cannot confirm handover on {status_str} recovery request",
        )

    # 5. Handover confirmation requires ACCEPTED status
    if recovery_req.status != RecoveryRequestStatus.ACCEPTED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Cannot confirm handover before recovery request is accepted",
        )

    # 6. Report must still be ACTIVE and not hidden
    if report.is_hidden or report.status != ReportStatus.ACTIVE:
        rep_status = report.status.value.lower()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Cannot confirm handover on {rep_status} report",
        )

    # 7. Record participant-specific confirmation timestamp
    now = datetime.now(UTC)
    if current_user.id == recovery_req.requester_id:
        if recovery_req.requester_confirmed_at is None:
            recovery_req.requester_confirmed_at = now
    elif current_user.id == recovery_req.recipient_id:
        if recovery_req.recipient_confirmed_at is None:
            recovery_req.recipient_confirmed_at = now

    # 8. Check if mutual two-party confirmation is now complete
    both_confirmed = (
        recovery_req.requester_confirmed_at is not None
        and recovery_req.recipient_confirmed_at is not None
    )

    if both_confirmed:
        previous_status = recovery_req.status
        recovery_req.status = RecoveryRequestStatus.COMPLETED
        report.status = ReportStatus.RESOLVED

        db.add(recovery_req)
        db.add(report)

        # Enqueue recovery_request.updated event
        status_updated_event = build_recovery_request_updated_event(
            recovery_req=recovery_req,
            previous_status=previous_status,
            new_status=RecoveryRequestStatus.COMPLETED,
        )
        await create_outbox_event(db, status_updated_event)

        # Enqueue report.resolved event atomically
        report_resolved_event = build_report_resolved_event(
            report_id=report.id,
            resolution_reason="recovery_completed",
            associated_recovery_request_id=recovery_req.id,
        )
        await create_outbox_event(db, report_resolved_event)
    else:
        db.add(recovery_req)

    await db.commit()
    loaded = await get_recovery_request_by_id(db, recovery_req.id)
    assert loaded is not None
    return loaded
