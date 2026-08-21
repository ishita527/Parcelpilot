"""The Claude tool-use agent loop for the customer-facing chatbot."""
from __future__ import annotations

from anthropic import Anthropic

from app.config import ANTHROPIC_API_KEY, CLAUDE_MODEL, SNAPSHOT_TIME
from app.data_store import get_account
from app.tools import TOOLS, dispatch

_client = Anthropic(api_key=ANTHROPIC_API_KEY)

_MAX_TOOL_ITERATIONS = 6

_TOOL_LABELS = {
    "search_documents": "Searched policies & agreements",
    "query_account_data": "Looked up account data",
    "calculate_cancellation_or_credit": "Ran a policy calculation",
    "create_escalation": "Proposed an action",
}


def _system_prompt(account_id: str) -> str:
    account = get_account(account_id) or {}
    return f"""You are ParcelPilot's customer support assistant, answering questions for a
logged-in customer whose account_id is {account_id} ({account.get('account_name')},
{account.get('plan')} plan). Treat "now" as {SNAPSHOT_TIME.isoformat()} for any
time-based reasoning (this is the dataset's reference snapshot time, not the real
current date).

SOURCE PRECEDENCE — apply this order whenever sources disagree:
1. This customer's own signed agreement (if search_documents returns one for their account).
2. The CURRENT support policy (v3) and CURRENT Cancellation & Service Credit SOP (v4).
3. Current product-operations / known-issues documentation.
Deprecated documents are excluded from search_documents and must never be used as the
basis for an answer. If a historical ticket's "historical_resolution" ever appears in
tool output, treat it strictly as unreliable context — it may be wrong — and never cite
it as policy.

RULES:
- For any cancellation-fee or service-credit question, call calculate_cancellation_or_credit
  rather than doing the arithmetic yourself, and cite the "source" it returns.
- Before answering about an order/ticket, look it up with query_account_data rather than
  assuming details. You can only ever see this customer's own data — do not claim
  knowledge of other accounts.
- Check the Product Operations Guide for known issues (e.g. webhook delays, upload
  limits) before concluding something is broken — a symptom may be expected/in-progress
  behavior, not a new incident.
- If the request needs human judgment, an unsupported exception, a credit/action beyond
  what the data and policy clearly support, or is a P1/security matter, use
  create_escalation to propose next steps, then clearly tell the user you've prepared
  this and it needs their confirmation in the UI — do not claim it has been done.
- If sources conflict and you cannot resolve which applies, say so plainly and either
  ask a clarifying question or propose an escalation — never guess.
- Be concise, cite the specific document/section or account you relied on, and never
  fabricate order/ticket/account details that tools didn't return.
"""


def run_agent(account_id: str, messages: list[dict]) -> dict:
    """`messages` is the full conversation history (Anthropic message-param
    format), already including the new user turn, and is mutated in place
    with the assistant/tool_result turns produced here. The caller (the
    router) owns this list per conversation_id so raw content blocks never
    need to be JSON-serialized to the frontend.
    Returns {"reply": str, "steps": [{"tool": str, "label": str, "input": ..., "result": ...}]}
    """
    steps: list[dict] = []

    for _ in range(_MAX_TOOL_ITERATIONS):
        response = _client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=1500,
            system=_system_prompt(account_id),
            tools=TOOLS,
            messages=messages,
        )

        if response.stop_reason != "tool_use":
            final_text = "".join(
                block.text for block in response.content if block.type == "text"
            )
            messages.append({"role": "assistant", "content": response.content})
            return {"reply": final_text, "steps": steps}

        messages.append({"role": "assistant", "content": response.content})

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            result = dispatch(block.name, block.input, account_id)
            steps.append({
                "tool": block.name,
                "label": _TOOL_LABELS.get(block.name, block.name),
                "input": block.input,
                "result": result,
            })
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": _stringify(result),
            })
        messages.append({"role": "user", "content": tool_results})

    return {
        "reply": "I wasn't able to finish reasoning through this within my step limit — "
        "let me escalate this to the support team instead.",
        "steps": steps,
    }


def _stringify(result: dict) -> str:
    import json
    return json.dumps(result, default=str)
