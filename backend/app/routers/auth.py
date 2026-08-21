from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.auth import issue_token
from app.data_store import all_accounts, get_account

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    account_id: str


@router.get("/accounts")
def list_accounts():
    """Demo helper: lets the login screen show pickable mock identities."""
    return [
        {"account_id": a["account_id"], "account_name": a["account_name"], "plan": a["plan"]}
        for a in all_accounts()
    ]


@router.post("/login")
def login(body: LoginRequest):
    account = get_account(body.account_id)
    if account is None:
        raise HTTPException(404, "Unknown account_id.")
    token = issue_token(body.account_id)
    return {"token": token, "account_id": body.account_id, "account_name": account["account_name"]}
