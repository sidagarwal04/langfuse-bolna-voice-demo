"""Opens a free public address so Bolna can reach this laptop. No account needed.

First choice is localhost.run over ssh: its names are under a wildcard domain, so
they resolve at once. If ssh cannot reach it, a Cloudflare quick tunnel is used, but
only once public DNS knows its name: a new quick-tunnel name can stay unknown for
minutes (sometimes for good), and Bolna refuses to call an address it cannot resolve
("blocked by outbound URL policy"). TUNNEL=cloudflared or TUNNEL=localhost.run picks one.

If PUBLIC_URL is set in .env to a real address (ngrok, a named tunnel, a server),
that wins and no tunnel is started.
"""
import atexit
import os
import re
import shutil
import subprocess
import threading
import time

import requests

PROVIDERS = {  # tried in this order
    "localhost.run": {
        "url": re.compile(r"https://[a-z0-9.-]+\.lhr\.life"),
        "cmd": lambda exe, port: [exe, "-T", "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=30",
                                  "-o", "ConnectTimeout=10", "-o", "ExitOnForwardFailure=yes",
                                  "-R", f"80:127.0.0.1:{port}", "nokey@localhost.run"],
        "exe": "ssh",
    },
    "cloudflared": {
        "url": re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com"),
        "cmd": lambda exe, port: [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
        "exe": "cloudflared",
    },
}
URL = PROVIDERS["cloudflared"]["url"]
ERROR = re.compile(r"\b(ERR|error|failed|429|Too Many Requests|denied)\b", re.I)
DNS_WAIT = 30
RETRIES = 6
_state = {"state": "off", "url": None, "error": None, "provider": None, "note": None}
_proc = None


def configured_url():
    url = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
    return url if url and "example" not in url else None


def parse_url(line, provider="cloudflared"):
    m = PROVIDERS[provider]["url"].search(line)
    return m.group(0) if m else None


def resolves(host):
    """True once public DNS has the name (asked over HTTPS, so the laptop's own DNS cache does not matter)."""
    for doh in ("https://cloudflare-dns.com/dns-query", "https://dns.google/resolve"):
        try:
            j = requests.get(doh, params={"name": host, "type": "A"},
                             headers={"accept": "application/dns-json"}, timeout=5).json()
        except (requests.RequestException, ValueError):
            continue
        if j.get("Status") == 0 and any(a.get("type") == 1 for a in j.get("Answer") or []):
            return True
    return False


def _order():
    pick = (os.getenv("TUNNEL") or "auto").strip().lower()
    names = [pick] if pick in PROVIDERS else list(PROVIDERS)
    return [n for n in names if shutil.which(PROVIDERS[n]["exe"])]


def start(port, on_url=None):
    """Runs the tunnel in the background. One that fails to start is retried, one that dies mid-session
    is restarted; on_url(new_address) is called each time a new address is live."""
    if configured_url():
        _state.update(state="ready", url=configured_url(), error=None, provider="PUBLIC_URL")
        return
    if not _order():
        _state.update(state="missing", url=None,
                      error="No tunnel program found. Run: brew install cloudflared")
        return
    atexit.register(stop)
    threading.Thread(target=_supervise, args=(port, on_url), daemon=True).start()


def _run(provider, port, on_url):
    """One tunnel process. Returns (went_live, last_error)."""
    global _proc
    spec = PROVIDERS[provider]
    _state.update(state="starting", url=None, provider=provider, note=f"starting {provider}")
    _proc = subprocess.Popen(spec["cmd"](shutil.which(spec["exe"]), port), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    last_error, pending = "", None
    for line in _proc.stdout:
        url = parse_url(line, provider)
        if url and not pending:
            pending = url
            threading.Thread(target=_go_live, args=(provider, url, on_url, _proc), daemon=True).start()
        elif ERROR.search(line):
            last_error = line.strip()[-200:]
    _proc.wait()
    return _state.get("url") is not None, last_error


def _go_live(provider, url, on_url, proc):
    host = url.split("//", 1)[1]
    deadline = time.time() + DNS_WAIT
    _state.update(note=f"{url} is up; waiting for public DNS to know it")
    print(f"[tunnel] {url} is up, waiting for public DNS (up to {DNS_WAIT}s) before Bolna can call it...")
    while proc.poll() is None:
        if resolves(host):
            _state.update(state="ready", url=url, error=None, note=None)
            print(f"[tunnel] {url} ({provider})")
            if on_url:
                threading.Thread(target=on_url, args=(url,), daemon=True).start()
            return
        if time.time() > deadline and len(_order()) > 1:
            print(f"[tunnel] public DNS still does not know {host} after {DNS_WAIT}s; trying another tunnel")
            _state["dns_failed"] = provider
            proc.terminate()
            return
        time.sleep(3)


def _supervise(port, on_url):
    failures = 0
    while failures < RETRIES:
        order = _order()
        if _state.get("dns_failed") in order and len(order) > 1:
            order.remove(_state["dns_failed"])
        provider = order[0]
        live, last_error = _run(provider, port, on_url)
        if _state.get("stopping"):
            return
        _state["url"] = None
        if not live and provider == _state.get("dns_failed"):
            _state.update(state="starting", note="switching to another tunnel")
            continue  # we stopped it ourselves for slow DNS: try the next one at once
        failures = 0 if live else failures + 1
        if not live:
            _state.pop("dns_failed", None)  # the fallback did not start either: cycle through all again
        why = last_error or f"{provider} stopped before its address went live"
        print(f"[tunnel] {'dropped' if live else 'failed'}: {why}. Starting again.")
        _state.update(state="starting", error=why, note="restarting the tunnel")
        time.sleep(min(5 * 2 ** failures, 60) if failures else 2)
    _state.update(state="error", url=None,
                  error=f"The tunnel failed {RETRIES} times in a row. Last error: {_state.get('error')}")


def stop():
    _state["stopping"] = True
    if _proc and _proc.poll() is None:
        _proc.terminate()


def status():
    return {k: _state.get(k) for k in ("state", "url", "error", "provider", "note")}


def public_url():
    return configured_url() or _state["url"]
