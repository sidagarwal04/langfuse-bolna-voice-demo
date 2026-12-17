"""Starts a free Cloudflare quick tunnel so Bolna can reach this laptop, and reads
the public https address from cloudflared's output. No account needed.

If PUBLIC_URL is set in .env to a real address (ngrok, a named tunnel, a server),
that wins and no tunnel is started.
"""
import atexit
import os
import re
import shutil
import subprocess
import threading

URL = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")
_state = {"state": "off", "url": None, "error": None}
_proc = None


def configured_url():
    url = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
    return url if url and "example" not in url else None


def parse_url(line):
    m = URL.search(line)
    return m.group(0) if m else None


def start(port):
    global _proc
    if configured_url():
        _state.update(state="ready", url=configured_url(), error=None)
        return
    exe = shutil.which("cloudflared")
    if not exe:
        _state.update(state="missing", url=None,
                      error="cloudflared is not installed. Run: brew install cloudflared")
        return
    _state.update(state="starting", url=None, error=None)
    _proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    atexit.register(stop)

    def pump():
        for line in _proc.stdout:
            url = parse_url(line)
            if url and not _state["url"]:
                _state.update(state="ready", url=url, error=None)
        if _state["state"] != "ready":
            _state.update(state="error", error="cloudflared stopped before it printed an address")

    threading.Thread(target=pump, daemon=True).start()


def stop():
    if _proc and _proc.poll() is None:
        _proc.terminate()


def status():
    return dict(_state)


def public_url():
    return configured_url() or _state["url"]
