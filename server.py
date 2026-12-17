"""Voice agent demo server: Bolna + Langfuse.

  /                    the demo UI (browser mic caller, dashboard view, trace view)
  /tool/reschedule     the custom function Bolna calls mid-call
  /bolna/webhook       Bolna's post-call webhook (transcript, cost, latency)
"""
import hashlib
import hmac
import json
import os
import threading
import time
import uuid

import requests
from flask import Flask, jsonify, request, send_from_directory

from app import agent, bolna, i18n, envfile, promptstore, setup_ops, tools, tunnel
from app.config import today
from app.llm import pick_model
from app.tracing import Tracer

app = Flask(__name__, static_folder="ui", static_url_path="/ui")
tracer = Tracer()
model = pick_model()
CALLS = {}
CALLS_LOCK = threading.Lock()
EVENTS = []  # the last things Bolna sent us, newest last: ("tool"|"webhook", time, note)
WEB = {}  # the last web call minted from the demo page: when, and whether Langfuse was switched on for it


def get_call(call_id, mode, create=True):
    with CALLS_LOCK:
        call = CALLS.get(call_id)
        if call is None and create:
            call = agent.start_call(tracer, call_id, mode)
            if mode == "bolna" and WEB.get("t") and not WEB.get("used") and time.time() - WEB["t"] < 1800:
                call.record = WEB["record"]  # the first Bolna call after a web call started from the demo page
                WEB["used"] = True
            CALLS[call_id] = call
        return call


def note_event(kind, note=""):
    EVENTS.append({"kind": kind, "t": time.time(), "note": note})
    del EVENTS[:-20]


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


@app.get("/setup")
def setup_page():
    return send_from_directory("ui", "setup.html")


@app.get("/api/state")
def state():
    return jsonify({
        "prompt": promptstore.describe(tracer),
        "langfuse": tracer.enabled,
        "model": model.name,
        "stt": have("SARVAM_API_KEY"),
        "web": have("BOLNA_API_KEY") and have("BOLNA_AGENT_ID"),
        "today": today().strftime("%A, %d %B %Y"),
    })


SARVAM_STT = "https://api.sarvam.ai/speech-to-text"


@app.post("/api/stt")
def stt():
    """Browser audio to text, with the language detected. Sarvam covers Kannada, Hindi and English."""
    if not have("SARVAM_API_KEY"):
        return jsonify({"error": "No Sarvam key saved (setup page, step 1)."}), 400
    f = request.files.get("audio")
    if not f:
        return jsonify({"error": "No audio received."}), 400
    try:
        r = requests.post(SARVAM_STT, headers={"api-subscription-key": os.environ["SARVAM_API_KEY"]},
                          files={"file": ("speech.wav", f.read(), "audio/wav")},
                          data={"model": os.getenv("SARVAM_STT_MODEL", "saarika:v2.5"), "language_code": "unknown"},
                          timeout=30)
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach Sarvam: {type(exc).__name__}"}), 502
    if r.status_code >= 300:
        return jsonify({"error": f"Sarvam said {r.status_code}: {r.text[:200]}"}), 502
    j = r.json()
    return jsonify({"transcript": (j.get("transcript") or "").strip(), "language_code": j.get("language_code")})


WEBCALL_SDK = os.getenv("BOLNA_WEBCALL_SDK") or "https://cdn.jsdelivr.net/npm/@bolna/web-call@3.2.0/dist/bolna-web-call.min.js"
WEB_LANGS = {"en", "hi", "kn"}


def web_ready():
    return have("BOLNA_API_KEY") and have("BOLNA_AGENT_ID")


@app.get("/api/web/info")
def web_info():
    """What the Bolna agent is set to right now, read from the dashboard (brain, voice, ears)."""
    if not web_ready():
        return jsonify({"ready": False}), 200
    agent_json = bolna.get_agent(os.getenv("BOLNA_AGENT_ID"))
    found = bolna.dashboard_settings(agent_json)
    return jsonify({"ready": True, "sdk": WEBCALL_SDK,
                    "settings": bolna.summarize(found) if found else None,
                    "address": address_check(agent_json)})


