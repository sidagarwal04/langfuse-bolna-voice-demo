"""Two date resolvers.

buggy_parse    is the tool's resolver. It understands ISO dates, "today" and
               "tomorrow". Anything else silently falls back to tomorrow.
reference_resolve is the ground truth used to score the booking.
"""
import datetime as dt
import re

WEEKDAYS = {
    "monday": 0, "somvar": 0, "tuesday": 1, "mangalvar": 1, "wednesday": 2,
    "budhvar": 2, "thursday": 3, "guruvar": 3, "friday": 4, "shukravar": 4,
    "saturday": 5, "shanivar": 5, "sunday": 6, "ravivar": 6,
}
TOMORROW = {"tomorrow", "kal", "nale", "naale"}
AFTER_TOMORROW = {"day after tomorrow", "parso", "parson", "parsoon"}
TODAY = {"today", "aaj", "indu"}
AMBIGUOUS = {"kal", "parso", "parson", "parsoon"}


NATIVE = {  # Hindi and Kannada script, as a speech engine returns it, mapped to the words above
    "परसों": "parso", "परसो": "parso", "कल": "kal", "आज": "aaj",
    "सोमवार": "somvar", "मंगलवार": "mangalvar", "बुधवार": "budhvar", "गुरुवार": "guruvar",
    "शुक्रवार": "shukravar", "शनिवार": "shanivar", "रविवार": "ravivar",
    "ನಾಳೆ": "nale", "ಇಂದು": "indu",
    "ಸೋಮವಾರ": "somvar", "ಮಂಗಳವಾರ": "mangalvar", "ಬುಧವಾರ": "budhvar", "ಗುರುವಾರ": "guruvar",
    "ಶುಕ್ರವಾರ": "shukravar", "ಶನಿವಾರ": "shanivar", "ಭಾನುವಾರ": "ravivar",
}


def _norm(text):
    t = text or ""
    for native, latin in sorted(NATIVE.items(), key=lambda kv: -len(kv[0])):
        t = t.replace(native, f" {latin} ")
    return t


def parse_iso(text: str):
    try:
        return dt.date.fromisoformat(text.strip())
    except ValueError:
        return None


def buggy_parse(text: str, today: dt.date):
    t = (text or "").strip().lower()
    iso = parse_iso(t)
    if iso:
        return iso, "iso"
    if t == "today":
        return today, "keyword"
    if t == "tomorrow":
        return today + dt.timedelta(days=1), "keyword"
    return today + dt.timedelta(days=1), "fallback"


def is_ambiguous(text: str) -> bool:
    words = set(re.findall(r"[a-z]+", _norm(text).lower()))
    return bool(words & AMBIGUOUS)


def reference_resolve(text: str, today: dt.date):
    t = _norm(text).strip().lower()
    iso = parse_iso(t)
    if iso:
        return iso
    if any(p in t for p in AFTER_TOMORROW):
        return today + dt.timedelta(days=2)
    words = set(re.findall(r"[a-z]+", t))
    if words & TOMORROW:
        return today + dt.timedelta(days=1)
    if words & TODAY:
        return today
    for name, idx in WEEKDAYS.items():
        if name in words:
            delta = (idx - today.weekday()) % 7 or 7
            return today + dt.timedelta(days=delta)
    return None


def pretty(d: dt.date) -> str:
    return d.strftime("%A, %d %B").replace(" 0", " ")
