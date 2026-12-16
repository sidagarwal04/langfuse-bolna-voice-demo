"""Places an outbound Bolna call that uses the prompt Langfuse calls "production".

    python place_call.py +919876543210

The prompt is fetched at call time and passed to Bolna as the {rules} variable,
so moving the label in Langfuse changes the very next call with no redeploy.
"""
import os
import sys

import requests

from app import promptstore
from app.tracing import Tracer

key, agent = os.getenv("BOLNA_API_KEY"), os.getenv("BOLNA_AGENT_ID")
if not (key and agent):
    sys.exit("Set BOLNA_API_KEY and BOLNA_AGENT_ID in .env first (run bolna/create_agent.py).")
if len(sys.argv) < 2:
    sys.exit("usage: python place_call.py +91XXXXXXXXXX")

text, name, version, _ = promptstore.active(Tracer())
body = {"agent_id": agent, "recipient_phone_number": sys.argv[1],
        "user_data": {"rules": text, "prompt_version": str(version)}}
if os.getenv("BOLNA_FROM_NUMBER"):
    body["from_phone_number"] = os.getenv("BOLNA_FROM_NUMBER")
r = requests.post("https://api.bolna.ai/call", json=body, timeout=30,
                  headers={"Authorization": f"Bearer {key}"})
print(f"prompt: {name} (version {version})")
print(r.status_code, r.text)
