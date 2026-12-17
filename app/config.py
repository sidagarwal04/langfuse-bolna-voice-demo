import datetime as dt
import os

from dotenv import load_dotenv

load_dotenv()

PROMPT_NAME = "voice-rescheduler"
MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")


def now() -> dt.datetime:
    """The clinic's current time (India unless DEMO_TZ says otherwise). DEMO_TODAY (YYYY-MM-DD) pins
    the date for rehearsals and tests; the time of day stays real."""
    from zoneinfo import ZoneInfo
    t = dt.datetime.now(ZoneInfo(os.getenv("DEMO_TZ") or "Asia/Kolkata"))
    pinned = os.getenv("DEMO_TODAY")
    return t.replace(**dict(zip(("year", "month", "day"), map(int, pinned.split("-"))))) if pinned else t


def today() -> dt.date:
    return now().date()
