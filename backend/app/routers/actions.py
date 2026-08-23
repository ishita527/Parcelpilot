from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException

from app import actions_store
from app.auth import get_current_account_id

router = APIRouter(prefix="/actions", tags=["actions"])


@router.get("")
def list_actions(account_id: str = Depends(get_current_account_id)):
    return [asdict(a) for a in actions_store.list_for_account(account_id)]


@router.get("/{action_id}")
def get_action(action_id: str, account_id: str = Depends(get_current_account_id)):
    action = actions_store.get(action_id)
    if action is None or action.account_id != account_id:
        raise HTTPException(404, "Action not found.")
    return asdict(action)


@router.post("/{action_id}/confirm")
def confirm_action(action_id: str, account_id: str = Depends(get_current_account_id)):
    try:
        action = actions_store.confirm(action_id, account_id)
    except KeyError:
        raise HTTPException(404, "Action not found.")
    except PermissionError:
        raise HTTPException(403, "This action does not belong to your account.")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return asdict(action)


@router.post("/{action_id}/cancel")
def cancel_action(action_id: str, account_id: str = Depends(get_current_account_id)):
    try:
        action = actions_store.cancel(action_id, account_id)
    except KeyError:
        raise HTTPException(404, "Action not found.")
    except PermissionError:
        raise HTTPException(403, "This action does not belong to your account.")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return asdict(action)
