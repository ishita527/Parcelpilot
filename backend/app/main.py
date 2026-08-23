import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import CORS_ORIGINS
from app.routers import account, actions, auth, chat, insights, prompt

logger = logging.getLogger("parcelpilot")

app = FastAPI(title="ParcelPilot Support API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    # Logging-only safety net for routes that don't already catch their own
    # errors. NOTE: this does NOT fix missing CORS headers — Starlette wires
    # bare-Exception handlers into ServerErrorMiddleware, which sits OUTSIDE
    # CORSMiddleware, so a response built here still won't carry CORS
    # headers, and the browser will report it as a CORS failure instead of
    # showing this error. Routes that call out to anything that can fail
    # (e.g. chat.py calling the Gemini API) must catch their own exceptions
    # and re-raise as HTTPException instead of relying on this handler.
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"error": "Internal server error."})


app.include_router(auth.router)
app.include_router(account.router)
app.include_router(chat.router)
app.include_router(actions.router)
app.include_router(insights.router)
app.include_router(prompt.router)


@app.get("/health")
def health():
    return {"status": "ok"}
