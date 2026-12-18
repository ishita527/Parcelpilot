import logging
import threading
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.agent import AgentTimeout, _is_timeout_error, run_agent
from app.auth import get_current_account_id

logger = logging.getLogger("parcelpilot")

router = APIRouter(prefix="/chat", tags=["chat"])

# Guards the dict only. The agent runs under a per-conversation lock, so one
# slow conversation can't block everyone else's.
_lock = threading.Lock()
# conversation_id -> {"account_id": str, "messages": list, "lock": Lock}
_conversations: dict[str, dict] = {}


class ChatRequest(BaseModel):
    message: str
    conversation_id: str | None = None


@router.post("")
def chat(body: ChatRequest, account_id: str = Depends(get_current_account_id)):
    conversation_id = body.conversation_id or str(uuid.uuid4())
    with _lock:
        convo = _conversations.setdefault(
            conversation_id, {"account_id": account_id, "messages": [], "lock": threading.Lock()}
        )
    if convo["account_id"] != account_id:
        raise HTTPException(403, "Conversation belongs to a different account.")
    if not convo["lock"].acquire(blocking=False):
        raise HTTPException(409, "Still working on your previous message. Please wait a moment.")
    try:
        messages = convo["messages"]
        history_length = len(messages)
        try:
            result = run_agent(account_id, messages, body.message)
        except Exception as exc:
            # Drop the half-finished turn so a retry starts from clean history.
            del messages[history_length:]
            # Raise as an HTTPException so the response goes through
            # CORSMiddleware. A bare exception would lose its CORS headers.
            logger.exception("Agent call failed")
            if isinstance(exc, AgentTimeout) or _is_timeout_error(exc):
                raise HTTPException(504, "The assistant took too long to answer. Please try again.") from exc
            if "RESOURCE_EXHAUSTED" in str(exc) or "429" in str(exc):
                raise HTTPException(
                    503,
                    "The assistant is temporarily rate-limited (Gemini free-tier quota). Please wait "
                    "a bit and try again.",
                ) from exc
            raise HTTPException(502, "The assistant hit an unexpected error. Please try again.") from exc
    finally:
        convo["lock"].release()

    return {
        "conversation_id": conversation_id,
        "reply": result["reply"],
        "steps": [
            {"tool": s["tool"], "label": s["label"], "input": s["input"], "result": s["result"]}
            for s in result["steps"]
        ],
    }
