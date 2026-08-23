import math

import pandas as pd
from fastapi import APIRouter, Depends

from app.auth import get_current_account_id
from app.data_store import tickets_for_account

router = APIRouter(prefix="/account", tags=["account"])


def _clean(value):
    if isinstance(value, pd.Timestamp):
        return None if pd.isna(value) else value.isoformat()
    if isinstance(value, float) and math.isnan(value):
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


@router.get("/tickets")
def list_my_tickets(account_id: str = Depends(get_current_account_id)):
    tickets = tickets_for_account(account_id)
    return [{k: _clean(v) for k, v in t.items()} for t in tickets]
