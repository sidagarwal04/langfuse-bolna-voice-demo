"""Reads the active prompt from Langfuse (label "production") or, with no
Langfuse keys, from a local switch. Flipping the label changes the next call.
"""
import os

from .config import PROMPT_NAME, today
from .prompts import FIXED, ORIGINAL

_local = {"active": "Original"}
LOCAL_VERSIONS = {"Original": 1, "Fixed": 2}


def _compile(template: str) -> str:
    d = today()
    return (template.replace("{{today}}", d.isoformat())
            .replace("{{weekday}}", d.strftime("%A")))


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
