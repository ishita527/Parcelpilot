"""Mocked state-changing action store (escalations / follow-up tasks).

Every action starts as PENDING and is only ever executed by a distinct,
explicit confirm call (routers/actions.py) — never by the model deciding
to call a "confirmed" tool. This is what makes "confirmation before
action" a structural guarantee rather than a prompt instruction.

In-memory + append-only JSON-lines file for durability across restarts in
this demo; a real deployment would use a proper database.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field

_STORE_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "actions_log.jsonl")

_lock = threading.Lock()
_actions: dict[str, dict] = {}


@dataclass
class Action:
    id: str
    account_id: str
    kind: str  # "escalation" | "follow_up_task"
    order_id: str | None
    ticket_id: str | None
    reason: str
    proposed_action: str
    status: str = "pending"  # pending | confirmed | cancelled
    created_at: float = field(default_factory=time.time)
    confirmed_at: float | None = None


def _persist(action: Action) -> None:
    os.makedirs(os.path.dirname(_STORE_PATH), exist_ok=True)
    with open(_STORE_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(action)) + "\n")


def create_pending(account_id: str, kind: str, reason: str, proposed_action: str,
                    order_id: str | None = None, ticket_id: str | None = None) -> Action:
    action = Action(
        id=str(uuid.uuid4())[:8],
        account_id=account_id,
        kind=kind,
        order_id=order_id,
        ticket_id=ticket_id,
        reason=reason,
        proposed_action=proposed_action,
    )
    with _lock:
        _actions[action.id] = action
        _persist(action)
    return action


def get(action_id: str) -> Action | None:
    return _actions.get(action_id)


def list_for_account(account_id: str) -> list[Action]:
    actions = [a for a in _actions.values() if a.account_id == account_id]
    return sorted(actions, key=lambda a: a.created_at, reverse=True)


def confirm(action_id: str, account_id: str) -> Action:
    with _lock:
        action = _actions.get(action_id)
        if action is None:
            raise KeyError("Action not found.")
        if action.account_id != account_id:
            raise PermissionError("Action does not belong to this account.")
        if action.status != "pending":
            raise ValueError(f"Action is already {action.status}.")
        action.status = "confirmed"
        action.confirmed_at = time.time()
        _persist(action)
        return action


def cancel(action_id: str, account_id: str) -> Action:
    with _lock:
        action = _actions.get(action_id)
        if action is None:
            raise KeyError("Action not found.")
        if action.account_id != account_id:
            raise PermissionError("Action does not belong to this account.")
        if action.status != "pending":
            raise ValueError(f"Action is already {action.status}.")
        action.status = "cancelled"
        _persist(action)
        return action
