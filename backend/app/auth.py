"""Mock customer authentication.

There's no real password/identity check here (out of scope for the
assessment), but the *session token* itself is a genuine HMAC-signed,
tamper-evident credential: once issued for an account_id, the tool layer
trusts only the account_id embedded in a verified token, never a client-
supplied account_id in the request body. That's the actual access-control
enforcement point (see tools.py) — the login screen is just how the demo
picks which identity to sign the token for.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from fastapi import Header, HTTPException

from app.config import SESSION_SECRET, STAFF_TOKEN
from app.data_store import get_account

_TOKEN_TTL_SECONDS = 12 * 60 * 60


def _sign(payload: bytes) -> str:
    sig = hmac.new(SESSION_SECRET.encode(), payload, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).decode().rstrip("=")


def issue_token(account_id: str) -> str:
    body = json.dumps({"account_id": account_id, "iat": int(time.time())}).encode()
    body_b64 = base64.urlsafe_b64encode(body).decode().rstrip("=")
    sig = _sign(body_b64.encode())
    return f"{body_b64}.{sig}"


def _verify(token: str) -> dict:
    try:
        body_b64, sig = token.split(".", 1)
    except ValueError:
        raise HTTPException(401, "Malformed session token.")
    expected_sig = _sign(body_b64.encode())
    if not hmac.compare_digest(sig, expected_sig):
        raise HTTPException(401, "Invalid session token.")
    padded = body_b64 + "=" * (-len(body_b64) % 4)
    payload = json.loads(base64.urlsafe_b64decode(padded))
    if time.time() - payload["iat"] > _TOKEN_TTL_SECONDS:
        raise HTTPException(401, "Session token expired.")
    return payload


def get_current_account_id(authorization: str = Header(default="")) -> str:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing bearer session token.")
    token = authorization.removeprefix("Bearer ").strip()
    payload = _verify(token)
    account_id = payload["account_id"]
    if get_account(account_id) is None:
        raise HTTPException(401, "Session refers to an unknown account.")
    return account_id


def require_staff(x_staff_token: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_staff_token, STAFF_TOKEN):
        raise HTTPException(403, "Staff access token required.")
