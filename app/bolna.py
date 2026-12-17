"""Everything the demo asks of the Bolna API: create the agent (with the reschedule
tool attached), place a call, check the key."""
import copy
import os
import re
import time

import requests

from . import i18n

API = os.environ.get("BOLNA_API_BASE", "https://api.bolna.ai")
PROMPT = ("{rules}\n\n"
          "(Internal, never say this aloud. Call ID: {call_sid}. Prompt version: {prompt_version}.)")
LANGS = ("en", "hi", "kn")
# Bolna switches the ears, the voice and this prompt together when the caller changes language,
# so each language's prompt only has to say which language to answer in.
LANGUAGE_NOTE = {
    None: "Reply in the language the caller is speaking: English, Hindi or Kannada.",
    "en": "Reply in English. If the caller speaks Hindi or Kannada, reply in that language instead.",
    "hi": ("The caller is speaking Hindi. Write every reply in Hindi, in Devanagari script. Everyday Hinglish "
           "is fine, with words like appointment and clinic in English letters. Say dates the Hindi way, for "
           "example शनिवार, उन्नीस दिसंबर, शाम चार बजे. Do not answer in English, even though these "
           "instructions are in English."),
    "kn": ("The caller is speaking Kannada. Write every reply in Kannada, in Kannada script. Words like "
           "appointment and clinic may stay in English letters. Say dates the Kannada way, for example "
           "ಶನಿವಾರ, ಹತ್ತೊಂಬತ್ತು ಡಿಸೆಂಬರ್. Do not answer in English, even though these instructions are in English."),
}
STILL_THERE = {"en": "Hey, are you still there?", "hi": "क्या आप अभी भी लाइन पर हैं?",
               "kn": "ನೀವು ಇನ್ನೂ ಲೈನ್‌ನಲ್ಲಿದ್ದೀರಾ?"}
TOOL_WAIT = {"en": "One moment, let me move that for you.", "hi": "एक पल, मैं आपकी appointment बदल रही हूँ।",
             "kn": "ಒಂದು ಕ್ಷಣ, ನಿಮ್ಮ appointment ಬದಲಾಯಿಸುತ್ತಿದ್ದೇನೆ."}
AGENT_REV = "5"  # bump when the agent definition changes in a way existing agents need (tool token, prompt, languages)


def system_prompt(lang=None):
    return PROMPT + "\n\n" + LANGUAGE_NOTE[lang]


def _headers():
    return {"Authorization": f"Bearer {os.getenv('BOLNA_API_KEY', '')}"}


def function_def(public_url, token):
    """The reschedule tool in the shape of the dashboard's Tools tab (Write manually)."""
    return {
        "name": "reschedule_appointment",
        "description": ("Called when the caller wants to move, change or reschedule their appointment "
                        "to another day. Use for phrases like move my appointment, change the day, "
                        "or reschedule for tomorrow."),
        "parameters": {
            "type": "object",
            "properties": {
                "date_text": {"type": "string", "description": "The new date for the appointment."},
                "call_sid": {"type": "string", "description": "Call ID"},
                "prompt_version": {"type": "string", "description": "Prompt version"},
            },
            "required": ["date_text", "call_sid", "prompt_version"],
        },
        "key": "custom_task",
        "value": {
            "method": "POST",
            "param": {"date_text": "%(date_text)s", "call_sid": "%(call_sid)s",
                      "prompt_version": "%(prompt_version)s"},
            "url": f"{public_url}/tool/reschedule",
            "api_token": f"Bearer {token}",
            "headers": {},
        },
    }


def api_tools(public_url, token):
    """The same tool in the API's api_tools shape (tools + tools_params), as shown in
    Bolna's graph agent docs for custom HTTP tools."""
    f = function_def(public_url, token)
    tool = {k: f[k] for k in ("name", "description", "parameters", "key")}
    params = {"url": f["value"]["url"], "method": "POST", "param": f["value"]["param"],
              "headers": {"Authorization": f"Bearer {token}"}}
    return {"tools": [tool], "tools_params": {f["name"]: params}}


WELCOME = "Hello! This is Maya from Sunrise Clinic. How can I help you today?"


