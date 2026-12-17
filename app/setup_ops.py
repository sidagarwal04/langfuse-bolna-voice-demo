"""Setup actions shared by the setup page and the command line scripts."""
from .config import PROMPT_NAME
from .prompts import FIXED, ORIGINAL
from .promptstore import prompt_exists


def ensure_prompts(lf, reset=True):
    """Creates the Original and Fixed prompt versions if missing and points the
    production label at Original. Safe to re-run: it also resets the demo.
    With reset=False only missing versions are created."""
    messages = []
    if not prompt_exists(lf, 1):
        lf.create_prompt(name=PROMPT_NAME, prompt=ORIGINAL, labels=["production", "original"],
                         commit_message="Original: books the date the caller says")
        messages.append("created version 1 (Original)")
    if not prompt_exists(lf, 2):
        lf.create_prompt(name=PROMPT_NAME, prompt=FIXED, labels=["fixed"],
                         commit_message="Fixed: resolve from today, ask if ambiguous, read back")
        messages.append("created version 2 (Fixed)")
    if reset:
        lf.update_prompt(name=PROMPT_NAME, version=1, new_labels=["production"])
        messages.append(f"'{PROMPT_NAME}': production points at Original (version 1)")
    return messages