def address_check(agent_json):
    """Can Bolna reach this server? The agent's saved tool and webhook address must be today's tunnel address."""
    url = tunnel.public_url()
    if not url:
        st = tunnel.status()
        if st.get("state") == "starting":
            why = f" ({st['note']})" if st.get("note") else ""
            return {"ok": False, "problem": "starting", "detail": f"The tunnel is still starting{why}. This page will check again in a few seconds."}
        if os.getenv("DEMO_NO_TUNNEL") == "1":
            return {"ok": False, "problem": "no_tunnel", "detail": "The tunnel is switched off (DEMO_NO_TUNNEL). Remove it, or set PUBLIC_URL in .env."}
        return {"ok": False, "problem": "no_tunnel",
                "detail": st.get("error") or "No tunnel is running. Restart the server with cloudflared installed, or set PUBLIC_URL in .env."}
    pointed = bolna.agent_addresses(agent_json) if agent_json else None
    stale = [u for u in (pointed or []) if u != url]
    recent = [{"kind": e["kind"], "ago": int(time.time() - e["t"]), "note": e["note"]} for e in EVENTS[-3:]]
    why = ""
    try:
        reach = requests.get(url + "/healthz", timeout=6).status_code == 200
    except requests.RequestException as exc:
        reach = False
        why = "its name did not resolve yet" if any(w in str(exc).lower() for w in ("resolve", "nodename", "name or service")) else type(exc).__name__
    if stale:
        return {"ok": False, "problem": "stale", "detail": "The agent still points at an old address, so Bolna cannot call the tool or send the report.", "current": url, "old": stale, "recent": recent}
    if not reach:
        return {"ok": False, "problem": "unreachable", "recent": recent, "current": url,
                "detail": f"This computer could not open the public address ({why}). A new tunnel can take up to a minute to resolve here, and Bolna may reach it anyway: what counts is the last line below after a call."}
    return {"ok": True, "current": url, "recent": recent}


@app.post("/api/web/repoint")
def web_repoint():
    url = tunnel.public_url()
    if not (web_ready() and url):
        return jsonify({"error": "Needs the Bolna agent and a public address."}), 400
    os.environ["BOLNA_AGENT_REV"] = ""
    ok = ensure_pointed()
    return jsonify({"ok": ok}), (200 if ok else 502)


@app.post("/api/web/session")
def web_session():
    """Mints a short-lived session for the browser SDK. Your Bolna key never reaches the page."""
    if not web_ready():
        return jsonify({"error": "Create the Bolna agent first (setup page)."}), 400
    ud = (request.get_json(silent=True) or {}).get("user_data") or {}
    tunnel.verify()  # a tunnel can die quietly; if it did, a new one starts now and we wait for it below
    deadline = time.time() + 75  # the tunnel's DNS wait plus a fallback tunnel, if it comes to that
    while not tunnel.public_url() and tunnel.status().get("state") == "starting" and time.time() < deadline:
        time.sleep(1)
    if not tunnel.public_url() and tunnel.status().get("state") == "starting":
        return jsonify({"error": "The public address is not live yet, so Maya could not book anything. Try again in a minute."}), 503
    ensure_pointed()  # fixes itself if the tunnel address changed since the agent was made
    text, name, version, _ = promptstore.active(tracer)
    body = {"agent_id": os.getenv("BOLNA_AGENT_ID"),
            "user_data": {"rules": text, "prompt_version": str(version)}}
    if ud.get("lang") in WEB_LANGS:
        body["agent_data"] = {"language": ud["lang"]}
    try:
        r = requests.post(f"{bolna.API}/web-call/session", json=body, headers=bolna._headers(), timeout=30)
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach Bolna: {type(exc).__name__}"}), 502
    if r.status_code < 300:
        WEB.clear()
        WEB.update(t=time.time(), record=bool(ud.get("lf", True)), used=False)
    try:
        payload = r.json()
    except ValueError:
        payload = {"error": r.text[:300]}
    return jsonify(payload), r.status_code


