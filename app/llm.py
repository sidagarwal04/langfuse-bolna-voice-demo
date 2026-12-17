"""Two interchangeable models for the browser-mic caller.

OpenAIModel is the real thing. SimulatedModel is a small rule-based stand-in so
the demo still runs on a laptop with no keys. The UI labels which one is live.
"""
import json
import os
import re

from .config import MODEL, today
from .dates import NATIVE, is_ambiguous, reference_resolve
from .i18n import pretty_date, say

TOOLS = [{
    "type": "function",
    "function": {
        "name": "reschedule_appointment",
        "description": "Move the caller's appointment to a new date.",
        "parameters": {
            "type": "object",
            "properties": {"date_text": {"type": "string",
                                         "description": "The new date for the appointment."}},
            "required": ["date_text"],
        },
    },
}]

YES = re.compile(r"(\b(yes|yeah|yep|ok|okay|sure|haan|haanji|ha|houdu|sari|confirm)\b|हाँ|हां|हा|जी|ಹೌದು|ಸರಿ)", re.I)
PHRASE = re.compile(r"(?:\bto|\bfor|\bon)\s+(.+?)[\s\.\?!]*$", re.I)


class OpenAIModel:
    """Any OpenAI-compatible chat endpoint. Defaults to OpenAI. To use an open model such as
    Gemma, set LLM_BASE_URL, LLM_API_KEY and LLM_MODEL (they win over the OPENAI_* names)."""

    def __init__(self):
        from openai import OpenAI
        self.name = os.getenv("LLM_MODEL") or MODEL
        self.client = OpenAI(api_key=os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY"),
                             base_url=os.getenv("LLM_BASE_URL") or None)

    def chat(self, messages):
        r = self.client.chat.completions.create(model=self.name, messages=messages, tools=TOOLS,
                                                temperature=0.2, max_tokens=150)
        m = r.choices[0].message
        calls = [{"id": c.id, "name": c.function.name, "args": json.loads(c.function.arguments or "{}")}
                 for c in (m.tool_calls or [])]
        usage = {"input": r.usage.prompt_tokens, "output": r.usage.completion_tokens} if r.usage else None
        return {"content": m.content or "", "tool_calls": calls, "usage": usage}


INTENT = re.compile(r"appointment|re-?schedul|move|change|book|shift|postpone|अपॉइ|बदल|आगे|टाल|बुक|शिफ्ट|ಅಪಾಯಿಂಟ್|ಬದಲಾ|ಮುಂದೂ|ಬುಕ್", re.I)


class SimulatedModel:
    """Follows whichever rules are in the system prompt, the way a model would."""
    name = "simulated"

    def chat(self, messages):
        system = messages[0]["content"]
        self.lang = (re.search(r"CALLER_LANGUAGE: (\w\w)", system) or [None, "en"])[1]
        fixed = "YYYY-MM-DD" in system
        last = messages[-1]
        if last["role"] == "tool":
            return self._after_tool(messages, fixed)
        user = last["content"]
        phrase = self._phrase(user)
        if fixed:
            return self._fixed_turn(messages, user, phrase)
        if reference_resolve(phrase, today()) is None and not is_ambiguous(phrase):
            return self._ask(user)
        return self._call(phrase)

    def _ask(self, user):
        """No day in what the caller said: ask for one, or introduce Maya if they have not said why they called."""
        key = "which_day" if INTENT.search(user) else "intro"
        return {"content": say(self.lang, key), "tool_calls": [], "usage": None}

    @staticmethod
    def _phrase(text):
        for word in sorted(NATIVE, key=len, reverse=True):  # Hindi or Kannada day word in the sentence
            if word in text:
                return word
        m = PHRASE.search(text.strip())
        return (m.group(1) if m else text).strip()

    @staticmethod
    def _call(date_text):
        return {"content": "", "usage": None,
                "tool_calls": [{"id": "call_sim", "name": "reschedule_appointment",
                                "args": {"date_text": date_text}}]}

    def _fixed_turn(self, messages, user, phrase):
        if YES.search(user) and len(user.split()) <= 4:
            earlier = [m["content"] for m in messages[1:-1] if m["role"] == "user"]
            for text in reversed(earlier):
                d = reference_resolve(self._phrase(text), today())
                if d:
                    return self._call(d.isoformat())
        if is_ambiguous(phrase):
            return {"content": say(self.lang, "check", phrase=phrase),
                    "tool_calls": [], "usage": None}
        d = reference_resolve(phrase, today())
        if d is None:
            return self._ask(user)
        return {"content": say(self.lang, "shall", date=pretty_date(d, self.lang)),
                "tool_calls": [], "usage": None}

    def _after_tool(self, messages, fixed):
        users = [m["content"] for m in messages if m["role"] == "user"]
        if fixed:
            for text in reversed(users):
                d = reference_resolve(self._phrase(text), today())
                if d:
                    return {"content": say(self.lang, "done", date=pretty_date(d, self.lang)),
                            "tool_calls": [], "usage": None}
        phrase = self._phrase(users[-1])
        return {"content": say(self.lang, "done", date=phrase),
                "tool_calls": [], "usage": None}


class ResilientModel:
    """Wraps the live model. If it fails (expired key, rate limit, network), the call keeps going
    on the simulated model and says so, instead of dying with a 500 in the middle of a demo."""

    def __init__(self, live):
        self.live, self.fallback, self.error = live, SimulatedModel(), None

    @property
    def name(self):
        return "simulated (live model failed)" if self.error else self.live.name

    def chat(self, messages):
        if self.error is None:
            try:
                return self.live.chat(messages)
            except Exception as exc:  # noqa: BLE001
                self.error = f"{type(exc).__name__}: {str(exc)[:200]}"
        return self.fallback.chat(messages)


def pick_model():
    if (os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")) and os.getenv("DEMO_FAKE_LLM") != "1":
        return ResilientModel(OpenAIModel())
    return SimulatedModel()
