"""Places an outbound Bolna call that uses the prompt Langfuse calls "production".

    python place_call.py +919876543210

(The setup page does the same with a button.)
"""
import os
import sys

from dotenv import load_dotenv

load_dotenv()
from app import bolna, promptstore  # noqa: E402
from app.tracing import Tracer  # noqa: E402

agent = os.getenv("BOLNA_AGENT_ID")
if not (os.getenv("BOLNA_API_KEY") and agent):
    sys.exit("Set BOLNA_API_KEY and BOLNA_AGENT_ID in .env first (or use the setup page).")
if len(sys.argv) < 2:
    sys.exit("usage: python place_call.py +91XXXXXXXXXX")
text, name, version, _ = promptstore.active(Tracer())
print(f"prompt: {name} (version {version})")
print(bolna.place_call(sys.argv[1], text, version, agent, os.getenv("BOLNA_FROM_NUMBER")))