@app.get("/api/web/call")
def web_call():
    """The server-side record of the web call just placed (it exists once Bolna first calls our tool or webhook)."""
    t = WEB.get("t")
    with CALLS_LOCK:
        items = [c for c in CALLS.values() if c.mode == "bolna" and t and c.created >= t - 1]
    if not items:
        return jsonify(web_fallback(t))
    return jsonify({"call": json.loads(json.dumps(view(max(items, key=lambda c: c.created)), default=str))})


def web_fallback(t):
    """Bolna never called our tool or webhook. Ask Bolna itself what happened to the call, so there is still
    a transcript, and the reason it ended."""
    if not t or time.time() - t < 15 or time.time() - WEB.get("checked", 0) < 8:
        return {"call": None}
    WEB["checked"] = time.time()
    ex = bolna.latest_execution(os.getenv("BOLNA_AGENT_ID"), t)
    if not ex:
        return {"call": None}
    if ex.get("_error"):
        return {"call": None, "ended": ex["_error"]}
    if str(ex.get("status")) not in bolna.TERMINAL:
        return {"call": None}
    ended = bolna.why_ended(ex) or str(ex.get("status"))
    call = get_call(str(ex.get("id") or f"web-{uuid.uuid4().hex[:8]}"), "bolna")
    finish_call(call, {"id": ex.get("id"), "status": "completed", "transcript": ex.get("transcript") or "",
                       "conversation_duration": ex.get("conversation_duration"), "total_cost": ex.get("total_cost")})
    return {"call": json.loads(json.dumps(view(call), default=str)), "ended": ended}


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


@app.get("/api/prompt/preview")
def prompt_preview():
    return jsonify(promptstore.preview(tracer, request.args.get("to", "fixed")))


@app.post("/api/prompt/promote")
def promote():
    to = (request.get_json(silent=True) or {}).get("to", "fixed")
    promptstore.promote(tracer, to)
    return jsonify(promptstore.describe(tracer))


# ---------- browser mic caller ----------

@app.post("/api/call/start")
def call_start():
    body = request.get_json(silent=True) or {}
    call = get_call(f"browser-{uuid.uuid4().hex[:8]}", "browser")
    call.record = bool(body.get("langfuse", True))  # the page's Langfuse switch, applied to this call only
    return jsonify({"call_id": call.id, "prompt": {"name": call.prompt_name, "version": call.prompt_version}})


@app.post("/api/call/greet")
def call_greet():
    call = get_call((request.get_json(force=True))["call_id"], "browser", create=False)
    if call is None:
        return jsonify({"error": "unknown call"}), 404
    lang = (request.get_json(force=True)).get("lang")
    call.language = "en" if lang == "auto" else i18n.code(lang)
    text = (i18n.AUTO_WELCOME_3 if have("SARVAM_API_KEY") else i18n.AUTO_WELCOME) if lang == "auto" \
        else i18n.say(call.language, "welcome")
    return jsonify({"reply": agent.greet(call, text)})


@app.post("/api/turn")
def turn():
    body = request.get_json(force=True)
    call = get_call(body["call_id"], "browser", create=False)
    if call is None:
        return jsonify({"error": "unknown call"}), 404
    call.language = i18n.code(body.get("lang"))
    reply = agent.run_turn(tracer, model, call, body["text"])
    return jsonify({"reply": reply, "model": model.name, "model_error": getattr(model, "error", None),
                    "call": json.loads(json.dumps(view(call), default=str))})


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
        if isinstance(payload.get("transcript"), str) and not call.transcript:
            for line in payload["transcript"].splitlines():  # "assistant: ..." / "user: ..."
                who, _, said = line.partition(":")
                if who.strip() in ("assistant", "user") and said.strip():
                    call.transcript.append({"who": "agent" if who.strip() == "assistant" else "caller", "text": said.strip()})
        text = payload.get("transcript") or "\n".join(
            f"{'assistant' if t['who'] == 'agent' else 'user'}: {t['text']}" for t in call.transcript)
        with tracer.span(call, "bolna call completed", as_type="span",
                         input={"status": payload.get("status", "completed")}) as span:
            span.update(output={"transcript": text},
                        metadata={k: v for k, v in call.bolna.items() if k != "id"} or None)
        tracer.score(call, "bolna_status_completed", 1, comment="what the dashboard shows")
    threading.Thread(target=tracer.flush, daemon=True).start()  # never make the caller wait on Langfuse


