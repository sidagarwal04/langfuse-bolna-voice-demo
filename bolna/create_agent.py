"""Creates the Bolna agent and prints the custom function to paste into its Tools tab.

    python bolna/create_agent.py --dry-run     show the request, change nothing
    python bolna/create_agent.py               create the agent
    python bolna/create_agent.py --function    only print the custom function JSON

Bolna's API reference documents only transfer_call under the agent's tools, so the
reschedule function is added once in the dashboard: Agent > Tools > Add a custom tool.
Languages: set BOLNA_LANGUAGE to a plain ISO code such as en or hi. For Kannada and
mixed speech pick the transcriber and voice providers in the dashboard.
"""
import json
import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()
PUBLIC_URL = os.getenv("PUBLIC_URL", "https://example.ngrok.app").rstrip("/")
TOKEN = os.getenv("TOOL_TOKEN", "change-me")
LANG = os.getenv("BOLNA_LANGUAGE", "en")

PROMPT = ("{rules}\n\n"
          "(Internal, never say this aloud. Call ID: {call_sid}. Prompt version: {prompt_version}.)")

FUNCTION = {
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
        "url": f"{PUBLIC_URL}/tool/reschedule",
        "api_token": f"Bearer {TOKEN}",
        "headers": {},
    },
}

BODY = {
    "agent_config": {
        "agent_name": "Maya, Sunrise Clinic rescheduler",
        "agent_welcome_message": "Hello! This is Maya from Sunrise Clinic. How can I help you today?",
        "webhook_url": f"{PUBLIC_URL}/bolna/webhook",
        "tasks": [{
            "task_type": "conversation",
            "toolchain": {"execution": "sequential", "pipelines": [["transcriber", "llm", "synthesizer"]]},
            "tools_config": {
                "llm_agent": {"agent_type": "simple_llm_agent", "agent_flow_type": "streaming",
                              "llm_config": {"provider": "openai", "model": "gpt-4.1-mini",
                                             "max_tokens": 150, "temperature": 0.2}},
                "synthesizer": {"provider": "elevenlabs",
                                "provider_config": {"voice": "Angelica", "voice_id": "IkSv4tkouLJ6kYsQA7XD",
                                                    "model": "eleven_v4_turbo"},
                                "stream": True, "buffer_size": 250, "audio_format": "wav"},
                "transcriber": {"provider": "deepgram", "model": "nova-3", "language": LANG,
                                "stream": True, "encoding": "linear16", "sampling_rate": 16000,
                                "endpointing": 250},
                "input": {"provider": "plivo", "format": "wav"},
                "output": {"provider": "plivo", "format": "wav"},
            },
            "task_config": {"call_terminate": 180, "hangup_after_silence": 10},
        }],
    },
    "agent_prompts": {"task_1": {"system_prompt": PROMPT}},
}

if "--function" in sys.argv:
    print(json.dumps(FUNCTION, indent=2)); sys.exit()
if "--dry-run" in sys.argv:
    print(json.dumps(BODY, indent=2)); print("\nCustom function to paste in the Tools tab:")
    print(json.dumps(FUNCTION, indent=2)); sys.exit()

key = os.getenv("BOLNA_API_KEY")
if not key:
    sys.exit("Set BOLNA_API_KEY in .env first.")
r = requests.post("https://api.bolna.ai/v2/agent", json=BODY, timeout=30,
                  headers={"Authorization": f"Bearer {key}"})
print(r.status_code, r.text)
print("\nNow open the agent in the Bolna dashboard, Tools tab, Add a custom tool, Write manually,")
print("and paste this:\n"); print(json.dumps(FUNCTION, indent=2))
print("\nPut the agent_id above into BOLNA_AGENT_ID in .env.")
