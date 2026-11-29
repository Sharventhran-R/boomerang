import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    ModerationActionType,
    ModerationCase,
    ModerationCaseStatus,
    ModerationCategory,
    ModerationComplaint,
    ModerationSubjectType,
    RecoveryRequest,
    Report,
    SecurityAuditLog,
    User,
    UserSession,
)
from app.schemas.moderation import (
    ComplaintCreate,
    ModerationCaseAction,
    ModerationCaseNoteCreate,
)


async def create_moderation_complaint(
    db: AsyncSession,
    complaint_in: ComplaintCreate,
    current_user: User,
) -> ModerationComplaint:
    """Creates a user moderation complaint, grouping complaints
    into an active ModerationCase.
    """
    # 1. Validation of subject and self-report prevention
    reported_user_id: uuid.UUID | None = None
    if complaint_in.subject_type == ModerationSubjectType.REPORT:
        report_res = await db.execute(
            select(Report).where(Report.id == complaint_in.subject_id)
        )
        report = report_res.scalar_one_or_none()
        if not report:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Report not found",
            )
        if report.created_by_user_id == current_user.id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="You cannot report your own listing",
            )
        reported_user_id = report.created_by_user_id

    elif complaint_in.subject_type == ModerationSubjectType.USER:
        user_res = await db.execute(
            select(User).where(User.id == complaint_in.subject_id)
        )
        target_user = user_res.scalar_one_or_none()
        if not target_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )
        if target_user.id == current_user.id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="You cannot report your own account",
            )
        reported_user_id = target_user.id

    elif complaint_in.subject_type == ModerationSubjectType.RECOVERY_REQUEST:
        rr_res = await db.execute(
            select(RecoveryRequest).where(RecoveryRequest.id == complaint_in.subject_id)
        )
        rr = rr_res.scalar_one_or_none()
        if not rr:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Recovery request not found",
            )
        if rr.requester_id == current_user.id:
            reported_user_id = rr.recipient_id
        elif rr.recipient_id == current_user.id:
            reported_user_id = rr.requester_id
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not a participant in this recovery request",
            )

    # 2. Check duplicate complaint spam by same user
    existing_complaint_res = await db.execute(
        select(ModerationComplaint).where(
            ModerationComplaint.reporter_user_id == current_user.id,
            ModerationComplaint.subject_type == complaint_in.subject_type,
            ModerationComplaint.subject_id == complaint_in.subject_id,
        )
    )
    if existing_complaint_res.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already submitted a complaint for this item",
        )

    # 3. Find or create an open/under_review ModerationCase
    case_stmt = select(ModerationCase).where(
        ModerationCase.subject_type == complaint_in.subject_type,
        ModerationCase.subject_id == complaint_in.subject_id,
        ModerationCase.status.in_(
            [ModerationCaseStatus.OPEN, ModerationCaseStatus.UNDER_REVIEW]
        ),
    )
    case_res = await db.execute(case_stmt)
    case = case_res.scalar_one_or_none()

    if case is None:
        case = ModerationCase(
            subject_type=complaint_in.subject_type,
            subject_id=complaint_in.subject_id,
            reported_user_id=reported_user_id,
            category=complaint_in.category,
            status=ModerationCaseStatus.OPEN,
            priority=0,
            reporter_count=1,
        )
        db.add(case)
        await db.flush()
    else:
        case.reporter_count += 1
        case.updated_at = datetime.now(UTC)

    # 4. Create ModerationComplaint
    complaint = ModerationComplaint(
        case_id=case.id,
        reporter_user_id=current_user.id,
        subject_type=complaint_in.subject_type,
        subject_id=complaint_in.subject_id,
        category=complaint_in.category,
        reason=complaint_in.reason,
    )
    db.add(complaint)
    await db.commit()
    await db.refresh(complaint)
    return complaint