# ---------- Bolna: custom function and webhook ----------

def real_id(value):
    """A call id Bolna filled in, or None for its placeholders ("None", "null", an unfilled variable)."""
    s = str(value or "").strip()
    return None if s.lower() in ("", "none", "null", "undefined") or "{" in s or "%(" in s else s


def authorized():
    token = tool_token()
    return request.headers.get("Authorization", "") in (f"Bearer {token}", token)


@app.post("/tool/reschedule")
def tool_reschedule():
    if not authorized():
        note_event("tool", "rejected: wrong token (was the Bolna key changed? create the agent again)")
        return jsonify({"error": "unauthorized"}), 401
    body = request.get_json(force=True, silent=True) or {}
    note_event("tool", str(body.get("date_text", ""))[:60])
    call_id = real_id(body.get("call_sid")) or real_id(body.get("call_id"))
    if not call_id:  # web calls have no call_sid: Bolna sends "None". One id per web call keeps its turns together.
        recent_web = WEB.get("t") and time.time() - WEB["t"] < 1800
        call_id = WEB.setdefault("id", f"web-{uuid.uuid4().hex[:8]}") if recent_web else f"bolna-{uuid.uuid4().hex[:8]}"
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
    note_event("webhook", str(status))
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
        # Bolna gives up on a webhook after 10 seconds; never let Langfuse make it wait that long.
        t = threading.Thread(target=finish_call, args=(call, payload), daemon=True)
        t.start()
        t.join(timeout=3)
    return jsonify({"ok": True})


@app.get("/healthz")
def healthz():
    return jsonify({"ok": True, "langfuse": tracer.enabled, "model": model.name})


# ---------- setup page ----------

REGIONS = {"eu": "https://cloud.langfuse.com", "us": "https://us.cloud.langfuse.com"}


def reload_runtime():
    """Picks up keys saved on the setup page without a restart."""
    global tracer, model
    if not tracer.enabled:
        tracer = Tracer()
    model = pick_model()


def have(name):
    return bool(os.getenv(name))


_RANDOM = uuid.uuid4().hex


def tool_token():
    """The secret Bolna sends to /tool/reschedule. Nothing is stored: it is worked out from your
    Bolna key, so the server and the agent always agree, even after a restart. Set TOOL_TOKEN in
    .env only if you want to choose your own."""
    t = os.getenv("TOOL_TOKEN") or ""
    if t and "change" not in t.lower():
        return t
    key = os.getenv("BOLNA_API_KEY") or _RANDOM
    return hmac.new(key.encode(), b"voice-demo/tool-token", hashlib.sha256).hexdigest()[:32]


@app.get("/api/setup/status")
def setup_status():
    return jsonify({
        "keys": {"langfuse": have("LANGFUSE_PUBLIC_KEY") and have("LANGFUSE_SECRET_KEY"),
                 "openai": have("OPENAI_API_KEY"), "sarvam": have("SARVAM_API_KEY"), "bolna": have("BOLNA_API_KEY")},
        "host": os.getenv("LANGFUSE_BASE_URL") or os.getenv("LANGFUSE_HOST") or REGIONS["eu"],
        "langfuse_live": tracer.enabled,
        "tunnel": tunnel.status() | {"public_url": tunnel.public_url()},
        "agent": {"id": os.getenv("BOLNA_AGENT_ID") or None,
                  "built_for": os.getenv("BOLNA_AGENT_URL") or None},
        "language": os.getenv("BOLNA_LANGUAGE", "en"),
    })


