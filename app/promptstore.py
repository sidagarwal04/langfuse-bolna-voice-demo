"""Reads the active prompt from Langfuse (label "production") or, with no
Langfuse keys, from a local switch. Flipping the label changes the next call.
"""
import datetime as dt
import os

from . import i18n
from .config import PROMPT_NAME, now
from .prompts import FIXED, ORIGINAL

_local = {"active": "Original"}
LOCAL_VERSIONS = {"Original": 1, "Fixed": 2}
DAY = "({{weekday}})."


def _compile(template: str) -> str:
    """Fills in the date, and adds the current time so the agent knows what has already passed today.
    The time goes next to the date line, outside the prompt text kept in Langfuse."""
    t = now()
    days = [t.date() + dt.timedelta(days=i) for i in range(1, 9)]
    # Day names spelled out, so the model need not work out weekdays itself (it gets them wrong).
    # No YYYY-MM-DD here: the Original prompt must still be free to pass the caller's words.
    say = lambda d: f"{d.strftime('%A')} {d.day} {d.strftime('%B')} ({i18n.WEEKDAY['hi'][d.weekday()]})"
    calendar = ", ".join(say(d) for d in days)
    clock = (f"The time now is {t.strftime('%I:%M %p').lstrip('0')} {t.tzname()}. Tomorrow is {say(days[0])}; "
             f"the day after tomorrow is {say(days[1])}. The next days are: {calendar}. "
             f"Always take weekdays from this list.")
    text = template + "\n" + clock if DAY not in template else template.replace(DAY, f"{DAY} {clock}", 1)
    return (text.replace("{{today}}", t.date().isoformat())
            .replace("{{weekday}}", t.strftime("%A")))


def _name_from_labels(labels, version):
    labels = labels or []
    if "fixed" in labels:
        return "Fixed"
    if "original" in labels:
        return "Original"
    return "Fixed" if version == 2 else "Original"


def active(tracer):
    """Returns (compiled_text, name, version, prompt_client_or_None)."""
    if tracer.enabled:
        try:
            p = tracer.lf.get_prompt(PROMPT_NAME, label="production", cache_ttl_seconds=0,
                                     fallback=ORIGINAL)
            if not getattr(p, "is_fallback", False):
                name = _name_from_labels(getattr(p, "labels", []), p.version)
                return _compile(p.prompt), name, p.version, p
        except Exception as exc:  # network or auth problems must not kill a call
            print(f"[promptstore] Langfuse prompt fetch failed, using local copy: {exc}")
    name = _local["active"]
    text = FIXED if name == "Fixed" else ORIGINAL
    return _compile(text), name, LOCAL_VERSIONS[name], None


def prompt_exists(lf, version):
    """True if this prompt version is already in Langfuse. A missing prompt is
    a 404 that some SDK versions raise even when a fallback is passed."""
    try:
        lf.get_prompt(PROMPT_NAME, version=version, cache_ttl_seconds=0)
        return True
    except Exception as exc:
        name = type(exc).__name__
        if "NotFound" in name or "404" in str(exc) or "not found" in str(exc).lower():
            return False
        raise


def promote(tracer, to: str):
    to = "Fixed" if to.lower() == "fixed" else "Original"
    if tracer.enabled:
        version = LOCAL_VERSIONS[to]
        tracer.lf.update_prompt(name=PROMPT_NAME, version=version, new_labels=["production"])
    _local["active"] = to
    return to


def describe(tracer):
    text, name, version, _ = active(tracer)
    return {"name": name, "version": version, "text": text}


def preview(tracer, to: str):
    """The prompt a promote would activate, with the lines that differ from the active one."""
    to = "Fixed" if to.lower() == "fixed" else "Original"
    text = _compile(FIXED if to == "Fixed" else ORIGINAL)
    if tracer.enabled:
        try:
            text = _compile(tracer.lf.get_prompt(PROMPT_NAME, version=LOCAL_VERSIONS[to], cache_ttl_seconds=0).prompt)
        except Exception:
            pass  # not in Langfuse yet: the local copy is what setup would push
    now = describe(tracer)
    current = {ln.strip() for ln in now["text"].splitlines()}
    lines = [{"text": ln, "new": bool(ln.strip()) and ln.strip() not in current} for ln in text.splitlines()]
    return {"name": to, "version": LOCAL_VERSIONS[to], "text": text, "lines": lines,
            "active": now["name"]}
