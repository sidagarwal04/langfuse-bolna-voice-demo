"""One-time setup of a Cloudflare named tunnel, so Bolna always reaches this laptop at the same address.

    python setup_tunnel.py voice.yourdomain.com

Needs a domain whose DNS is on Cloudflare. It logs cloudflared in to your Cloudflare account (a browser
window opens the first time), creates a tunnel called voice-demo, points the hostname at it, and saves
CF_TUNNEL and CF_HOSTNAME to .env. After that, `python server.py` runs the tunnel by itself.
"""
import os
import shutil
import subprocess
import sys

from app import envfile

NAME = "voice-demo"


def run(*args, check=True):
    print("$ cloudflared", " ".join(args))
    return subprocess.run(["cloudflared", *args], check=check, text=True, capture_output=not check)


if len(sys.argv) != 2 or "." not in sys.argv[1]:
    sys.exit(__doc__)
host = sys.argv[1].removeprefix("https://").strip("/")
if not shutil.which("cloudflared"):
    sys.exit("cloudflared is not installed. Run: brew install cloudflared")
if not os.path.exists(os.path.expanduser("~/.cloudflared/cert.pem")):
    run("tunnel", "login")  # opens the browser: pick the domain
if NAME not in (run("tunnel", "list", check=False).stdout or ""):
    run("tunnel", "create", NAME)
run("tunnel", "route", "dns", "--overwrite-dns", NAME, host)
envfile.upsert({"CF_TUNNEL": NAME, "CF_HOSTNAME": host})
print(f"\nDone. Restart `python server.py`; Bolna will reach it at https://{host}")
