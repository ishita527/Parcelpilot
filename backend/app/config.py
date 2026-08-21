import os
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-5-20250929")

# Mock-session signing secret. Fine to be a plain env var for this assessment;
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
