from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.schemas import AnalyticsOverviewResponse
from app.auth.dependencies import require_roles
from app.auth.roles import Role
from app.db.models import User
from app.db.session import get_db_session
from app.repositories.analytics import AnalyticsRepository

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/overview", response_model=AnalyticsOverviewResponse)
async def get_analytics_overview(
    days: int | None = Query(default=30, ge=1, le=365),
    _user: User = Depends(
        require_roles(Role.CLAIMS_OFFICER, Role.FRAUD_INVESTIGATOR, Role.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticsOverviewResponse:
    return await AnalyticsRepository(session).get_overview(days=days)
