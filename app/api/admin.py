import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.security_ip import get_client_ip
from app.db.database import get_db
from app.db.models import (
    ModerationCaseStatus,
    ModerationCategory,
    ModerationSubjectType,
    User,
)
from app.schemas.moderation import (
    ModerationCaseAction,
    ModerationCaseListResponse,
    ModerationCaseNoteCreate,
    ModerationCaseResponse,
    SecurityAuditLogListResponse,
)
from app.services.moderation import (
    add_case_internal_note,
    execute_case_moderation_action,
    get_moderation_case_by_id,
    list_moderation_cases,
    list_security_audit_logs,
)

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get(
    "/moderation/cases",
    response_model=ModerationCaseListResponse,
)
async def list_cases(
    status_filter: ModerationCaseStatus | None = Query(None, alias="status"),
    subject_type: ModerationSubjectType | None = Query(None),
    category: ModerationCategory | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_admin),
) -> Any:
    """Admin-only: list moderation cases with optional filters and pagination."""
    return await list_moderation_cases(
        db=db,
        status_filter=status_filter,
        subject_type=subject_type,
        category=category,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/moderation/cases/{case_id}",
    response_model=ModerationCaseResponse,
)
async def get_case(
    case_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_admin),
) -> Any:
    """Admin-only: retrieve a single moderation case by ID."""
    return await get_moderation_case_by_id(db=db, case_id=case_id)


@router.post(
    "/moderation/cases/{case_id}/notes",
    response_model=ModerationCaseResponse,
)
async def add_note(
    case_id: uuid.UUID,
    note_in: ModerationCaseNoteCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_admin),
) -> Any:
    """Admin-only: append internal notes to a moderation case."""
    client_ip = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    return await add_case_internal_note(
        db=db,
        case_id=case_id,
        note_in=note_in,
        admin_user=admin_user,
        ip_address=client_ip,
        user_agent=user_agent,
    )


@router.post(
    "/moderation/cases/{case_id}/actions",
    response_model=ModerationCaseResponse,
)
async def take_action(
    case_id: uuid.UUID,
    action_in: ModerationCaseAction,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_admin),
) -> Any:
    """Admin-only: take a moderation action on a case
    (hide, restore, suspend, dismiss).
    """
    client_ip = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    return await execute_case_moderation_action(
        db=db,
        case_id=case_id,
        action_in=action_in,
        admin_user=admin_user,
        ip_address=client_ip,
        user_agent=user_agent,
    )


@router.get(
    "/audit-logs",
    response_model=SecurityAuditLogListResponse,
)
@router.get(
    "/moderation/audit-logs",
    response_model=SecurityAuditLogListResponse,
    include_in_schema=False,
)
async def get_audit_logs(
    action: str | None = Query(None),
    target_type: str | None = Query(None),
    admin_id: uuid.UUID | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_admin),
) -> Any:
    """Admin-only: list append-only security audit log entries."""
    return await list_security_audit_logs(
        db=db,
        action=action,
        target_type=target_type,
        admin_id=admin_id,
        page=page,
        page_size=page_size,
    )
