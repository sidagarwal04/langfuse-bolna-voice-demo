"""Creates the two prompt versions in Langfuse and points production at Original.
Safe to re-run: it also resets the demo back to the Original prompt.
"""
import sys

from app.config import PROMPT_NAME
from app.prompts import FIXED, ORIGINAL
from app.promptstore import prompt_exists
from app.tracing import Tracer

tracer = Tracer()
if not tracer.enabled:
    sys.exit("Set LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_HOST in .env first.")
lf = tracer.lf
if not lf.auth_check():
    sys.exit("Langfuse rejected the keys. Check the keys and the host.")

if not prompt_exists(lf, 1):
    lf.create_prompt(name=PROMPT_NAME, prompt=ORIGINAL, labels=["production", "original"],
                     commit_message="Original: books the date the caller says")
    print("created version 1 (Original)")
if not prompt_exists(lf, 2):
    lf.create_prompt(name=PROMPT_NAME, prompt=FIXED, labels=["fixed"],
                     commit_message="Fixed: resolve from today, ask if ambiguous, read back")
    print("created version 2 (Fixed)")
lf.update_prompt(name=PROMPT_NAME, version=1, new_labels=["production"])
print(f"prompt '{PROMPT_NAME}': production -> Original (version 1). Fixed is version 2.")
