"""Tool schemas (Gemini function-calling format) and the dispatch layer.

Access control lives here, not in the system prompt: every function below
takes the verified `account_id` from the session (see auth.py) and filters
data server-side. If the model asks for another account's order, the tool
simply won't return it — no prompt wording can bypass that.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import pandas as pd

from app import actions_store, business_rules, data_store, documents
from app.config import SNAPSHOT_TIME

TOOLS: list[dict] = [
    {
        "name": "search_documents",
        "description": (
            "Search ParcelPilot's policies, SOPs, product-ops/known-issues guide, and the "
            "caller's own signed customer agreement (if any). Returns the most relevant "
            "sections with source file, status (CURRENT only by default), and heading. "
            "Always prefer the caller's own contract over general policy when both are "
            "returned — a contract overrides general policy wherever they conflict."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Natural-language search query."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "query_account_data",
        "description": (
            "Look up the caller's own account, orders, or tickets. Always scoped to the "
            "authenticated customer's account — you cannot fetch another account's data. "
            "entity='account' returns account info. entity='order' with order_id returns one "
            "order (only if it belongs to this account). entity='orders' lists all of this "
            "account's orders. entity='ticket' with ticket_id returns one ticket. "
            "entity='tickets' lists all of this account's tickets."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "entity": {"type": "STRING", "enum": ["account", "order", "orders", "ticket", "tickets"]},
                "order_id": {"type": "STRING", "description": "Required when entity='order'."},
                "ticket_id": {"type": "STRING", "description": "Required when entity='ticket'."},
            },
            "required": ["entity"],
        },
    },
    {
        "name": "calculate_cancellation_or_credit",
        "description": (
            "Deterministically compute whether an order can be cancelled (and any fee), or "
            "whether a failed-pickup service credit applies (and the amount), applying the "
            "correct contract override or default SOP/policy rule for the order's account. "
            "Use this instead of doing the arithmetic yourself. Only works on orders "
            "belonging to the caller's own account."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "order_id": {"type": "STRING"},
                "calculation": {"type": "STRING", "enum": ["cancellation", "service_credit"]},
            },
            "required": ["order_id", "calculation"],
        },
    },
    {
        "name": "create_escalation",
        "description": (
            "Propose a state-changing action: escalate an issue to the ParcelPilot support "
            "team, or create a follow-up task. This does NOT execute anything yet — it only "
            "creates a pending proposal that the customer must explicitly confirm before it "
            "takes effect. Use this whenever a request needs human judgment, an "
            "unsupported exception, or an action outside your own capabilities (e.g. issuing a "
            "credit above the manager-approval threshold, a P1 outage, a billing-contact "
            "change, or anything the documents/data don't clearly resolve)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "kind": {"type": "STRING", "enum": ["escalation", "follow_up_task"]},
                "reason": {"type": "STRING", "description": "Why this needs human attention."},
                "proposed_action": {"type": "STRING", "description": "Exactly what should happen if confirmed."},
                "order_id": {"type": "STRING"},
                "ticket_id": {"type": "STRING"},
            },
            "required": ["kind", "reason", "proposed_action"],
        },
    },
    {
        "name": "check_action_status",
        "description": (
            "Check the current real status (pending / confirmed / cancelled) of a previously "
            "proposed escalation or follow-up task, by its pending_action_id. Call this whenever "
            "the customer asks whether something you proposed earlier has actually been done, "
            "confirmed, or cancelled — the customer may have already confirmed or cancelled it "
            "since you proposed it, and your own memory of the conversation is NOT a reliable "
            "source for this; only this tool reflects the real current state."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "pending_action_id": {"type": "STRING"},
            },
            "required": ["pending_action_id"],
        },
    },
]


def _clean(value: Any) -> Any:
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.isoformat()
    if isinstance(value, float) and math.isnan(value):
        return None
    if value is pd.NaT:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _clean_record(record: dict) -> dict:
    return {k: _clean(v) for k, v in record.items()}


def dispatch(tool_name: str, tool_input: dict, account_id: str) -> dict:
    # The model sometimes leaves out a required argument. Report it back so it
    # can correct the call, instead of crashing the whole chat turn.
    schema = next((t["parameters"] for t in TOOLS if t["name"] == tool_name), {})
    missing = [name for name in schema.get("required", []) if not tool_input.get(name)]
    if missing:
        return {"error": f"Missing required argument(s): {', '.join(missing)}. Call the tool again with them."}
    if tool_name == "search_documents":
        return _search_documents(tool_input, account_id)
    if tool_name == "query_account_data":
        return _query_account_data(tool_input, account_id)
    if tool_name == "calculate_cancellation_or_credit":
        return _calculate(tool_input, account_id)
    if tool_name == "create_escalation":
        return _create_escalation(tool_input, account_id)
    if tool_name == "check_action_status":
        return _check_action_status(tool_input, account_id)
    return {"error": f"Unknown tool '{tool_name}'."}


_MAX_CHUNK_CHARS = 500


def _search_documents(tool_input: dict, account_id: str) -> dict:
    results = documents.search_documents(tool_input["query"], allowed_account_ids={account_id}, top_k=3)
    # Trim what actually reaches the model: drop fields it doesn't need to
    # reason (doc_title is redundant with source_file, relevance is a
    # retrieval-internal score, account_id is already enforced server-side)
    # and cap each chunk's text, instead of forwarding full chunk objects.
    trimmed = [
        {
            "source_file": r["source_file"],
            "status": r["status"],
            "doc_type": r["doc_type"],
            "heading": r["heading"],
            "text": r["text"][:_MAX_CHUNK_CHARS],
        }
        for r in results
    ]
    return {"results": trimmed}


def _query_account_data(tool_input: dict, account_id: str) -> dict:
    entity = tool_input["entity"]
    if entity == "account":
        return {"account": _clean_record(data_store.get_account(account_id) or {})}
    if entity == "order":
        order_id = tool_input.get("order_id")
        order = data_store.get_order(order_id) if order_id else None
        if order is None or order["account_id"] != account_id:
            return {"error": "Order not found for this account."}
        return {"order": _clean_record(order)}
    if entity == "orders":
        return {"orders": [_clean_record(o) for o in data_store.orders_for_account(account_id)]}
    if entity == "ticket":
        ticket_id = tool_input.get("ticket_id")
        ticket = data_store.get_ticket(ticket_id) if ticket_id else None
        if ticket is None or ticket["account_id"] != account_id:
            return {"error": "Ticket not found for this account."}
        return {"ticket": _clean_record(ticket)}
    if entity == "tickets":
        return {"tickets": [_clean_record(t) for t in data_store.tickets_for_account(account_id)]}
    return {"error": f"Unknown entity '{entity}'."}


def _calculate(tool_input: dict, account_id: str) -> dict:
    order_id = tool_input["order_id"]
    order = data_store.get_order(order_id)
    if order is None or order["account_id"] != account_id:
        return {"error": "Order not found for this account."}

    calculation = tool_input["calculation"]
    if calculation == "cancellation":
        result = business_rules.cancellation_eligibility(order)
        return {
            "can_cancel": result.can_cancel,
            "fee_inr": result.fee_inr,
            "reason": result.reason,
            "source": result.source,
        }
    if calculation == "service_credit":
        result = business_rules.service_credit_eligibility(order)
        return {
            "eligible": result.eligible,
            "credit_inr": result.credit_inr,
            "reason": result.reason,
            "source": result.source,
            "needs_manager_approval": result.needs_manager_approval,
            "caveats": result.caveats,
        }
    return {"error": f"Unknown calculation '{calculation}'."}


def _create_escalation(tool_input: dict, account_id: str) -> dict:
    order_id = tool_input.get("order_id")
    ticket_id = tool_input.get("ticket_id")
    if order_id and (data_store.get_order(order_id) or {}).get("account_id") != account_id:
        return {"error": "Order not found for this account."}
    if ticket_id and (data_store.get_ticket(ticket_id) or {}).get("account_id") != account_id:
        return {"error": "Ticket not found for this account."}

    action = actions_store.create_pending(
        account_id=account_id,
        kind=tool_input["kind"],
        reason=tool_input["reason"],
        proposed_action=tool_input["proposed_action"],
        order_id=order_id,
        ticket_id=ticket_id,
    )
    return {
        "pending_action_id": action.id,
        "status": "pending_confirmation",
        "message": "This action has NOT been executed. Show the user this proposal and ask them "
        "to confirm before anything happens.",
    }


def _check_action_status(tool_input: dict, account_id: str) -> dict:
    action = actions_store.get(tool_input["pending_action_id"])
    if action is None or action.account_id != account_id:
        return {"error": "No such action for this account."}
    return {
        "pending_action_id": action.id,
        "status": action.status,
        "kind": action.kind,
        "reason": action.reason,
        "proposed_action": action.proposed_action,
        "order_id": action.order_id,
        "ticket_id": action.ticket_id,
    }
