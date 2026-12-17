"""Tracing layer.

Every span is recorded twice: once in Langfuse (when keys are set) and once in
a plain in-memory tree that the demo UI draws. The UI therefore works with no
keys, and the two views always agree.
"""
import hashlib
import itertools
import os
import threading
import time
from contextlib import contextmanager, nullcontext

_ids = itertools.count(1)


class Call:
    def __init__(self, call_id, mode, tracer, prompt_name="Original", prompt_version=None):
        self.id = call_id
        self.mode = mode  # "browser" or "bolna"
        self.trace_id = tracer.trace_id(call_id)
        self.prompt_name = prompt_name
        self.prompt_version = prompt_version
        self.prompt_client = None
        self.history = []
        self.transcript = []  # [{"who": "caller"|"agent", "text": str}]
        self.roots = []
        self.stack = []
        self.scores = []
        self.bookings = []
        self.status = "in-progress"
        self.created = time.time()
        self.finished = None
        self.bolna = {}
        self.record = True  # False = this call is not sent to Langfuse (the "not connected" demo)
        self.lock = threading.RLock()

    def errors(self):
        def walk(nodes):
            for n in nodes:
                yield n
                yield from walk(n["children"])
        return sum(1 for n in walk(self.roots) if n["level"] == "ERROR")

    def public(self, trace_url=None):
        return {
            "id": self.id, "mode": self.mode, "status": self.status,
            "prompt": {"name": self.prompt_name, "version": self.prompt_version},
            "errors": self.errors(),
            "duration": int((self.finished or time.time()) - self.created),
            "transcript": self.transcript, "bookings": self.bookings,
            "scores": self.scores, "trace": self.roots, "trace_url": trace_url,
            "trace_id": self.trace_id, "bolna": self.bolna, "blind": not self.record,
        }


class Handle:
    def __init__(self, ev, obs):
        self.ev, self.obs = ev, obs

    def update(self, **kw):
        for key, field in (("output", "output"), ("level", "level"),
                           ("status_message", "status"), ("metadata", "metadata"),
                           ("usage_details", "usage")):
            if key in kw and kw[key] is not None:
                self.ev[field] = kw[key]
        if self.obs is not None:
            self.obs.update(**kw)


class Tracer:
    def __init__(self):
        self.lf = None
        have_keys = os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")
        if have_keys and os.getenv("DEMO_NO_LANGFUSE") != "1":
            from langfuse import get_client
            self.lf = get_client()

    @property
    def enabled(self):
        return self.lf is not None

    @staticmethod
    def trace_id(seed: str) -> str:
        try:
            from langfuse import Langfuse
            return Langfuse.create_trace_id(seed=seed)
        except Exception:
            return hashlib.sha256(seed.encode()).hexdigest()[:32]

    def trace_url(self, call):
        if not self.lf or not call.record:
            return None
        try:
            return self.lf.get_trace_url(trace_id=call.trace_id)
        except Exception:
            return None

    @contextmanager
    def call_context(self, call):
        if not self.lf or not call.record:
            yield
            return
        from langfuse import propagate_attributes
        with propagate_attributes(
            session_id=call.id,
            trace_name="voice-call",
            tags=[call.mode, f"prompt-{call.prompt_name.lower()}"],
            metadata={"prompt_name": str(call.prompt_name),
                      "prompt_version": str(call.prompt_version),
                      "channel": call.mode},
        ):
            yield

    @contextmanager
    def span(self, call, name, as_type="span", **kw):
        ev = {"id": next(_ids), "name": name, "type": as_type,
              "input": kw.get("input"), "output": None, "level": "DEFAULT",
              "status": None, "metadata": kw.get("metadata"), "model": kw.get("model"),
              "usage": None, "children": [], "t0": time.time(), "ms": None}
        is_root = not call.stack
        (call.stack[-1]["children"] if call.stack else call.roots).append(ev)
        call.stack.append(ev)
        cm = nullcontext(None)
        if self.lf and call.record:
            extra = {"trace_context": {"trace_id": call.trace_id}} if is_root else {}
            cm = self.lf.start_as_current_observation(name=name, as_type=as_type, **extra, **kw)
        try:
            with cm as obs:
                handle = Handle(ev, obs)
                try:
                    yield handle
                except Exception as exc:
                    ev["level"], ev["status"] = "ERROR", str(exc)
                    if obs is not None:
                        obs.update(level="ERROR", status_message=str(exc))
                    raise
        finally:
            ev["ms"] = int((time.time() - ev["t0"]) * 1000)
            call.stack.pop()

    def score(self, call, name, value, comment=""):
        call.scores.append({"name": name, "value": value, "comment": comment})
        if self.lf and call.record:
            self.lf.create_score(trace_id=call.trace_id, name=name, value=float(value),
                                 data_type="NUMERIC", comment=comment or None)

    def flush(self):
        if self.lf:
            self.lf.flush()
