from fastapi import APIRouter, Depends

from app.auth import require_staff
from app.insights import build_insights

router = APIRouter(prefix="/internal", tags=["internal"])


@router.get("/insights", dependencies=[Depends(require_staff)])
def get_insights():
    return build_insights()