def LLM_PROVIDER():
    """Bolna's own hosted LLM provider. Override with BOLNA_LLM_PROVIDER if your dashboard shows another name."""
    return os.environ.get("BOLNA_LLM_PROVIDER") or "bolna"


def LLM_MODEL():
    """Gemma 4 26B on Bolna. Override with BOLNA_LLM_MODEL to the exact string in your dashboard's Model dropdown."""
    return os.environ.get("BOLNA_LLM_MODEL") or "gemma-4-26b"


def synthesizer():
    """The voice. Picked on the setup page (saved as BOLNA_TTS_* in .env), else the ElevenLabs default."""
    e = os.environ.get
    provider = e("BOLNA_TTS_PROVIDER") or "elevenlabs"
    cfg = {"voice": e("BOLNA_TTS_VOICE_NAME") or "Angelica",
           "voice_id": e("BOLNA_TTS_VOICE_ID") or "IkSv4tkouLJ6kYsQA7XD",
           "model": e("BOLNA_TTS_MODEL") or "eleven_v4_turbo"}
    return {"provider": provider, "provider_config": cfg,
            "stream": True, "buffer_size": 250, "audio_format": "wav"}


def voice_for(base, lang):
    """The agent's voice, set to speak one language. Sarvam's Bulbul v4 Flash voices are built for a
    single language, so a slot whose voice does not cover it gets Bulbul v3 Priya, which speaks all."""
    syn = copy.deepcopy(base)
    pc = syn.setdefault("provider_config", {})
    if syn.get("provider") == "sarvam":
        vid = str(pc.get("voice_id") or "")
        if pc.get("model") == "bulbul:v4-flash" and f"_{lang}_" not in vid and not (lang in ("en", "hi") and "_enhi_" in vid):
            pc.update(model="bulbul:v3", voice="Priya", voice_id="priya")
        pc["language"] = lang
    elif "language" in pc:
        pc["language"] = lang
    return syn


def ears_for(base, lang):
    """The transcriber for one language. Sarvam's Saaras covers English, Hindi and Kannada; another
    provider is kept for English only."""
    if (base or {}).get("provider") == "sarvam" or lang == "en":
        return {"language": lang}
    return {"provider": "sarvam", "model": "saaras:v4", "language": lang}


def multilingual(tools_config, active="en"):
    """English, Hindi and Kannada on one agent, switching on its own when the caller changes language.
    Languages and voices someone set up in the dashboard are kept; the prompt for each is ours."""
    old = tools_config.get("multilingual_config") or {}
    langs = old.get("languages") if old.get("enabled") and isinstance(old.get("languages"), dict) else {}
    out = {}
    for code in dict.fromkeys(list(LANGS) + list(langs)):
        entry = copy.deepcopy(langs.get(code) or {})
        entry.setdefault("synthesizer", voice_for(tools_config.get("synthesizer") or synthesizer(), code))
        entry.setdefault("transcriber", ears_for(tools_config.get("transcriber"), code))
        if code in LANGUAGE_NOTE:
            entry["system_prompt"] = system_prompt(code)
        if code in i18n.STRINGS:
            entry.setdefault("welcome_message", i18n.say(code, "welcome"))
        out[code] = entry
    return {"enabled": True, "active_language": active if active in out else "en",
            "language_switch_trigger": "requested_or_auto_detected", "languages": out}


def tune(cfg, public_url, language="en"):
    """What every version of the agent must have, applied on create and on each re-point: the webhook
    at this server, the three languages, system messages and our tool's wait line in each (Bolna picks
    the one for the language the call is in), and a low temperature so the model keeps to the language
    and the rules."""
    cfg["webhook_url"] = f"{public_url}/bolna/webhook"
    for task in cfg.get("tasks") or []:
        tc = task.setdefault("tools_config", {})
        tc["multilingual_config"] = multilingual(tc, language)
        tconf = task.setdefault("task_config", {})
        if not isinstance(tconf.get("check_user_online_message"), dict):
            tconf["check_user_online_message"] = dict(STILL_THERE)
        api = tc.get("api_tools") or {}
        for tool in api.get("tools") or []:
            if tool.get("name") == "reschedule_appointment":
                tool["pre_call_message"] = dict(TOOL_WAIT)
        params = (api.get("tools_params") or {}).get("reschedule_appointment")
        if isinstance(params, dict) and params.get("pre_call_message"):
            params["pre_call_message"] = None
        llm = ((tc.get("llm_agent") or {}).get("llm_config")) or {}
        if isinstance(llm.get("temperature"), (int, float)) and llm["temperature"] > 0.3:
            llm["temperature"] = 0.2
    return cfg


