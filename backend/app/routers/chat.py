import threading
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.agent import run_agent
from app.auth import get_current_account_id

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
        convo["messages"].append({"role": "user", "content": body.message})

        result = run_agent(account_id, convo["messages"])

    return {
        "conversation_id": conversation_id,
        "reply": result["reply"],
        "steps": [
            {"tool": s["tool"], "label": s["label"], "input": s["input"], "result": s["result"]}
            for s in result["steps"]
        ],
    }
