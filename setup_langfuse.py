"""Creates the two prompt versions in Langfuse and points production at Original.
Safe to re-run: it also resets the demo back to the Original prompt.
(The setup page at http://localhost:8080/setup does the same with a button.)
"""
import sys

from app.setup_ops import ensure_prompts
from app.tracing import Tracer

tracer = Tracer()
if not tracer.enabled:
    sys.exit("Set LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_BASE_URL in .env first.")
if not tracer.lf.auth_check():
    sys.exit("Langfuse rejected the keys. Check the keys and the host.")
print("\n".join(ensure_prompts(tracer.lf)))
