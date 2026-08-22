"""The Gemini function-calling agent loop for the customer-facing chatbot."""
from __future__ import annotations

import json

from google import genai
from google.genai import types

from app.config import GEMINI_API_KEY, GEMINI_MODEL, SNAPSHOT_TIME
from app.data_store import get_account
from app.tools import TOOLS, dispatch

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    # Lazy singleton: google-genai validates the API key eagerly at
    # construction time, which would otherwise crash the whole app at
    # import time if GEMINI_API_KEY isn't set yet (e.g. while only
    # testing the non-chat endpoints locally).
    global _client
    if _client is None:
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


_TOOL = types.Tool(function_declarations=[
    types.FunctionDeclaration(name=t["name"], description=t["description"], parameters=t["parameters"])
    for t in TOOLS
])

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


def run_agent(account_id: str, messages: list, user_text: str) -> dict:
    """`messages` is the full conversation history as a list of
    google.genai.types.Content objects, mutated in place with the new user
    turn and every model/function turn produced here. The caller (the
    router) owns this list per conversation_id.
    Returns {"reply": str, "steps": [{"tool": str, "label": str, "input": ..., "result": ...}]}
    """
    messages.append(types.Content(role="user", parts=[types.Part.from_text(text=user_text)]))

    steps: list[dict] = []
    config = types.GenerateContentConfig(
        system_instruction=_system_prompt(account_id),
        tools=[_TOOL],
    )

    for _ in range(_MAX_TOOL_ITERATIONS):
        response = _get_client().models.generate_content(
            model=GEMINI_MODEL,
            contents=messages,
            config=config,
        )
        candidate = response.candidates[0]
        messages.append(candidate.content)

        function_calls = [p.function_call for p in candidate.content.parts if p.function_call is not None]
        if not function_calls:
            final_text = "".join(p.text or "" for p in candidate.content.parts if p.text is not None)
            return {"reply": final_text, "steps": steps}

        response_parts = []
        for fc in function_calls:
            tool_input = dict(fc.args or {})
            result = _jsonable(dispatch(fc.name, tool_input, account_id))
            steps.append({
                "tool": fc.name,
                "label": _TOOL_LABELS.get(fc.name, fc.name),
                "input": tool_input,
                "result": result,
            })
            response_parts.append(
                types.Part.from_function_response(name=fc.name, response={"result": result})
            )
        messages.append(types.Content(role="user", parts=response_parts))

    return {
        "reply": "I wasn't able to finish reasoning through this within my step limit — "
        "let me escalate this to the support team instead.",
        "steps": steps,
    }


def _jsonable(value: dict) -> dict:
    """Normalize a tool result (which may contain numpy/pandas scalar types)
    into plain JSON-safe primitives before handing it to the SDK's
    protobuf Struct encoder."""
    return json.loads(json.dumps(value, default=str))