def tts_options(language):
    """Providers and models Bolna offers for a language: GET /api/v1/voice-config/tts."""
    r = requests.get(f"{API}/api/v1/voice-config/tts", params={"language": language},
                     headers=_headers(), timeout=20)
    if r.status_code >= 300:
        return {"ok": False, "status": r.status_code, "detail": r.text[:300]}
    out = []
    for p in r.json().get("providers", []):
        if not p.get("is_supported", True):
            continue
        models = [{"id": m.get("id"), "model_id": m.get("model_id"),
                   "name": m.get("display_name") or m.get("model_id")}
                  for m in p.get("models", [])
                  if m.get("is_supported", True) and not m.get("is_deprecated") and not m.get("is_test")]
        if models:
            out.append({"id": p.get("id"), "slug": p.get("slug"), "name": p.get("name") or p.get("slug"),
                        "models": models})
    return {"ok": True, "providers": out}


def tts_voices(language, provider_id, model_id):
    """Voices for one provider and model: GET /api/v1/voice-config/tts/voices."""
    r = requests.get(f"{API}/api/v1/voice-config/tts/voices",
                     params={"language": language, "provider_id": provider_id, "model_id": model_id,
                             "page": 1, "page_size": 100},
                     headers=_headers(), timeout=20)
    if r.status_code >= 300:
        return {"ok": False, "status": r.status_code, "detail": r.text[:300]}
    body = r.json()
    items = body.get("items") if isinstance(body, dict) else body
    return {"ok": True, "voices": [
        {"voice_id": v.get("voice_id"), "name": v.get("name"), "gender": v.get("gender"),
         "accent": v.get("accent"), "preview_url": v.get("preview_url")} for v in (items or [])]}


def get_agent(agent_id):
    """The agent as it is in the Bolna dashboard right now (None if it can't be read)."""
    try:
        r = requests.get(f"{API}/v2/agent/{agent_id}", headers=_headers(), timeout=20)
        return r.json() if r.status_code < 300 else None
    except (requests.RequestException, ValueError):
        return None


DASHBOARD_KEYS = ("llm_agent", "synthesizer", "transcriber", "multilingual_config")


def dashboard_settings(agent_json):
    """The model, voice and transcriber someone chose in the dashboard, taken from the first
    task's tools_config. Empty if the response does not look like an agent."""
    if not isinstance(agent_json, dict):
        return {}
    cfg = agent_json.get("agent_config") if isinstance(agent_json.get("agent_config"), dict) else agent_json
    for task in cfg.get("tasks") or []:
        tc = (task or {}).get("tools_config") or {}
        found = {k: tc[k] for k in DASHBOARD_KEYS if tc.get(k)}
        if found:
            return found
    return {}


def summarize(tools_config):
    llm = (tools_config.get("llm_agent") or {}).get("llm_config") or {}
    syn = tools_config.get("synthesizer") or {}
    voice = (syn.get("provider_config") or {}).get("voice") or (syn.get("provider_config") or {}).get("voice_id")
    tr = tools_config.get("transcriber") or {}
    return {"llm": f"{llm.get('provider')} / {llm.get('model')}",
            "voice": f"{syn.get('provider')} / {voice}",
            "transcriber": f"{tr.get('provider')} / {tr.get('model')}"}


