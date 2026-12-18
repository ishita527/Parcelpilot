"""The Gemini function-calling agent loop for the customer-facing chatbot."""
from __future__ import annotations

import json
import logging
import re
import time

import httpx
from google import genai
from google.genai import types

from app.config import (
    CHAT_TOTAL_TIMEOUT,
    GEMINI_API_KEYS,
    GEMINI_CALL_TIMEOUT,
    GEMINI_FALLBACK_MODELS,
    GEMINI_MODEL,
    SNAPSHOT_TIME,
)
from app.data_store import get_account
from app.prompt_store import get_prompt_template
from app.tools import TOOLS, dispatch

logger = logging.getLogger("parcelpilot")


class AgentTimeout(Exception):
    """The whole chat turn ran past CHAT_TOTAL_TIMEOUT."""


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
        _clients[index] = genai.Client(
            api_key=GEMINI_API_KEYS[index],
            http_options=types.HttpOptions(timeout=int(GEMINI_CALL_TIMEOUT * 1000)),
        )
    return _clients[index]


def _is_rate_limit_error(exc: Exception) -> bool:
    text = str(exc)
    return "RESOURCE_EXHAUSTED" in text or "429" in text


def _is_timeout_error(exc: Exception) -> bool:
    """Gemini can report a slow call as its own 504 before our client gives up."""
    return isinstance(exc, httpx.TimeoutException) or getattr(exc, "code", None) == 504


def _should_try_next(exc: Exception) -> bool:
    """Rate limits, timeouts and overloaded models can all succeed on
    another key or model. Anything else is a real error."""
    return _is_rate_limit_error(exc) or _is_timeout_error(exc) or getattr(exc, "code", None) == 503


def _generate_content(contents: list, config: "types.GenerateContentConfig", deadline: float):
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
            if time.monotonic() >= deadline:
                raise AgentTimeout() from last_exc
            try:
                response = _get_client(key_index).models.generate_content(
                    model=model_name, contents=contents, config=config
                )
                _current_key_index = key_index
                _current_model_index = model_index
                return response
            except Exception as exc:
                if not _should_try_next(exc):
                    raise
                logger.warning(
                    "Gemini call failed on model=%s key #%d: %s", model_name, key_index + 1, type(exc).__name__
                )
                last_exc = exc
                if _is_timeout_error(exc):
                    # A slow model is slow on every key, so move on to the
                    # next model while there is still time left.
                    break
    raise last_exc


_TOOL = types.Tool(function_declarations=[
    types.FunctionDeclaration(name=t["name"], description=t["description"], parameters=t["parameters"])
    for t in TOOLS
])

_MAX_TOOL_ITERATIONS = 6

# Amounts written as "INR 300", "Rs. 300", "\u20b9300", "300 INR" or "300 rupees".
_MONEY_RE = re.compile(
    r"(?:\bINR|\bRs\.?|\u20b9)\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:INR\b|rupees\b)", re.IGNORECASE
)
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _to_number(text: str) -> float:
    return float(text.replace(",", ""))


def _has_unsupported_amount(reply: str, messages: list) -> bool:
    """True if the reply states a rupee amount that no tool result (or user
    message) in this conversation contains, i.e. the model made it up."""
    amounts = {_to_number(a or b) for a, b in _MONEY_RE.findall(reply)} - {0.0}
    if not amounts:
        return False
    known: set[float] = set()
    for content in messages:
        if content.role != "user":
            continue
        for part in content.parts or []:
            source = part.text or ""
            if part.function_response is not None:
                source = json.dumps(part.function_response.response, default=str)
            known.update(_to_number(n) for n in _NUMBER_RE.findall(source))
    return not amounts <= known

_TOOL_LABELS = {
    "search_documents": "Searched policies & agreements",
    "query_account_data": "Looked up account data",
    "calculate_cancellation_or_credit": "Ran a policy calculation",
    "create_escalation": "Proposed an action",
    "check_action_status": "Checked action status",
}


def _system_prompt(account_id: str) -> str:
    account = get_account(account_id) or {}
    # Read fresh every call (not cached at import) so an edit saved through
    # the Developer Resources UI takes effect on the very next message.
    return get_prompt_template().format(
        account_id=account_id,
        account_name=account.get("account_name"),
        plan=account.get("plan"),
        snapshot_time=SNAPSHOT_TIME.isoformat(),
    )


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

    calculator_config = config.model_copy(update={
        "tool_config": types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(
                mode="ANY", allowed_function_names=["calculate_cancellation_or_credit"]
            )
        )
    })
    force_calculator = False
    already_forced = False

    deadline = time.monotonic() + CHAT_TOTAL_TIMEOUT
    for _ in range(_MAX_TOOL_ITERATIONS):
        response = _generate_content(messages, calculator_config if force_calculator else config, deadline)
        force_calculator = False
        candidate = response.candidates[0]
        messages.append(candidate.content)

        function_calls = [p.function_call for p in candidate.content.parts if p.function_call is not None]
        if not function_calls:
            final_text = "".join(p.text or "" for p in candidate.content.parts if p.text is not None)
            if _has_unsupported_amount(final_text, messages):
                # Throw the draft away so the made-up number never reaches the
                # customer or the history, and make the model calculate it.
                messages.pop()
                logger.warning("Dropped a reply with an amount no tool returned")
                if not already_forced:
                    force_calculator = already_forced = True
                    continue
                final_text = (
                    "I couldn't confirm the exact amount for this, so I don't want to guess. "
                    "Would you like me to prepare a request for the support team to check it?"
                )
                messages.append(types.Content(role="model", parts=[types.Part.from_text(text=final_text)]))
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
