"""Voice AI Mixer demo server.

  /                    the demo UI (browser mic caller, dashboard view, trace view)
  /tool/reschedule     the custom function Bolna calls mid-call
  /bolna/webhook       Bolna's post-call webhook (transcript, cost, latency)
"""
import json
import os
import threading
import time
import uuid

from flask import Flask, jsonify, request, send_from_directory

from app import agent, promptstore, tools
from app.config import today
from app.llm import pick_model
from app.tracing import Tracer

app = Flask(__name__, static_folder="ui", static_url_path="/ui")
tracer = Tracer()
model = pick_model()
CALLS = {}
CALLS_LOCK = threading.Lock()


def get_call(call_id, mode, create=True):
    with CALLS_LOCK:
        call = CALLS.get(call_id)
        if call is None and create:
            call = agent.start_call(tracer, call_id, mode)
            CALLS[call_id] = call
        return call


def view(call):
    return call.public(trace_url=tracer.trace_url(call))


def deep_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from deep_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from deep_strings(v)


# ---------- UI and state ----------

@app.get("/")
def index():
    return send_from_directory("ui", "index.html")


@app.get("/api/state")
def state():
    return jsonify({
        "prompt": promptstore.describe(tracer),
        "langfuse": tracer.enabled,
        "model": model.name,
        "today": today().strftime("%A, %d %B %Y"),
    })


@app.get("/api/calls")
def calls():
    with CALLS_LOCK:
        items = sorted(CALLS.values(), key=lambda c: c.created, reverse=True)
    return jsonify([{"id": c.id, "mode": c.mode, "status": c.status,
                     "prompt": c.prompt_name, "created": c.created} for c in items])


@app.get("/api/call/<call_id>")
def call_detail(call_id):
    call = get_call(call_id, "browser", create=False)
    if call is None:
        return jsonify({"error": "unknown call"}), 404
    return jsonify(json.loads(json.dumps(view(call), default=str)))


@app.post("/api/prompt/promote")
def promote():
    to = (request.get_json(silent=True) or {}).get("to", "fixed")
    promptstore.promote(tracer, to)
    return jsonify(promptstore.describe(tracer))


# ---------- browser mic caller ----------

@app.post("/api/call/start")
def call_start():
    call = get_call(f"browser-{uuid.uuid4().hex[:8]}", "browser")
    return jsonify({"call_id": call.id, "prompt": {"name": call.prompt_name, "version": call.prompt_version}})


@app.post("/api/turn")
def turn():
    body = request.get_json(force=True)
    call = get_call(body["call_id"], "browser", create=False)
    if call is None:
        return jsonify({"error": "unknown call"}), 404
    reply = agent.run_turn(tracer, model, call, body["text"])
    return jsonify({"reply": reply, "call": json.loads(json.dumps(view(call), default=str))})


@app.post("/api/call/end")
def call_end():
    call = get_call((request.get_json(force=True))["call_id"], "browser", create=False)
    if call is None:
        return jsonify({"error": "unknown call"}), 404
    finish_call(call, {"status": "completed", "source": "browser"})
    return jsonify(json.loads(json.dumps(view(call), default=str)))


def finish_call(call, payload):
    """What Bolna's webhook does for a real call, also used by the browser caller."""
    with call.lock, tracer.call_context(call):
        call.status = "completed"
        call.finished = time.time()
        call.bolna = {k: payload.get(k) for k in
                      ("id", "status", "conversation_duration", "total_cost",
                       "cost_breakdown", "latency_data") if payload.get(k) is not None}
        text = payload.get("transcript") or "\n".join(
            f"{'assistant' if t['who'] == 'agent' else 'user'}: {t['text']}" for t in call.transcript)
        with tracer.span(call, "bolna call completed", as_type="span",
                         input={"status": payload.get("status", "completed")}) as span:
            span.update(output={"transcript": text},
                        metadata={k: v for k, v in call.bolna.items() if k != "id"} or None)
        tracer.score(call, "bolna_status_completed", 1, comment="what the dashboard shows")
    tracer.flush()


# ---------- Bolna: custom function and webhook ----------

def authorized():
    token = os.getenv("TOOL_TOKEN")
    if not token:
        return True
    return request.headers.get("Authorization", "") in (f"Bearer {token}", token)


@app.post("/tool/reschedule")
def tool_reschedule():
    if not authorized():
        return jsonify({"error": "unauthorized"}), 401
    body = request.get_json(force=True, silent=True) or {}
    call_id = str(body.get("call_sid") or body.get("call_id") or f"bolna-{uuid.uuid4().hex[:8]}")
    call = get_call(call_id, "bolna")
    if body.get("prompt_version") and call.mode == "bolna":
        call.prompt_name = {"1": "Original", "2": "Fixed"}.get(str(body["prompt_version"]), call.prompt_name)
        call.prompt_version = body["prompt_version"]
    with call.lock, tracer.call_context(call):
        with tracer.span(call, "bolna tool request", as_type="span", input=body):
            result = tools.reschedule(tracer, call, str(body.get("date_text", "")))
    return jsonify(result)


@app.post("/bolna/webhook")
def bolna_webhook():
    payload = request.get_json(force=True, silent=True) or {}
    status = payload.get("status")
    strings = set(deep_strings(payload))
    call = None
    with CALLS_LOCK:
        for cid, c in CALLS.items():
            if c.mode == "bolna" and cid in strings:
                call = c
        if call is None:  # fall back to the newest Bolna call that has no result yet
            pending = [c for c in CALLS.values() if c.mode == "bolna" and c.status != "completed"
                       and time.time() - c.created < 1800]
            call = max(pending, key=lambda c: c.created) if pending else None
    if call is None:
        call = get_call(str(payload.get("id") or f"bolna-{uuid.uuid4().hex[:8]}"), "bolna")
    if status == "completed":
        finish_call(call, payload)
    return jsonify({"ok": True})


@app.get("/healthz")
def healthz():
    return jsonify({"ok": True, "langfuse": tracer.enabled, "model": model.name})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8080")), threaded=True)