async def list_moderation_cases(
    db: AsyncSession,
    status_filter: ModerationCaseStatus | None = None,
    subject_type: ModerationSubjectType | None = None,
    category: ModerationCategory | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Admin-only: lists moderation cases with filtering and pagination."""
    count_query = select(func.count(ModerationCase.id))
    query = (
        select(ModerationCase)
        .options(selectinload(ModerationCase.complaints))
        .order_by(
            ModerationCase.priority.desc(),
            ModerationCase.reporter_count.desc(),
            desc(ModerationCase.created_at),
        )
    )

    filters = []
    if status_filter:
        filters.append(ModerationCase.status == status_filter)
    if subject_type:
        filters.append(ModerationCase.subject_type == subject_type)
    if category:
        filters.append(ModerationCase.category == category)

    if filters:
        count_query = count_query.where(*filters)
        query = query.where(*filters)

    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0

    query = query.offset((page - 1) * page_size).limit(page_size)
    items_res = await db.execute(query)
    items = items_res.scalars().all()

    total_pages = (total + page_size - 1) // page_size if total > 0 else 1

    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
    }


async def get_moderation_case_by_id(
    db: AsyncSession,
    case_id: uuid.UUID,
) -> ModerationCase:
    """Admin-only: retrieves a single moderation case by ID."""
    stmt = (
        select(ModerationCase)
        .options(selectinload(ModerationCase.complaints))
        .where(ModerationCase.id == case_id)
    )
    res = await db.execute(stmt)
    case = res.scalar_one_or_none()
    if not case:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Moderation case not found",
        )
    return case


async def add_case_internal_note(
    db: AsyncSession,
    case_id: uuid.UUID,
    note_in: ModerationCaseNoteCreate,
    admin_user: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> ModerationCase:
    """Admin-only: appends an internal note and records an audit log entry."""
    case = await get_moderation_case_by_id(db, case_id)

    timestamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    new_entry = f"[{timestamp}] {admin_user.name} ({admin_user.email}):\n{note_in.note}"

    if case.internal_notes:
        case.internal_notes = f"{case.internal_notes}\n\n{new_entry}"
    else:
        case.internal_notes = new_entry

    case.updated_at = datetime.now(UTC)

    # Append-only audit record
    audit_entry = SecurityAuditLog(
        admin_id=admin_user.id,
        action=ModerationActionType.ADD_NOTE.value,
        target_type="MODERATION_CASE",
        target_id=case.id,
        case_id=case.id,
        reason=note_in.note,
        before_state=None,
        after_state=None,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.add(audit_entry)
    await db.commit()
    return await get_moderation_case_by_id(db, case.id)


async def execute_case_moderation_action(
    db: AsyncSession,
    case_id: uuid.UUID,
    action_in: ModerationCaseAction,
    admin_user: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> ModerationCase:
    """Admin-only: executes a moderation action transactionally with audit logging."""
    # 1. Lock ModerationCase row
    stmt = select(ModerationCase).where(ModerationCase.id == case_id).with_for_update()
    case_res = await db.execute(stmt)
    case = case_res.scalar_one_or_none()
    if not case:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Moderation case not found",
        )

    before_state: dict[str, Any] = {}
    after_state: dict[str, Any] = {}
    now = datetime.now(UTC)

    # 2. Execute target mutation
    if action_in.action == ModerationActionType.HIDE_REPORT:
        report_stmt = (
            select(Report).where(Report.id == case.subject_id).with_for_update()
        )
        report_res = await db.execute(report_stmt)
        report = report_res.scalar_one_or_none()
        if not report:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Report subject not found",
            )
        before_state = {
            "is_hidden": report.is_hidden,
            "status": report.status.value,
        }
        report.is_hidden = True
        report.hidden_reason = action_in.reason
        report.hidden_at = now
        after_state = {
            "is_hidden": True,
            "hidden_reason": action_in.reason,
            "hidden_at": now.isoformat(),
        }
        case.status = ModerationCaseStatus.ACTION_TAKEN

    elif action_in.action == ModerationActionType.RESTORE_REPORT:
        report_stmt = (
            select(Report).where(Report.id == case.subject_id).with_for_update()
        )
        report_res = await db.execute(report_stmt)
        report = report_res.scalar_one_or_none()
        if not report:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Report subject not found",
            )
        before_state = {
            "is_hidden": report.is_hidden,
            "hidden_reason": report.hidden_reason,
        }
        report.is_hidden = False
        report.hidden_reason = None
        report.hidden_at = None
        after_state = {"is_hidden": False}
        case.status = ModerationCaseStatus.ACTION_TAKEN

    elif action_in.action == ModerationActionType.SUSPEND_USER:
        target_uid = case.reported_user_id or case.subject_id
        user_stmt = select(User).where(User.id == target_uid).with_for_update()
        user_res = await db.execute(user_stmt)
        target_user = user_res.scalar_one_or_none()
        if not target_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target user not found",
            )

        expiry: datetime
        if action_in.suspended_until is not None:
            target_dt = (
                action_in.suspended_until.replace(tzinfo=UTC)
                if action_in.suspended_until.tzinfo is None
                else action_in.suspended_until
            )
            if target_dt <= now:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="suspended_until must be strictly in the future",
                )
            expiry = target_dt
        elif action_in.suspension_days is not None:
            if action_in.suspension_days < 1:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="suspension_days must be at least 1",
                )
            expiry = now + timedelta(days=action_in.suspension_days)
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Either suspension_days or a future suspended_until "
                    "timestamp is required"
                ),
            )

        before_state = {
            "is_suspended": target_user.is_suspended,
            "suspended_until": target_user.suspended_until.isoformat()
            if target_user.suspended_until
            else None,
            "suspension_reason": target_user.suspension_reason,
        }
        target_user.is_suspended = True
        target_user.suspended_until = expiry
        target_user.suspension_reason = action_in.reason

        # Immediately revoke all active sessions for suspended user
        await db.execute(
            update(UserSession)
            .where(
                UserSession.user_id == target_user.id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )

        after_state = {
            "is_suspended": True,
            "suspended_until": target_user.suspended_until.isoformat(),
            "suspension_reason": action_in.reason,
        }
        if action_in.suspension_days is not None:
            after_state["suspension_days"] = action_in.suspension_days
        case.status = ModerationCaseStatus.ACTION_TAKEN

    elif action_in.action == ModerationActionType.UNSUSPEND_USER:
        target_uid = case.reported_user_id or case.subject_id
        user_stmt = select(User).where(User.id == target_uid).with_for_update()
        user_res = await db.execute(user_stmt)
        target_user = user_res.scalar_one_or_none()
        if not target_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target user not found",
            )
        before_state = {
            "is_suspended": target_user.is_suspended,
            "suspended_until": target_user.suspended_until.isoformat()
            if target_user.suspended_until
            else None,
            "suspension_reason": target_user.suspension_reason,
        }
        target_user.is_suspended = False
        target_user.suspended_until = None
        target_user.suspension_reason = None
        after_state = {
            "is_suspended": False,
            "suspended_until": None,
            "suspension_reason": None,
        }
        case.status = ModerationCaseStatus.ACTION_TAKEN

    elif action_in.action == ModerationActionType.DISMISS:
        before_state = {"status": case.status.value}
        case.status = ModerationCaseStatus.DISMISSED
        after_state = {"status": ModerationCaseStatus.DISMISSED.value}

    # 3. Update case metadata
    case.action_taken = action_in.action
    case.resolution_reason = action_in.reason
    case.resolved_at = now
    case.assigned_admin_id = admin_user.id
    case.updated_at = now

    if action_in.internal_notes:
        ts = now.strftime("%Y-%m-%d %H:%M:%S UTC")
        note_text = f"[{ts}] {admin_user.name}: {action_in.internal_notes}"
        if case.internal_notes:
            case.internal_notes = f"{case.internal_notes}\n\n{note_text}"
        else:
            case.internal_notes = note_text

    # 4. Insert append-only security audit log
    audit_log = SecurityAuditLog(
        admin_id=admin_user.id,
        action=action_in.action.value,
        target_type=case.subject_type.value,
        target_id=case.subject_id,
        case_id=case.id,
        reason=action_in.reason,
        before_state=before_state,
        after_state=after_state,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.add(audit_log)

    # 5. Commit atomically
    await db.commit()
    return await get_moderation_case_by_id(db, case.id)


async def list_security_audit_logs(
    db: AsyncSession,
    action: str | None = None,
    target_type: str | None = None,
    admin_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Admin-only: queries append-only security audit records."""
    count_query = select(func.count(SecurityAuditLog.id))
    query = select(SecurityAuditLog).order_by(desc(SecurityAuditLog.created_at))

    filters = []
    if action:
        filters.append(SecurityAuditLog.action == action)
    if target_type:
        filters.append(SecurityAuditLog.target_type == target_type)
    if admin_id:
        filters.append(SecurityAuditLog.admin_id == admin_id)

    if filters:
        count_query = count_query.where(*filters)
        query = query.where(*filters)

    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0

    query = query.offset((page - 1) * page_size).limit(page_size)
    items_res = await db.execute(query)
    items = items_res.scalars().all()

    total_pages = (total + page_size - 1) // page_size if total > 0 else 1

    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
    }
