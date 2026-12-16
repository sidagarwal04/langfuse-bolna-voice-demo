import datetime as dt
import os

from dotenv import load_dotenv

load_dotenv()

PROMPT_NAME = "voice-rescheduler"
MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")


def today() -> dt.date:
    """DEMO_TODAY (YYYY-MM-DD) pins the date for rehearsals and tests."""
    pinned = os.getenv("DEMO_TODAY")
    return dt.date.fromisoformat(pinned) if pinned else dt.date.today()
