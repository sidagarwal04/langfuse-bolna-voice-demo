"""Command line version of the setup page's Bolna step.

    python bolna/create_agent.py --dry-run     show the request, change nothing
    python bolna/create_agent.py               create the agent
    python bolna/create_agent.py --function    print the tool JSON to paste by hand

The setup page (http://localhost:8080/setup) does all of this with a button and
starts the tunnel for you. Use this only if you prefer the terminal.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
from app import bolna  # noqa: E402

url = os.getenv("PUBLIC_URL", "https://example.trycloudflare.com").rstrip("/")
token = os.getenv("TOOL_TOKEN", "change-me")
lang = os.getenv("BOLNA_LANGUAGE", "en")

if "--function" in sys.argv:
    print(json.dumps(bolna.function_def(url, token), indent=2)); sys.exit()
if "--dry-run" in sys.argv:
    print(json.dumps(bolna.agent_body(url, token, lang), indent=2)); sys.exit()
if not os.getenv("BOLNA_API_KEY"):
    sys.exit("Set BOLNA_API_KEY in .env first.")
res = bolna.create_agent(url, token, lang)
print(res)
if res.get("ok"):
    print("Put the agent_id into BOLNA_AGENT_ID in .env.")
    if not res.get("tool_sent"):
        print("Bolna did not take the tool through the API. Paste this in the agent's Tools tab:")
        print(json.dumps(bolna.function_def(url, token), indent=2))
