from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import CORS_ORIGINS
from app.routers import actions, auth, chat, insights

app = FastAPI(title="ParcelPilot Support API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(actions.router)
app.include_router(insights.router)


@app.get("/health")
def health():
    return {"status": "ok"}
