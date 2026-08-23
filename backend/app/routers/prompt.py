from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import prompt_store
from app.auth import require_staff

router = APIRouter(prefix="/internal/prompt", tags=["internal"])


class PromptUpdate(BaseModel):
    prompt: str


@router.get("", dependencies=[Depends(require_staff)])
def get_prompt():
    return {"prompt": prompt_store.get_prompt_template()}


@router.put("", dependencies=[Depends(require_staff)])
def update_prompt(body: PromptUpdate):
    try:
        prompt_store.set_prompt_template(body.prompt)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"prompt": prompt_store.get_prompt_template()}
