from typing import Any

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_active_user
from app.db.database import get_db
from app.db.models import User
from app.schemas.moderation import ComplaintCreate, ComplaintResponse
from app.services.moderation import create_moderation_complaint
from app.services.rate_limiter import check_moderation_complaint_rate_limits

router = APIRouter(prefix="/moderation", tags=["moderation"])


@router.post(
    "/report",
    response_model=ComplaintResponse,
    status_code=status.HTTP_201_CREATED,
)
async def report_listing(
    request: Request,
    response: Response,
    complaint_in: ComplaintCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_active_user),
) -> Any:
    """Submit a moderation report/complaint regarding a listing,
    user, or recovery request.
    """
    await check_moderation_complaint_rate_limits(
        request=request,
        user_id=current_user.id,
        response=response,
    )
    complaint = await create_moderation_complaint(
        db=db,
        complaint_in=complaint_in,
        current_user=current_user,
    )
    return complaint
