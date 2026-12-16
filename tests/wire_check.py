"""Points the real Langfuse SDK at a local fake server and shows what it sends.
Run: python tests/wire_check.py
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

seen = []


class H(BaseHTTPRequestHandler):
    def _go(self):
        n = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(n) if n else b""
        if self.headers.get("content-encoding") == "gzip":
            import gzip
            body = gzip.decompress(body)
        seen.append((self.command, self.path, body))
        if self.command == "GET" and "/prompts/" in self.path:
            self.send_response(404); self.send_header("content-type", "application/json"); self.end_headers()
            self.wfile.write(b'{"message":"not found"}'); return
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers()
        self.wfile.write(b'{"successes":[],"errors":[]}')
    do_GET = do_POST = do_PATCH = _go
    def log_message(self, *a): pass


srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
host = f"http://127.0.0.1:{srv.server_port}"
os.environ.update({"LANGFUSE_PUBLIC_KEY": "pk-lf-test", "LANGFUSE_SECRET_KEY": "sk-lf-test",
                   "LANGFUSE_HOST": host, "LANGFUSE_BASE_URL": host, "DEMO_TODAY": "2026-12-19",
                   "DEMO_FAKE_LLM": "1", "OTEL_BSP_SCHEDULE_DELAY": "100"})
os.environ.pop("DEMO_NO_LANGFUSE", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402

assert server.tracer.enabled, "Langfuse client should be enabled"
c = server.app.test_client()
cid = c.post("/api/call/start").get_json()["call_id"]
c.post("/api/turn", json={"call_id": cid, "text": "Move my appointment to next Tuesday."})
done = c.post("/api/call/end", json={"call_id": cid}).get_json()
server.tracer.flush()

paths = sorted({f"{m} {p.split('?')[0]}" for m, p, _ in seen})
print("requests the SDK made:"); [print("  ", p) for p in paths]
blob = b"".join(b for _, p, b in seen if "otel" in p)
for name in ("caller turn 1", "llm", "reschedule_appointment", "bolna call completed", "voice-call"):
    print(f"span/attr {name!r} in OTLP payload:", name.encode() in blob)
scores = b"".join(b for _, p, b in seen if "ingestion" in p or "score" in p)
for name in ("booking_matches_request", "bolna_status_completed"):
    print(f"score {name!r} sent:", name.encode() in scores)
print("trace id sent matches call:", done["trace_id"].encode() in blob or bytes.fromhex(done["trace_id"]) in blob)
print("trace url from SDK:", done["trace_url"])