@app.post("/api/setup/keys")
def setup_keys():
    d = request.get_json(force=True)
    updates = {}
    region = d.get("region", "eu")
    host = (d.get("custom_host") or "").strip().rstrip("/") if region == "custom" else REGIONS.get(region)
    if d.get("langfuse_public") and d.get("langfuse_secret"):
        updates.update({"LANGFUSE_PUBLIC_KEY": d["langfuse_public"], "LANGFUSE_SECRET_KEY": d["langfuse_secret"],
                        "LANGFUSE_BASE_URL": host})
    if d.get("openai"):
        updates["OPENAI_API_KEY"] = d["openai"]
    if d.get("sarvam"):
        updates["SARVAM_API_KEY"] = d["sarvam"]
    if d.get("bolna"):
        updates["BOLNA_API_KEY"] = d["bolna"]
    try:
        envfile.upsert(updates)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    tool_token()
    reload_runtime()
    checks = {}
    if have("LANGFUSE_PUBLIC_KEY"):
        try:
            checks["langfuse"] = "ok" if tracer.enabled and tracer.lf.auth_check() else "rejected"
        except Exception:
            checks["langfuse"] = "rejected"
    if have("BOLNA_API_KEY"):
        checks["bolna"] = bolna.check_key()
    checks["openai"] = "saved" if have("OPENAI_API_KEY") else "not set (the simulated model is used)"
    checks["sarvam"] = "saved" if have("SARVAM_API_KEY") else "not set (Auto listens for Hindi and English only)"
    return jsonify({"checks": checks})


@app.get("/api/setup/tunnel-check")
def tunnel_check():
    url = tunnel.public_url()
    if not url:
        return jsonify({"reachable": False})
    try:
        ok = requests.get(f"{url}/healthz", timeout=4).status_code == 200
    except requests.RequestException:
        ok = False
    return jsonify({"reachable": ok, "url": url})


@app.post("/api/setup/prompts")
def setup_prompts():
    if not tracer.enabled:
        return jsonify({"error": "Save your Langfuse keys first (step 1)."}), 400
    try:
        if not tracer.lf.auth_check():
            return jsonify({"error": "Langfuse rejected the keys. Check them in step 1."}), 400
        return jsonify({"messages": setup_ops.ensure_prompts(tracer.lf),
                        "prompt": promptstore.describe(tracer)})
    except Exception as exc:
        return jsonify({"error": f"{type(exc).__name__}: {exc}"}), 500


@app.post("/api/setup/agent")
def setup_agent():
    d = request.get_json(force=True) if request.data else {}
    if not have("BOLNA_API_KEY"):
        return jsonify({"error": "Save your Bolna key first (step 1)."}), 400
    url = tunnel.public_url()
    if not url:
        return jsonify({"error": "No public address yet. Wait for step 2 to finish."}), 400
    lang = d.get("language") or os.getenv("BOLNA_LANGUAGE", "en")
    old = os.getenv("BOLNA_AGENT_ID")
    res = bolna.create_agent(url, tool_token(), lang, inherit_from=old)
    if not res["ok"]:
        return jsonify({"error": f"Bolna said {res['status']}: {res['detail']}"}), 502
    envfile.upsert({"BOLNA_AGENT_ID": res["agent_id"], "BOLNA_AGENT_URL": url, "BOLNA_AGENT_REV": bolna.AGENT_REV, "BOLNA_LANGUAGE": lang})
    if old and old != res["agent_id"]:
        bolna.delete_agent(old)
    return jsonify({"agent_id": res["agent_id"], "tool_sent": res["tool_sent"],
                    "inherited": res["inherited"], "settings": res["settings"],
                    "function": bolna.function_def(url, tool_token())})


@app.get("/api/setup/tts")
def setup_tts():
    if not have("BOLNA_API_KEY"):
        return jsonify({"error": "Save your Bolna key first (step 1)."}), 400
    res = bolna.tts_options(request.args.get("language", "en"))
    return jsonify(res) if res["ok"] else (jsonify({"error": f"Bolna said {res['status']}: {res['detail']}"}), 502)


