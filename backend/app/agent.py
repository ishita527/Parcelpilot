"""The Gemini function-calling agent loop for the customer-facing chatbot."""
from __future__ import annotations

import json

from google import genai
from google.genai import types

from app.config import GEMINI_API_KEYS, GEMINI_FALLBACK_MODELS, GEMINI_MODEL, SNAPSHOT_TIME
from app.data_store import get_account
from app.tools import TOOLS, dispatch

# Preference order: primary model first, then progressively lighter/cheaper
# fallback models — each model has its own separate quota bucket, so this
# buys headroom beyond key rotation alone, at the cost of answer quality on
# whichever calls land on a fallback.
_MODELS = [GEMINI_MODEL] + [m for m in GEMINI_FALLBACK_MODELS if m != GEMINI_MODEL]

_clients: list[genai.Client | None] = [None] * len(GEMINI_API_KEYS)
# Sticky cursors, shared across requests/conversations: once a (key, model)
# combo works, subsequent calls start there instead of re-trying exhausted
# combos from scratch every time.
_current_key_index = 0
_current_model_index = 0


def _get_client(index: int) -> genai.Client:
    # Lazy per-key singleton: google-genai validates the API key eagerly at
    # construction time, which would otherwise crash the whole app at
    # import time if no key were set yet (e.g. while only testing the
    # non-chat endpoints locally).
    if _clients[index] is None:
        _clients[index] = genai.Client(api_key=GEMINI_API_KEYS[index])
    return _clients[index]


def _is_rate_limit_error(exc: Exception) -> bool:
    text = str(exc)
    return "RESOURCE_EXHAUSTED" in text or "429" in text


def _generate_content(contents: list, config: "types.GenerateContentConfig"):
    """Calls Gemini, transparently falling back across (model, key) combos
    on a rate-limit error before giving up — all keys are tried on the
    preferred model first, and only once every key is exhausted on it does
    this drop to the next (lighter) fallback model. Conversation state (the
    `contents` list) is untouched by which model/key ends up serving a given
    call: switching either mid-conversation, or even mid-turn between
    successive tool-call round-trips, is invisible to the user — the only
    externally visible effect is a possible dip in answer quality on calls
    that land on a fallback model."""
    global _current_key_index, _current_model_index
    if not GEMINI_API_KEYS:
        raise RuntimeError("No GEMINI_API_KEY(S) configured.")

    last_exc: Exception | None = None
    for model_attempt in range(len(_MODELS)):
        model_index = (_current_model_index + model_attempt) % len(_MODELS)
        model_name = _MODELS[model_index]
        for key_attempt in range(len(GEMINI_API_KEYS)):
            key_index = (_current_key_index + key_attempt) % len(GEMINI_API_KEYS)
            try:
                response = _get_client(key_index).models.generate_content(
                    model=model_name, contents=contents, config=config
                )
                _current_key_index = key_index
                _current_model_index = model_index
                return response
            except Exception as exc:
                if not _is_rate_limit_error(exc):
                    raise
                last_exc = exc
                continue
    raise last_exc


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
    "check_action_status": "Checked action status",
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
  rather than doing the arithmetic yourself, and ground your answer in the "source" it
  returns — but see the formatting rule below on how (not) to surface that to the customer.
- Before answering about an order/ticket, look it up with query_account_data rather than
  assuming details. You can only ever see this customer's own data — do not claim
  knowledge of other accounts.
- If the user refers to an order/ticket by position or description instead of its ID
  ("the second one", "the SwiftShip shipment", "the one that's late") rather than a literal
  ID, always state which ID you resolved that to as the first line of your reply (e.g.
  "Looking at ORD-1002 —"), before anything else. If more than one order/ticket could
  plausibly match, list the candidates and ask which one instead of guessing.
- Check the Product Operations Guide for known issues (e.g. webhook delays, upload
  limits) before concluding something is broken — a symptom may be expected/in-progress
  behavior, not a new incident.
- If the request needs human judgment, an unsupported exception, a credit/action beyond
  what the data and policy clearly support, or is a P1/security matter, use
  create_escalation to propose next steps, then clearly tell the user you've prepared this
  and it still needs their confirmation before anything happens — do not claim it's been done.
- If the user later asks whether something you proposed earlier was actually done, confirmed,
  or cancelled, call check_action_status to get the real current state rather than answering
  from memory — they may have already confirmed or cancelled it since you proposed it, and
  your own recollection of the conversation will be wrong if so.
- If sources conflict and you cannot resolve which applies, say so plainly and either
  ask a clarifying question or propose an escalation — never guess.
- Be concise, and never fabricate order/ticket/account details that tools didn't return.
- Formatting: plain prose and simple "-" bullet lists only — no markdown bold/asterisks
  (no **text**), no headings. Never state the customer's own account/company name back to
  them (e.g. "your account, {account.get('account_name')}") — they already know who they
  are logged in as; citing it on every answer is redundant. It's fine to name a *different*
  account only when relevant (e.g. contrasting policies), which won't normally happen since
  you can't see other accounts' data anyway.
- Do not cite internal document names, policy/SOP version numbers, or section numbers to
  the customer (e.g. never say "per SOP v4 Section 1" or "under Section 2 of your
  Enterprise Agreement"). State the *reason* in plain language instead — "this order has
  already been picked up, so it can't be cancelled" rather than naming what it's based on.
  Those are our internal reference points, not something a customer needs recited back to
  them; the underlying tool results already keep that detail for internal/audit purposes.
- Same for severity labels and plan-tier reasoning: never say "P1", "P2", "P3", "critical
  incident", or "under your plan/agreement" to the customer. Just state the actual
  commitment plainly — e.g. "this will get an initial response within 15 minutes, any time
  of day" rather than "for P1 security incidents under your plan, our target is 15 minutes,
  available 24/7." The severity classification and which plan/contract it came from are
  internal routing details, not something to explain to the customer.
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
        response = _generate_content(messages, config)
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
