"""Saves settings to .env (and into this running process) so the setup page can
configure the demo without anyone editing files."""
import os
import pathlib

ENV_PATH = pathlib.Path(__file__).resolve().parent.parent / ".env"


def upsert(updates, path=None):
    path = pathlib.Path(path or ENV_PATH)
    clean = {}
    for key, value in updates.items():
        value = (value or "").strip()
        if "\n" in value or "\r" in value:
            raise ValueError(f"{key} must be a single line")
        clean[key] = value
    lines = path.read_text().splitlines() if path.exists() else []
    seen = set()
    for i, line in enumerate(lines):
        name = line.split("=", 1)[0].strip()
        if name in clean and not line.lstrip().startswith("#"):
            lines[i] = f"{name}={clean[name]}"
            seen.add(name)
    for key, value in clean.items():
        if key not in seen:
            lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    os.environ.update(clean)
    return path
