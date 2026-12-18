import os
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")

# Lighter/cheaper models to fall back to (in order) once every API key has
# hit its rate limit on the primary model — a separate model has its own
# separate quota bucket, so this buys extra headroom beyond just key
# rotation, at the cost of answer quality on whichever calls land on it.
GEMINI_FALLBACK_MODELS = [
    m.strip()
    for m in os.environ.get("GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite").split(",")
    if m.strip()
]

# One or more Gemini API keys, comma-separated (GEMINI_API_KEYS), falling
# back to a single GEMINI_API_KEY for backwards compatibility. Multiple
# keys let the agent fall back to the next one when it hits a free-tier
# rate limit (see agent.py) instead of failing the whole conversation.
GEMINI_API_KEYS = [
    k.strip()
    for k in os.environ.get("GEMINI_API_KEYS", os.environ.get("GEMINI_API_KEY", "")).split(",")
    if k.strip()
]

# Time limits (seconds). The SDK has no default request timeout, so without
# these one stalled Gemini call would hang the chat request indefinitely.
# No new call starts after the total, and it stays below the frontend's 60s
# CHAT_TIMEOUT_MS even if the last call uses its full timeout.
GEMINI_CALL_TIMEOUT = float(os.environ.get("GEMINI_CALL_TIMEOUT", "15"))
CHAT_TOTAL_TIMEOUT = float(os.environ.get("CHAT_TOTAL_TIMEOUT", "40"))

# Mock-session signing secret. Fine to be a plain env var for this demo;
# a real deployment would use a proper secrets manager + short-lived tokens.
SESSION_SECRET = os.environ.get("SESSION_SECRET", "dev-secret-change-me")
STAFF_TOKEN = os.environ.get("STAFF_TOKEN", "internal-staff-demo-token")

IST = ZoneInfo("Asia/Kolkata")

# Dataset snapshot time from the workbook's README sheet. Treated as "now"
# for every time-based question so answers are reproducible regardless of
# the actual wall-clock date the app is run on.
SNAPSHOT_TIME = datetime(2026, 8, 16, 11, 0, tzinfo=IST)

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")

CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",")