def agent_body(public_url, token, language="en", with_tools=True, inherit=None):
    tools_config = {
        "llm_agent": {"agent_type": "simple_llm_agent", "agent_flow_type": "streaming",
                      "llm_config": {"provider": LLM_PROVIDER(), "model": LLM_MODEL(),
                                     "max_tokens": 150, "temperature": 0.2}},
        "synthesizer": synthesizer(),
        "transcriber": {"provider": "sarvam", "model": "saaras:v4", "language": language,
                        "stream": True, "encoding": "linear16", "sampling_rate": 16000,
                        "endpointing": 250},
        "input": {"provider": "plivo", "format": "wav"},
        "output": {"provider": "plivo", "format": "wav"},
    }
    # Settings chosen in the dashboard win over the defaults above, unless you set an override in .env.
    for key, value in (inherit or {}).items():
        if key == "llm_agent" and (os.environ.get("BOLNA_LLM_PROVIDER") or os.environ.get("BOLNA_LLM_MODEL")):
            continue
        if key == "synthesizer" and os.environ.get("BOLNA_TTS_PROVIDER"):
            continue
        tools_config[key] = value
    if with_tools:
        tools_config["api_tools"] = api_tools(public_url, token)
    cfg = {
        "agent_name": "Maya, Sunrise Clinic rescheduler",
        "agent_welcome_message": i18n.say(language, "welcome"),
        "tasks": [{
            "task_type": "conversation",
            "toolchain": {"execution": "sequential", "pipelines": [["transcriber", "llm", "synthesizer"]]},
            "tools_config": tools_config,
            "task_config": {"call_terminate": 180, "hangup_after_silence": 10},
        }],
    }
    return {"agent_config": tune(cfg, public_url, language),
            "agent_prompts": {"task_1": {"system_prompt": system_prompt()}}}


def create_agent(public_url, token, language="en", inherit_from=None):
    """Creates the agent with the tool attached. If an earlier agent exists, its model, voice and
    transcriber are read from Bolna and reused, so what you set in the dashboard is kept. If Bolna
    rejects those, or the tool, it falls back step by step and says so."""
    inherit = dashboard_settings(get_agent(inherit_from)) if inherit_from else {}
    attempts = ([(inherit, True), (inherit, False)] if inherit else []) + [(None, True), (None, False)]
    r = None
    for settings, with_tools in attempts:
        body = agent_body(public_url, token, language, with_tools, inherit=settings)
        r = requests.post(f"{API}/v2/agent", json=body, headers=_headers(), timeout=30)
        if r.status_code < 300:
            data = r.json()
            return {"ok": True, "agent_id": data.get("agent_id"), "tool_sent": with_tools,
                    "state": data.get("state"), "inherited": bool(settings),
                    "settings": summarize(body["agent_config"]["tasks"][0]["tools_config"])}
        if r.status_code in (401, 403):
            break
    return {"ok": False, "status": r.status_code, "detail": r.text[:600]}


READ_ONLY = ("id", "agent_id", "agent_status", "created_at", "updated_at", "agent_prompts")
ORIGIN = re.compile(r"https?://[^/]+")


def _our_tool(cfg):
    for task in cfg.get("tasks") or []:
        params = (((task.get("tools_config") or {}).get("api_tools") or {}).get("tools_params") or {})
        if isinstance(params.get("reschedule_appointment"), dict):
            yield params["reschedule_appointment"]


def _point(cfg, new_url, token=None):
    """Our tool's address and token, set to this server. Other tools are left alone."""
    for p in _our_tool(cfg):
        p["url"] = f"{new_url}/tool/reschedule"
        if token:
            if "api_token" in p or not isinstance(p.get("headers"), dict) or "Authorization" not in p["headers"]:
                p["api_token"] = f"Bearer {token}"
            if isinstance(p.get("headers"), dict) and "Authorization" in p["headers"]:
                p["headers"]["Authorization"] = f"Bearer {token}"
    return cfg


def agent_addresses(agent_json):
    """The server addresses the agent calls: its webhook and our tool."""
    j = agent_json or {}
    cfg = j.get("agent_config") if isinstance(j.get("agent_config"), dict) else j
    urls = [cfg.get("webhook_url")] + [p.get("url") for p in _our_tool(cfg)]
    return sorted({m.group(0) for m in (ORIGIN.match(u) for u in urls if isinstance(u, str)) if m})


