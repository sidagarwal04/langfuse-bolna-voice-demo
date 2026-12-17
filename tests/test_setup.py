import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

os.environ.update({"DEMO_TODAY": "2026-12-19", "DEMO_FAKE_LLM": "1", "DEMO_NO_LANGFUSE": "1", "DEMO_NO_BROWSER": "1"})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402
from app import bolna, envfile, tunnel  # noqa: E402


class Env(unittest.TestCase):
    def test_upsert_replaces_appends_and_keeps_comments(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / ".env"
            p.write_text("# keep me\nA=1\nB=2\n")
            envfile.upsert({"A": "9", "C": " 3 "}, path=p)
            self.assertEqual(p.read_text().splitlines(), ["# keep me", "A=9", "B=2", "C=3"])
            self.assertEqual(os.environ["C"], "3")
            with self.assertRaises(ValueError):
                envfile.upsert({"X": "a\nb"}, path=p)
        for k in ("A", "C"):
            os.environ.pop(k, None)


class Tunnel(unittest.TestCase):
    def test_parses_the_quick_tunnel_address_only(self):
        line = "INF |  https://saturn-chosen-casinos-executed.trycloudflare.com  |"
        self.assertEqual(tunnel.parse_url(line), "https://saturn-chosen-casinos-executed.trycloudflare.com")
        self.assertIsNone(tunnel.parse_url('Post "https://api.trycloudflare.com/tunnel": EOF'))
        self.assertIsNone(tunnel.parse_url("https://developers.cloudflare.com/docs"))


class Bolna(unittest.TestCase):
    def test_tool_goes_in_api_tools_with_params_keyed_by_name(self):
        body = bolna.agent_body("https://x.trycloudflare.com", "tok", "hi")
        tc = body["agent_config"]["tasks"][0]["tools_config"]
        self.assertEqual(tc["transcriber"]["language"], "hi")
        self.assertEqual(tc["api_tools"]["tools"][0]["name"], "reschedule_appointment")
        p = tc["api_tools"]["tools_params"]["reschedule_appointment"]
        self.assertEqual(p["url"], "https://x.trycloudflare.com/tool/reschedule")
        self.assertEqual(p["headers"]["Authorization"], "Bearer tok")
        self.assertEqual(body["agent_config"]["webhook_url"], "https://x.trycloudflare.com/bolna/webhook")
        self.assertNotIn("api_tools", bolna.agent_body("https://x", "t", with_tools=False)
                         ["agent_config"]["tasks"][0]["tools_config"])

    def test_llm_is_bolna_gemma_and_overridable(self):
        import os
        llm = lambda: bolna.agent_body("https://x", "t")["agent_config"]["tasks"][0]["tools_config"]["llm_agent"]["llm_config"]
        os.environ.pop("BOLNA_LLM_PROVIDER", None); os.environ.pop("BOLNA_LLM_MODEL", None)
        self.assertEqual((llm()["provider"], llm()["model"]), ("bolna", "gemma-4-26b"))
        os.environ["BOLNA_LLM_PROVIDER"], os.environ["BOLNA_LLM_MODEL"] = "p", "m"
        try:
            self.assertEqual((llm()["provider"], llm()["model"]), ("p", "m"))
        finally:
            os.environ.pop("BOLNA_LLM_PROVIDER"); os.environ.pop("BOLNA_LLM_MODEL")

    def test_falls_back_to_no_tool_when_bolna_rejects_it(self):
        def resp(code, js=None):
            m = mock.Mock(status_code=code, text="bad tool"); m.json.return_value = js or {}
            return m
        with mock.patch.object(bolna.requests, "post", side_effect=[resp(422), resp(201, {"agent_id": "a1"})]):
            r = bolna.create_agent("https://x", "t")
        self.assertEqual((r["ok"], r["agent_id"], r["tool_sent"]), (True, "a1", False))

    def test_phone_number_is_validated(self):
        self.assertFalse(bolna.place_call("98765", "r", 1, "a")["ok"])


class SetupApi(unittest.TestCase):
    def setUp(self):
        self.c = server.app.test_client()
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(envfile, "ENV_PATH", pathlib.Path(self.tmp.name) / ".env"),
                        mock.patch.dict(os.environ, {}, clear=False)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        for k in ("BOLNA_API_KEY", "TOOL_TOKEN", "BOLNA_AGENT_ID", "BOLNA_AGENT_URL", "BOLNA_LANGUAGE", "OPENAI_API_KEY"):
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def test_page_and_status(self):
        self.assertEqual(self.c.get("/setup").status_code, 200)
        s = self.c.get("/api/setup/status").get_json()
        self.assertFalse(s["keys"]["bolna"])
        self.assertIn("state", s["tunnel"])

    def test_saving_keys_writes_env_makes_a_tool_token_and_checks_bolna(self):
        with mock.patch.object(bolna, "check_key", return_value="ok"):
            r = self.c.post("/api/setup/keys", json={"bolna": "bn-123"}).get_json()
        self.assertEqual(r["checks"]["bolna"], "ok")
        text = (pathlib.Path(self.tmp.name) / ".env").read_text()
        self.assertIn("BOLNA_API_KEY=bn-123", text)
        self.assertRegex(text, r"TOOL_TOKEN=\w{24}")
        self.assertTrue(self.c.get("/api/setup/status").get_json()["keys"]["bolna"])

    def test_agent_needs_key_and_address_then_saves_id(self):
        self.assertEqual(self.c.post("/api/setup/agent", json={}).status_code, 400)
        os.environ["BOLNA_API_KEY"] = "bn-1"
        with mock.patch.object(tunnel, "public_url", return_value="https://x.trycloudflare.com"), \
             mock.patch.object(bolna, "create_agent", return_value={"ok": True, "agent_id": "ag-9", "tool_sent": True}):
            r = self.c.post("/api/setup/agent", json={"language": "hi"}).get_json()
        self.assertEqual(r["agent_id"], "ag-9")
        s = self.c.get("/api/setup/status").get_json()["agent"]
        self.assertEqual((s["id"], s["built_for"]), ("ag-9", "https://x.trycloudflare.com"))

    def test_prompts_step_asks_for_keys_first(self):
        self.assertEqual(self.c.post("/api/setup/prompts").status_code, 400)

    def test_call_needs_agent(self):
        self.assertEqual(self.c.post("/api/setup/call", json={"phone": "+919876543210"}).status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class Greet(unittest.TestCase):
    def test_agent_greets_first_once(self):
        import server
        c = server.app.test_client()
        cid = c.post("/api/call/start", json={}).get_json()["call_id"]
        a = c.post("/api/call/greet", json={"call_id": cid}).get_json()["reply"]
        b = c.post("/api/call/greet", json={"call_id": cid}).get_json()["reply"]
        self.assertEqual(a, b)
        self.assertIn("How can I help", a)
        call = server.get_call(cid, "browser", create=False)
        self.assertEqual([t["who"] for t in call.transcript], ["agent"])
        self.assertEqual(len(call.history), 1)