@app.get("/api/setup/voices")
def setup_voices():
    if not have("BOLNA_API_KEY"):
        return jsonify({"error": "Save your Bolna key first (step 1)."}), 400
    a = request.args
    res = bolna.tts_voices(a.get("language", "en"), a.get("provider_id", ""), a.get("model_id", ""))
    return jsonify(res) if res["ok"] else (jsonify({"error": f"Bolna said {res['status']}: {res['detail']}"}), 502)


@app.post("/api/setup/voice")
def setup_voice():
    d = request.get_json(force=True)
    if not (d.get("provider") and d.get("model") and d.get("voice_id")):
        return jsonify({"error": "Pick a provider, a model and a voice."}), 400
    envfile.upsert({"BOLNA_TTS_PROVIDER": d["provider"], "BOLNA_TTS_MODEL": d["model"],
                    "BOLNA_TTS_VOICE_ID": d["voice_id"], "BOLNA_TTS_VOICE_NAME": d.get("name") or d["voice_id"]})
    return jsonify({"saved": True, "note": "Create the agent again (below) to use this voice."})


@app.get("/api/setup/function")
def setup_function():
    url = tunnel.public_url() or "https://your-address.trycloudflare.com"
    return jsonify(bolna.function_def(url, tool_token()))


@app.post("/api/setup/call")
def setup_call():
    d = request.get_json(force=True)
    if not (have("BOLNA_API_KEY") and have("BOLNA_AGENT_ID")):
        return jsonify({"error": "Create the Bolna agent first (step 4)."}), 400
    text, name, version, _ = promptstore.active(tracer)
    res = bolna.place_call((d.get("phone") or "").strip(), text, version,
                           os.getenv("BOLNA_AGENT_ID"), os.getenv("BOLNA_FROM_NUMBER"))
    res["prompt"] = {"name": name, "version": version}
    return jsonify(res), (200 if res["ok"] else 502)


_SYNC = threading.Lock()


def ensure_pointed():
    """A quick tunnel gets a new address on every start. Make sure the agent's tool and webhook use today's
    address. Cheap when nothing changed; runs at startup and again right before each web call."""
    url = tunnel.public_url()
    current = lambda: os.getenv("BOLNA_AGENT_URL") == url and os.getenv("BOLNA_AGENT_REV") == bolna.AGENT_REV
    if not (url and web_ready()) or current():
        return True
    with _SYNC:
        if current():
            return True
        res = bolna.repoint_agent(os.getenv("BOLNA_AGENT_ID"), url, tool_token())
        print("[agent] pointed at", url, "->", "ok" if res["ok"] else res.get("detail"))
        if res["ok"]:
            envfile.upsert({"BOLNA_AGENT_URL": url, "BOLNA_AGENT_REV": bolna.AGENT_REV})
            os.environ["BOLNA_AGENT_URL"] = url
            os.environ["BOLNA_AGENT_REV"] = bolna.AGENT_REV
        return res["ok"]


def autosync_agent():
    for _ in range(90):
        if tunnel.public_url() or tunnel.status().get("state") in ("missing", "error"):
            break
        time.sleep(1)
    ensure_pointed()


def ensure_langfuse_prompts():
    """A Langfuse project without the two prompts would leave every call on the local copy and make
    Promote fail, so create them once. An existing production label is left where it is."""
    if not tracer.enabled:
        return
    try:
        msgs = setup_ops.ensure_prompts(tracer.lf, reset=False)
        if msgs:
            print("[langfuse]", "; ".join(msgs))
    except Exception as exc:
        print(f"[langfuse] could not check the prompts: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    threading.Thread(target=ensure_langfuse_prompts, daemon=True).start()
    tunnel.start(port, on_url=lambda _url: ensure_pointed())
    threading.Thread(target=autosync_agent, daemon=True).start()
    page = "setup" if not (tracer.enabled and have("BOLNA_AGENT_ID")) else ""
    url = f"http://localhost:{port}/{page}"
    print(f"\nOpen {url}\n")
    if os.getenv("DEMO_NO_BROWSER") != "1":
        import webbrowser
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    app.run(host="0.0.0.0", port=port, threaded=True)