def repoint_agent(agent_id, new_url, token=None, language=None):
    """Points the existing agent's tool and webhook at the current address, in place, with our prompt and
    the three languages. Everything else (model, voice, ears, languages you added in the dashboard) is
    sent back as it was read."""
    j = get_agent(agent_id)
    if not isinstance(j, dict):
        return {"ok": False, "detail": "Could not read the agent from Bolna."}
    # Bolna returns the agent flat (tasks and agent_prompts at the top level); an update wants it wrapped
    # as agent_config + agent_prompts. Only fields Bolna itself generates are left out.
    cfg = j["agent_config"] if isinstance(j.get("agent_config"), dict) else {k: v for k, v in j.items() if k not in READ_ONLY}
    prompts = j.get("agent_prompts")
    if not (isinstance(cfg.get("tasks"), list) and isinstance(prompts, dict)):
        return {"ok": False, "detail": "Bolna's agent reply has a shape this page does not know how to send back."}
    stale = [u for u in agent_addresses(j) if u != new_url]
    language = language or os.environ.get("BOLNA_LANGUAGE") or "en"
    new_cfg = tune(_point(copy.deepcopy(cfg), new_url, token), new_url, language)
    new_prompts = copy.deepcopy(prompts)
    new_prompts.setdefault("task_1", {})["system_prompt"] = system_prompt()
    body = {"agent_config": new_cfg, "agent_prompts": new_prompts}
    if not stale and body == {"agent_config": cfg, "agent_prompts": prompts}:
        return {"ok": True, "changed": False, "detail": "Already up to date."}
    try:
        r = requests.put(f"{API}/v2/agent/{agent_id}", json=body, headers=_headers(), timeout=30)
    except requests.RequestException as exc:
        return {"ok": False, "detail": f"Could not reach Bolna: {type(exc).__name__}"}
    if r.status_code >= 300:
        return {"ok": False, "changed": False, "status": r.status_code, "detail": r.text[:400], "was": stale}
    after = get_agent(agent_id)  # trust, but check: did the address really change?
    if isinstance(after, dict) and [u for u in agent_addresses(after) if u != new_url]:
        return {"ok": False, "changed": False, "status": r.status_code, "was": stale,
                "detail": "Bolna accepted the update but the agent still shows the old address."}
    return {"ok": True, "changed": True, "status": r.status_code, "detail": "", "was": stale}


TERMINAL = {"completed", "call-disconnected", "failed", "error", "stopped", "canceled", "busy", "no-answer", "balance-low"}


def latest_execution(agent_id, since_ts):
    """The newest call Bolna has for this agent since a moment ago: transcript, status, and why it ended."""
    import datetime as dt
    iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    try:
        r = requests.get(f"{API}/v2/agent/{agent_id}/executions", headers=_headers(), timeout=15,
                         params={"from": iso(since_ts - 120), "to": iso(time.time() + 60), "page_size": 5, "page_number": 1})
    except requests.RequestException:
        return None
    if r.status_code >= 300:
        return {"_error": f"Bolna said {r.status_code}: {r.text[:200]}"}
    try:
        j = r.json()
    except ValueError:
        return None
    rows = j.get("data") if isinstance(j, dict) else j
    return rows[0] if isinstance(rows, list) and rows else None


def why_ended(ex):
    """Whatever Bolna says about why the call ended (the reason field's name is not fixed in the docs)."""
    bits = [f"{k}: {v}" for k, v in (ex or {}).items() if ("reason" in k or "terminat" in k) and v]
    if (ex or {}).get("error_message"):
        bits.append("error: " + str(ex["error_message"])[:200])
    return "; ".join(bits)


def delete_agent(agent_id):
    try:
        return requests.delete(f"{API}/v2/agent/{agent_id}", headers=_headers(), timeout=15).status_code
    except requests.RequestException:
        return None


def place_call(phone, rules, version, agent_id, from_number=None):
    if not re.fullmatch(r"\+\d{8,15}", phone or ""):
        return {"ok": False, "detail": "Use the full number with country code, like +919876543210."}
    body = {"agent_id": agent_id, "recipient_phone_number": phone,
            "user_data": {"rules": rules, "prompt_version": str(version)}}
    if from_number:
        body["from_phone_number"] = from_number
    r = requests.post(f"{API}/call", json=body, headers=_headers(), timeout=30)
    return {"ok": r.status_code < 300, "status": r.status_code, "detail": r.text[:600]}


def check_key():
    """'ok', 'rejected' or 'unverified' (saved, but Bolna did not give a clear answer)."""
    try:
        r = requests.get(f"{API}/user/me", headers=_headers(), timeout=10)
    except requests.RequestException:
        return "unverified"
    if r.status_code == 200:
        return "ok"
    return "rejected" if r.status_code in (401, 403) else "unverified"
