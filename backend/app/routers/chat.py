import logging
import threading
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.agent import run_agent
from app.auth import get_current_account_id

logger = logging.getLogger("parcelpilot")

router = APIRouter(prefix="/chat", tags=["chat"])

_lock = threading.Lock()
# conversation_id -> {"account_id": str, "messages": list}
_conversations: dict[str, dict] = {}


class ChatRequest(BaseModel):
    message: str
    conversation_id: str | None = None


@router.post("")
def chat(body: ChatRequest, account_id: str = Depends(get_current_account_id)):
    with _lock:
        conversation_id = body.conversation_id or str(uuid.uuid4())
        convo = _conversations.setdefault(conversation_id, {"account_id": account_id, "messages": []})
        if convo["account_id"] != account_id:
            raise HTTPException(403, "Conversation belongs to a different account.")
        try:
            result = run_agent(account_id, convo["messages"], body.message)
        except Exception as exc:
            # Raise as an HTTPException (not a bare exception) so this response
            # flows through FastAPI's normal exception-handling middleware —
            # which sits INSIDE CORSMiddleware — instead of Starlette's
            # ServerErrorMiddleware, which sits outside it and would otherwise
            # silently drop CORS headers and surface as a confusing "CORS
            # error" in the browser instead of the real cause.
            logger.exception("Agent call failed")
            if "RESOURCE_EXHAUSTED" in str(exc) or "429" in str(exc):
                raise HTTPException(
                    503,
                    "The assistant is temporarily rate-limited (Gemini free-tier quota). Please wait "
                    "a bit and try again.",
                ) from exc
            raise HTTPException(502, "The assistant hit an unexpected error. Please try again.") from exc

    return {
        "conversation_id": conversation_id,
        "reply": result["reply"],
        "steps": [
            {"tool": s["tool"], "label": s["label"], "input": s["input"], "result": s["result"]}
            for s in result["steps"]
        ],
    }
