"""Everything the demo asks of the Bolna API: create the agent (with the reschedule
tool attached), place a call, check the key."""
import os
import re

import requests

from . import i18n

API = os.environ.get("BOLNA_API_BASE", "https://api.bolna.ai")
PROMPT = ("{rules}\n\n"
          "(Internal, never say this aloud. Call ID: {call_sid}. Prompt version: {prompt_version}.)")
PROMPT_LANGUAGE = "\n\nSpeak only in {name} for the whole call, including the first reply."


def _headers():
    return {"Authorization": f"Bearer {os.getenv('BOLNA_API_KEY', '')}"}


def function_def(public_url, token):
    """The reschedule tool in the shape of the dashboard's Tools tab (Write manually)."""
    return {
        "name": "reschedule_appointment",
        "description": ("Called when the caller wants to move, change or reschedule their appointment "
                        "to another day. Use for phrases like move my appointment, change the day, "
                        "or reschedule for tomorrow."),
        "pre_call_message": "One moment, let me check that.",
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
    tool = {k: f[k] for k in ("name", "description", "pre_call_message", "parameters", "key")}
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


def agent_body(public_url, token, language="en", with_tools=True):
    tools_config = {
        "llm_agent": {"agent_type": "simple_llm_agent", "agent_flow_type": "streaming",
                      "llm_config": {"provider": LLM_PROVIDER(), "model": LLM_MODEL(),
                                     "max_tokens": 150, "temperature": 0.2}},
        "synthesizer": synthesizer(),
        "transcriber": {"provider": "deepgram", "model": "nova-3", "language": language,
                        "stream": True, "encoding": "linear16", "sampling_rate": 16000,
                        "endpointing": 250},
        "input": {"provider": "plivo", "format": "wav"},
        "output": {"provider": "plivo", "format": "wav"},
    }
    if with_tools:
        tools_config["api_tools"] = api_tools(public_url, token)
    return {
        "agent_config": {
            "agent_name": "Maya, Sunrise Clinic rescheduler",
            "agent_welcome_message": i18n.say(language, "welcome"),
            "webhook_url": f"{public_url}/bolna/webhook",
            "tasks": [{
                "task_type": "conversation",
                "toolchain": {"execution": "sequential", "pipelines": [["transcriber", "llm", "synthesizer"]]},
                "tools_config": tools_config,
                "task_config": {"call_terminate": 180, "hangup_after_silence": 10},
            }],
        },
        "agent_prompts": {"task_1": {"system_prompt": PROMPT + PROMPT_LANGUAGE.format(name=i18n.NAMES[i18n.code(language)])}},
    }


def create_agent(public_url, token, language="en"):
    """Creates the agent with the tool attached. If Bolna rejects the tool, creates it
    without and says so, so the page can show the JSON to paste by hand."""
    for with_tools in (True, False):
        r = requests.post(f"{API}/v2/agent", json=agent_body(public_url, token, language, with_tools),
                          headers=_headers(), timeout=30)
        if r.status_code < 300:
            data = r.json()
            return {"ok": True, "agent_id": data.get("agent_id"), "tool_sent": with_tools,
                    "state": data.get("state")}
        if not with_tools or r.status_code in (401, 403):
            break
    return {"ok": False, "status": r.status_code, "detail": r.text[:600]}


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
