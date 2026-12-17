import os
import pathlib
import sys
import tempfile
import time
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

    def test_saving_keys_writes_env_and_checks_bolna(self):
        with mock.patch.object(bolna, "check_key", return_value="ok"):
            r = self.c.post("/api/setup/keys", json={"bolna": "bn-123"}).get_json()
        self.assertEqual(r["checks"]["bolna"], "ok")
        text = (pathlib.Path(self.tmp.name) / ".env").read_text()
        self.assertIn("BOLNA_API_KEY=bn-123", text)
        self.assertNotIn("TOOL_TOKEN", text)
        self.assertTrue(self.c.get("/api/setup/status").get_json()["keys"]["bolna"])

    def test_agent_needs_key_and_address_then_saves_id(self):
        self.assertEqual(self.c.post("/api/setup/agent", json={}).status_code, 400)
        os.environ["BOLNA_API_KEY"] = "bn-1"
        with mock.patch.object(tunnel, "public_url", return_value="https://x.trycloudflare.com"), \
             mock.patch.object(bolna, "create_agent", return_value={"ok": True, "agent_id": "ag-9", "tool_sent": True, "inherited": True, "settings": {"llm": "bolna / g", "voice": "sarvam / Priya", "transcriber": "sarvam / saaras:v4"}}):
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


class Voice(unittest.TestCase):
    def setUp(self):
        import os
        self.env = {k: os.environ.pop(k, None) for k in
                    ("BOLNA_TTS_PROVIDER", "BOLNA_TTS_MODEL", "BOLNA_TTS_VOICE_ID", "BOLNA_TTS_VOICE_NAME")}

    def tearDown(self):
        import os
        for k, v in self.env.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v

    def test_default_voice_is_unchanged(self):
        s = bolna.synthesizer()
        self.assertEqual((s["provider"], s["provider_config"]["model"]), ("elevenlabs", "eleven_v4_turbo"))

    def test_picked_voice_goes_into_the_agent(self):
        import os
        os.environ.update(BOLNA_TTS_PROVIDER="sarvam", BOLNA_TTS_MODEL="bulbul:v3",
                          BOLNA_TTS_VOICE_ID="v1", BOLNA_TTS_VOICE_NAME="Meera")
        syn = bolna.agent_body("https://x", "t")["agent_config"]["tasks"][0]["tools_config"]["synthesizer"]
        self.assertEqual(syn["provider"], "sarvam")
        self.assertEqual(syn["provider_config"], {"voice": "Meera", "voice_id": "v1", "model": "bulbul:v3"})

    def test_options_and_voices_parse_bolna_shapes(self):
        from unittest import mock
        class R:
            status_code = 200
            def __init__(s, j): s._j = j
            def json(s): return s._j
        providers = {"providers": [
            {"id": "p1", "name": "Sarvam", "slug": "sarvam", "is_supported": True, "models": [
                {"id": "m1", "model_id": "bulbul:v3", "display_name": "Bulbul v3", "is_supported": True},
                {"id": "m2", "model_id": "old", "is_deprecated": True}]},
            {"id": "p2", "name": "Nope", "slug": "nope", "is_supported": False, "models": []}]}
        voices = {"items": [{"voice_id": "v1", "name": "Meera", "gender": "female", "preview_url": "http://a"}]}
        with mock.patch("app.bolna.requests.get", side_effect=[R(providers), R(voices)]) as g:
            o = bolna.tts_options("kn")
            v = bolna.tts_voices("kn", "p1", "m1")
        self.assertEqual([p["slug"] for p in o["providers"]], ["sarvam"])
        self.assertEqual([m["model_id"] for m in o["providers"][0]["models"]], ["bulbul:v3"])
        self.assertEqual(v["voices"][0]["voice_id"], "v1")
        self.assertEqual(g.call_args.kwargs["params"]["provider_id"], "p1")

    def test_voice_endpoints_need_a_bolna_key_and_a_full_choice(self):
        import os, server
        c = server.app.test_client()
        key = os.environ.pop("BOLNA_API_KEY", None)
        try:
            self.assertEqual(c.get("/api/setup/tts").status_code, 400)
        finally:
            if key: os.environ["BOLNA_API_KEY"] = key
        self.assertEqual(c.post("/api/setup/voice", json={"provider": "x"}).status_code, 400)


class Resilient(unittest.TestCase):
    def test_expired_key_falls_back_to_simulated_instead_of_crashing(self):
        from app.llm import ResilientModel
        class Dead:
            name = "gpt-x"
            def chat(self, m): raise RuntimeError("401 Your API key has expired")
        m = ResilientModel(Dead())
        self.assertEqual(m.name, "gpt-x")
        out = m.chat([{"role": "system", "content": "Book the date the caller says."},
                      {"role": "user", "content": "move my appointment to next Tuesday"}])
        self.assertIn("RuntimeError", m.error)
        self.assertTrue(out["tool_calls"] or out["content"])
        self.assertIn("failed", m.name)


class Languages(unittest.TestCase):
    def test_hindi_call_gets_hindi_greeting_and_replies(self):
        import server
        c = server.app.test_client()
        cid = c.post("/api/call/start", json={}).get_json()["call_id"]
        g = c.post("/api/call/greet", json={"call_id": cid, "lang": "hi-IN"}).get_json()["reply"]
        self.assertIn("नमस्ते", g)
        r = c.post("/api/turn", json={"call_id": cid, "text": "मेरी अपॉइंटमेंट मंगलवार को कर दो", "lang": "hi-IN"}).get_json()
        self.assertRegex(r["reply"], "[\u0900-\u097F]")
        self.assertNotRegex(r["reply"], "Done|Sure")

    def test_native_script_day_words_resolve_and_stay_ambiguous(self):
        import datetime as dt
        from app.dates import is_ambiguous, reference_resolve
        today = dt.date(2026, 12, 17)
        self.assertEqual(reference_resolve("कल", today), dt.date(2026, 12, 18))
        self.assertEqual(reference_resolve("परसों", today), dt.date(2026, 12, 19))
        self.assertTrue(is_ambiguous("कल"))
        self.assertEqual(reference_resolve("ನಾಳೆ", today), dt.date(2026, 12, 18))

    def test_bolna_agent_speaks_the_chosen_language(self):
        b = bolna.agent_body("https://x", "t", "hi")["agent_config"]
        self.assertIn("नमस्ते", b["agent_welcome_message"])
        prompt = bolna.agent_body("https://x", "t", "hi")["agent_prompts"]["task_1"]["system_prompt"]
        self.assertTrue(prompt.startswith("{rules}"))
        self.assertNotIn("Speak only in", prompt)

    def test_agent_switches_between_english_hindi_and_kannada_on_its_own(self):
        tc = bolna.agent_body("https://x", "t")["agent_config"]["tasks"][0]["tools_config"]
        ml = tc["multilingual_config"]
        self.assertTrue(ml["enabled"])
        self.assertEqual(ml["active_language"], "en")
        self.assertEqual(ml["language_switch_trigger"], "requested_or_auto_detected")
        self.assertEqual(set(ml["languages"]), {"en", "hi", "kn"})
        hi = ml["languages"]["hi"]
        self.assertTrue(hi["system_prompt"].startswith("{rules}"))  # the Langfuse rules still reach a Hindi turn
        self.assertIn("Devanagari", hi["system_prompt"])
        self.assertEqual(hi["transcriber"]["language"], "hi")
        self.assertIn("नमस्ते", hi["welcome_message"])
        wait = tc["api_tools"]["tools"][0]["pre_call_message"]
        self.assertEqual(set(wait), {"en", "hi", "kn"})

    def test_a_one_language_sarvam_voice_is_swapped_for_one_that_speaks_the_slot(self):
        v4 = {"provider": "sarvam", "provider_config": {"model": "bulbul:v4-flash", "voice_id": "simran_en_sales",
                                                        "voice": "Simran", "language": "en"}}
        self.assertEqual(bolna.voice_for(v4, "en")["provider_config"]["voice_id"], "simran_en_sales")
        hi = bolna.voice_for(v4, "hi")["provider_config"]
        self.assertEqual((hi["model"], hi["voice_id"], hi["language"]), ("bulbul:v3", "priya", "hi"))
        self.assertEqual(v4["provider_config"]["language"], "en")  # the base voice is not changed in place

    def test_non_sarvam_ears_get_sarvam_for_indian_languages(self):
        deepgram = {"provider": "deepgram", "model": "nova-3", "language": "en"}
        self.assertEqual(bolna.ears_for(deepgram, "en"), {"language": "en"})
        self.assertEqual(bolna.ears_for(deepgram, "hi")["provider"], "sarvam")
        self.assertEqual(bolna.ears_for({"provider": "sarvam"}, "kn"), {"language": "kn"})


class Token(unittest.TestCase):
    def test_placeholder_token_is_replaced(self):
        import os, server
        for bad in ("change-me", "change_me", "CHANGE_ME", ""):
            os.environ["TOOL_TOKEN"] = bad
            t = server.tool_token()
            self.assertNotIn("change", t.lower())
            self.assertGreaterEqual(len(t), 16)
        keep = "abc123def456abc123def456"
        os.environ["TOOL_TOKEN"] = keep
        self.assertEqual(server.tool_token(), keep)

    def test_token_comes_from_the_bolna_key_so_it_survives_restarts(self):
        import os, server
        os.environ.pop("TOOL_TOKEN", None)
        os.environ["BOLNA_API_KEY"] = "bn-aaa"
        a, again = server.tool_token(), server.tool_token()
        os.environ["BOLNA_API_KEY"] = "bn-bbb"
        self.assertEqual(a, again)
        self.assertNotEqual(a, server.tool_token())
        os.environ.pop("BOLNA_API_KEY")

    def test_tool_endpoint_rejects_a_wrong_token(self):
        import os, server
        os.environ.pop("TOOL_TOKEN", None); os.environ["BOLNA_API_KEY"] = "bn-aaa"
        c = server.app.test_client()
        body = {"date_text": "x", "call_sid": "c1"}
        self.assertEqual(c.post("/tool/reschedule", json=body, headers={"Authorization": "Bearer nope"}).status_code, 401)
        ok = c.post("/tool/reschedule", json=body, headers={"Authorization": f"Bearer {server.tool_token()}"})
        self.assertEqual(ok.status_code, 200)
        os.environ.pop("BOLNA_API_KEY")


class AutoGreeting(unittest.TestCase):
    def test_auto_mode_greets_in_english_and_hindi(self):
        import server
        c = server.app.test_client()
        cid = c.post("/api/call/start", json={}).get_json()["call_id"]
        g = c.post("/api/call/greet", json={"call_id": cid, "lang": "auto"}).get_json()["reply"]
        self.assertIn("How can I help", g)
        self.assertIn("नमस्ते", g)
        self.assertEqual(server.get_call(cid, "browser", create=False).language, "en")


class Dashboard(unittest.TestCase):
    DASH = {"agent_config": {"tasks": [{"tools_config": {
        "llm_agent": {"agent_type": "simple_llm_agent", "llm_config": {"provider": "bolna", "model": "gemma-4-26b-exact"}},
        "synthesizer": {"provider": "sarvam", "provider_config": {"voice": "Priya", "voice_id": "v9", "model": "bulbul:v3"}},
        "transcriber": {"provider": "sarvam", "model": "saaras:v4", "language": "en"},
        "input": {"provider": "plivo"}}}]}}

    def setUp(self):
        import os
        self.saved = {k: os.environ.pop(k, None) for k in
                      ("BOLNA_LLM_PROVIDER", "BOLNA_LLM_MODEL", "BOLNA_TTS_PROVIDER", "BOLNA_API_KEY")}
        os.environ["BOLNA_API_KEY"] = "bn-t"

    def tearDown(self):
        import os
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v

    def test_reads_only_model_voice_and_transcriber_from_the_dashboard_agent(self):
        got = bolna.dashboard_settings(self.DASH)
        self.assertEqual(set(got), {"llm_agent", "synthesizer", "transcriber"})
        self.assertEqual(bolna.dashboard_settings({"nonsense": 1}), {})
        self.assertEqual(bolna.dashboard_settings(None), {})

    def test_new_agent_keeps_dashboard_choices_and_our_tool(self):
        from unittest import mock
        class R:
            status_code = 201
            def json(s): return {"agent_id": "new-1", "state": "created"}
        sent = []
        with mock.patch.object(bolna, "get_agent", return_value=self.DASH), \
             mock.patch("app.bolna.requests.post", side_effect=lambda u, json, **k: (sent.append(json), R())[1]):
            res = bolna.create_agent("https://x", "tok", "en", inherit_from="old-1")
        tc = sent[0]["agent_config"]["tasks"][0]["tools_config"]
        self.assertEqual(tc["llm_agent"]["llm_config"]["model"], "gemma-4-26b-exact")
        self.assertEqual(tc["transcriber"]["model"], "saaras:v4")
        self.assertIn("api_tools", tc)
        self.assertTrue(res["inherited"])
        self.assertEqual(res["settings"]["voice"], "sarvam / Priya")

    def test_falls_back_to_defaults_when_bolna_rejects_the_copied_settings(self):
        from unittest import mock
        class R:
            def __init__(s, c): s.status_code = c; s.text = "bad"
            def json(s): return {"agent_id": "new-2"}
        replies = iter([R(422), R(422), R(201)])
        with mock.patch.object(bolna, "get_agent", return_value=self.DASH), \
             mock.patch("app.bolna.requests.post", side_effect=lambda *a, **k: next(replies)):
            res = bolna.create_agent("https://x", "tok", "en", inherit_from="old-1")
        self.assertTrue(res["ok"])
        self.assertFalse(res["inherited"])

    def test_env_override_beats_the_dashboard(self):
        import os
        os.environ["BOLNA_LLM_MODEL"] = "forced"
        tc = bolna.agent_body("https://x", "t", inherit=bolna.dashboard_settings(self.DASH))["agent_config"]["tasks"][0]["tools_config"]
        self.assertEqual(tc["llm_agent"]["llm_config"]["model"], "forced")


class SarvamStt(unittest.TestCase):
    def setUp(self):
        import os
        self.key = os.environ.pop("SARVAM_API_KEY", None)

    def tearDown(self):
        import os
        os.environ.pop("SARVAM_API_KEY", None)
        if self.key: os.environ["SARVAM_API_KEY"] = self.key

    def test_needs_a_key_and_audio(self):
        import io, os, server
        c = server.app.test_client()
        self.assertEqual(c.post("/api/stt", data={}).status_code, 400)
        os.environ["SARVAM_API_KEY"] = "sk-test"
        self.assertEqual(c.post("/api/stt", data={}).status_code, 400)

    def test_sends_audio_to_sarvam_with_auto_detect_and_returns_language(self):
        import io, os, server
        from unittest import mock
        os.environ["SARVAM_API_KEY"] = "sk-test"
        class R:
            status_code = 200
            def json(s): return {"transcript": "ನಾಳೆ ಬೇಕು", "language_code": "kn-IN"}
        with mock.patch("server.requests.post", return_value=R()) as post:
            r = server.app.test_client().post("/api/stt", data={"audio": (io.BytesIO(b"RIFFxxxx"), "speech.wav")},
                                              content_type="multipart/form-data").get_json()
        self.assertEqual(r, {"transcript": "ನಾಳೆ ಬೇಕು", "language_code": "kn-IN"})
        kw = post.call_args.kwargs
        self.assertEqual(kw["data"]["language_code"], "unknown")
        self.assertEqual(kw["headers"]["api-subscription-key"], "sk-test")
        self.assertEqual(post.call_args.args[0], "https://api.sarvam.ai/speech-to-text")

    def test_sarvam_errors_come_back_readable(self):
        import io, os, server
        from unittest import mock
        os.environ["SARVAM_API_KEY"] = "sk-test"
        class R:
            status_code = 403; text = "invalid key"
        with mock.patch("server.requests.post", return_value=R()):
            res = server.app.test_client().post("/api/stt", data={"audio": (io.BytesIO(b"x"), "s.wav")},
                                                content_type="multipart/form-data")
        self.assertEqual(res.status_code, 502)
        self.assertIn("403", res.get_json()["error"])

    def test_auto_greeting_adds_kannada_only_with_a_sarvam_key(self):
        import os, server
        c = server.app.test_client()
        os.environ["SARVAM_API_KEY"] = "sk-test"
        cid = c.post("/api/call/start", json={}).get_json()["call_id"]
        g = c.post("/api/call/greet", json={"call_id": cid, "lang": "auto"}).get_json()["reply"]
        self.assertIn("ನಮಸ್ಕಾರ", g)


class PromoteAndBlind(unittest.TestCase):
    def test_prompt_carries_the_current_time_next_to_the_date(self):
        import datetime as dt
        from app import promptstore
        fake = dt.datetime(2026, 12, 19, 21, 5, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30), "IST"))
        with mock.patch.object(promptstore, "now", return_value=fake):
            text = promptstore._compile("Today is {{today}} ({{weekday}}).\nRules")
            self.assertTrue(text.startswith("Today is 2026-12-19 (Saturday). The time now is 9:05 PM IST. "
                                            "Tomorrow is Sunday 20 December (रविवार); the day after tomorrow is "
                                            "Monday 21 December (सोमवार). The next days are: Sunday 20 December (रविवार),"))
            self.assertTrue(text.endswith("Sunday 27 December (रविवार). Always take weekdays from this list.\nRules"))
            self.assertNotIn("2026-12-20", text)  # no ISO dates the Original prompt could copy
            self.assertIn("The time now is 9:05 PM IST.", promptstore._compile("No date line"))

    def test_preview_shows_the_fixed_prompt_and_marks_what_changes(self):
        c = server.app.test_client()
        p = c.get("/api/prompt/preview?to=fixed").get_json()
        self.assertEqual(p["name"], "Fixed")
        self.assertTrue(p["text"].strip())
        self.assertTrue(any(l["new"] for l in p["lines"]), "Fixed must differ from Original")
        same = c.get("/api/prompt/preview?to=" + p["active"].lower()).get_json()
        self.assertFalse(any(l["new"] for l in same["lines"]))

    def test_a_call_with_langfuse_off_is_flagged_blind_and_has_no_link(self):
        c = server.app.test_client()
        off = c.post("/api/call/start", json={"langfuse": False}).get_json()["call_id"]
        on = c.post("/api/call/start", json={"langfuse": True}).get_json()["call_id"]
        self.assertTrue(c.get(f"/api/call/{off}").get_json()["blind"])
        self.assertFalse(c.get(f"/api/call/{on}").get_json()["blind"])
        self.assertTrue(server.get_call(on, "browser", create=False).record)

    def test_state_reports_whether_langfuse_keys_exist(self):
        s = server.app.test_client().get("/api/state").get_json()
        self.assertIn("langfuse", s)


class SmallTalk(unittest.TestCase):
    def reply(self, lang, text, fixed=False):
        from app.llm import SimulatedModel
        from app.prompts import FIXED, ORIGINAL
        sysm = (FIXED if fixed else ORIGINAL) + f"\nCALLER_LANGUAGE: {lang}"
        return SimulatedModel().chat([{"role": "system", "content": sysm}, {"role": "user", "content": text}])["content"]

    def test_who_are_you_gets_an_introduction_not_a_bare_which_day(self):
        for lang, q in (("en", "who is this?"), ("hi", "मुझे क्या करना है? आप कौन बोल रहे हैं?"), ("kn", "ನೀವು ಯಾರು?")):
            for fixed in (False, True):
                self.assertIn(i18n_say(lang, "intro"), self.reply(lang, q, fixed))

    def test_a_request_without_a_day_still_asks_which_day(self):
        self.assertEqual(self.reply("en", "I want to move my appointment"), i18n_say("en", "which_day"))
        self.assertEqual(self.reply("hi", "मुझे अपॉइंटमेंट बदलनी है", True), i18n_say("hi", "which_day"))


def i18n_say(lang, key):
    from app import i18n
    return i18n.say(lang, key)


class WebCall(unittest.TestCase):
    def setUp(self):
        self.c = server.app.test_client()
        self.env = mock.patch.dict(os.environ, {"BOLNA_API_KEY": "bn-test", "BOLNA_AGENT_ID": "agent-1"})
        self.env.start()
        server.WEB.clear()

    def tearDown(self):
        self.env.stop()

    def test_needs_the_agent_first(self):
        with mock.patch.dict(os.environ, {"BOLNA_AGENT_ID": ""}):
            self.assertEqual(self.c.post("/api/web/session", json={}).status_code, 400)

    def test_session_is_minted_with_the_active_prompt_and_language(self):
        seen = {}

        class R:
            status_code = 200
            text = "{}"
            def json(self): return {"session": "abc"}

        def post(url, json=None, headers=None, timeout=None):
            seen.update(url=url, body=json, auth=headers["Authorization"])
            return R()

        with mock.patch.object(server.requests, "post", post):
            r = self.c.post("/api/web/session", json={"user_data": {"lang": "hi", "lf": False}})
        self.assertEqual(r.get_json(), {"session": "abc"})
        self.assertTrue(seen["url"].endswith("/web-call/session"))
        self.assertEqual(seen["auth"], "Bearer bn-test")
        self.assertEqual(seen["body"]["agent_id"], "agent-1")
        self.assertEqual(seen["body"]["agent_data"], {"language": "hi"})
        self.assertIn("Maya", seen["body"]["user_data"]["rules"])
        self.assertIn(seen["body"]["user_data"]["prompt_version"], ("1", "2"))
        self.assertFalse(server.WEB["record"])

    def test_default_language_sends_no_agent_data_and_bolna_errors_pass_through(self):
        class R:
            status_code = 400
            text = "bad"
            def json(self): return {"message": "language not configured"}

        sent = []
        with mock.patch.object(server.requests, "post", lambda *a, **k: sent.append(k["json"]) or R()):
            r = self.c.post("/api/web/session", json={"user_data": {"lang": ""}})
        self.assertNotIn("agent_data", sent[0])
        self.assertEqual((r.status_code, r.get_json()["message"]), (400, "language not configured"))
        self.assertNotIn("t", server.WEB)  # a failed mint does not arm the recording flag

    def test_info_reads_brain_voice_and_ears_from_the_dashboard(self):
        agent = {"agent_config": {"tasks": [{"tools_config": {
            "llm_agent": {"llm_config": {"provider": "bolna", "model": "Gemma 4 26B"}},
            "synthesizer": {"provider": "sarvam", "provider_config": {"voice": "Priya"}},
            "transcriber": {"provider": "sarvam", "model": "saaras:v4"}}}]}}
        with mock.patch.object(server.bolna, "get_agent", return_value=agent):
            i = self.c.get("/api/web/info").get_json()
        self.assertEqual(i["settings"]["llm"], "bolna / Gemma 4 26B")
        self.assertEqual(i["settings"]["transcriber"], "sarvam / saaras:v4")

    def test_first_bolna_call_after_a_web_session_follows_the_page_switch(self):
        server.WEB.update(t=time.time(), record=False, used=False)
        a = server.get_call("web-x1", "bolna")
        b = server.get_call("web-x2", "bolna")
        self.assertFalse(a.record)
        self.assertTrue(b.record)  # one web call, one flag: a later phone call is traced as usual
        self.assertEqual(self.c.get("/api/web/call").get_json()["call"]["id"], "web-x2")

    def test_webhook_transcript_text_becomes_the_dashboard_transcript(self):
        call = server.get_call("web-x3", "bolna")
        server.finish_call(call, {"status": "completed", "transcript": "assistant: Hello\nuser: kal\nassistant: Done"})
        self.assertEqual([t["who"] for t in call.transcript], ["agent", "caller", "agent"])


class Repoint(unittest.TestCase):
    OLD, NEW = "https://old-one.trycloudflare.com", "https://new-two.trycloudflare.com"
    ENGLISH_WAIT = "Just give me a moment, I'll be back with you."

    def agent(self, url=None):
        url = url or self.OLD
        return {"agent_config": {"webhook_url": url + "/bolna/webhook", "agent_name": "keep me",
                                 "tasks": [{"tools_config": {
                                     "llm_agent": {"llm_config": {"provider": "sarvam", "model": "sarvam-105b-conversations"}},
                                     "api_tools": {"tools": [{"name": "reschedule_appointment", "pre_call_message": self.ENGLISH_WAIT}],
                                                   "tools_params": {"reschedule_appointment": {"url": url + "/tool/reschedule"}}}}}]},
                "agent_prompts": {"task_1": {"system_prompt": "{rules}"}}}

    def test_old_address_is_swapped_everywhere_and_dashboard_settings_survive(self):
        put = {}

        class R:
            status_code = 200
            text = ""

        def fake_put(url, json=None, headers=None, timeout=None):
            put.update(url=url, body=json); return R()

        reads = [self.agent(), self.agent(self.NEW)]  # before the update, and after it
        with mock.patch.object(bolna, "get_agent", side_effect=reads), mock.patch.object(bolna.requests, "put", fake_put):
            res = bolna.repoint_agent("a1", self.NEW)
        self.assertTrue(res["ok"] and res["changed"])
        text = __import__("json").dumps(put["body"])
        self.assertNotIn("old-one", text)
        self.assertEqual(text.count("new-two"), 2)
        self.assertNotIn(self.ENGLISH_WAIT, text)
        self.assertIn("sarvam-105b-conversations", text)
        self.assertEqual(put["body"]["agent_config"]["agent_name"], "keep me")
        self.assertTrue(put["body"]["agent_config"]["tasks"][0]["tools_config"]["multilingual_config"]["enabled"])

    def test_a_webhook_on_any_host_is_pointed_here(self):
        a = self.agent(self.NEW)
        a["agent_config"]["webhook_url"] = "https://example.ngrok.app/bolna/webhook"
        self.assertIn("https://example.ngrok.app", bolna.agent_addresses(a))
        put = {}

        class R:
            status_code = 200
            text = ""

        with mock.patch.object(bolna, "get_agent", side_effect=[a, self.agent(self.NEW)]), \
                mock.patch.object(bolna.requests, "put", lambda u, json=None, **k: put.update(body=json) or R()):
            self.assertTrue(bolna.repoint_agent("a1", self.NEW)["ok"])
        self.assertEqual(put["body"]["agent_config"]["webhook_url"], self.NEW + "/bolna/webhook")

    def test_a_prompt_rewritten_in_the_dashboard_is_put_back(self):
        a = self.agent(self.NEW)
        a["agent_prompts"]["task_1"]["system_prompt"] = "# Role\nFrom the source, no definition given: {rules}. never say them."
        put = {}

        class R:
            status_code = 200
            text = ""

        with mock.patch.object(bolna, "get_agent", side_effect=[a, self.agent(self.NEW)]), \
                mock.patch.object(bolna.requests, "put", lambda u, json=None, **k: put.update(body=json) or R()):
            bolna.repoint_agent("a1", self.NEW)
        self.assertEqual(put["body"]["agent_prompts"]["task_1"]["system_prompt"], bolna.system_prompt())

    def test_nothing_is_sent_when_the_agent_already_points_here(self):
        a = self.agent(self.NEW)
        bolna.tune(a["agent_config"], self.NEW)
        a["agent_prompts"]["task_1"]["system_prompt"] = bolna.system_prompt()
        with mock.patch.object(bolna, "get_agent", return_value=a), \
                mock.patch.object(bolna.requests, "put", side_effect=AssertionError("must not PUT")):
            self.assertFalse(bolna.repoint_agent("a1", self.NEW)["changed"])

    def test_unknown_agent_shape_is_not_written_back(self):
        with mock.patch.object(bolna, "get_agent", return_value={"weird": 1}), \
                mock.patch.object(bolna.requests, "put", side_effect=AssertionError("must not PUT")):
            self.assertFalse(bolna.repoint_agent("a1", self.NEW)["ok"])

    def test_page_is_told_when_the_agent_points_at_an_old_address(self):
        with mock.patch.dict(os.environ, {"BOLNA_API_KEY": "bn-t", "BOLNA_AGENT_ID": "a1"}), \
                mock.patch.object(server.tunnel, "public_url", return_value=self.NEW), \
                mock.patch.object(server.bolna, "get_agent", return_value=self.agent()), \
                mock.patch.object(server.requests, "get", side_effect=server.requests.ConnectionError()):
            a = server.app.test_client().get("/api/web/info").get_json()["address"]
        self.assertEqual((a["ok"], a["problem"]), (False, "stale"))
        self.assertEqual(a["old"], [self.OLD])

    def test_tool_has_no_english_filler(self):
        self.assertNotIn("pre_call_message", bolna.function_def("https://x.example", "t"))
        self.assertNotIn("pre_call_message", bolna.api_tools("https://x.example", "t")["tools"][0])

    def flat(self, url):
        """The shape Bolna's GET returns: tasks and agent_prompts at the top level, no agent_config wrapper."""
        a = self.agent(url)
        flat = dict(a["agent_config"], id="a1", agent_status="processed", created_at="x", updated_at="y")
        flat["agent_prompts"] = a["agent_prompts"]
        return flat

    def test_bolnas_flat_agent_shape_is_wrapped_for_the_update(self):
        put = {}

        class R:
            status_code = 200
            text = ""

        def fake_put(url, json=None, headers=None, timeout=None):
            put["body"] = json; return R()

        reads = [self.flat(self.OLD), self.flat(self.NEW)]
        with mock.patch.object(bolna, "get_agent", side_effect=reads), mock.patch.object(bolna.requests, "put", fake_put):
            res = bolna.repoint_agent("a1", self.NEW)
        self.assertTrue(res["ok"])
        self.assertEqual(set(put["body"]), {"agent_config", "agent_prompts"})
        cfg = put["body"]["agent_config"]
        for gone in ("id", "agent_status", "created_at", "updated_at", "agent_prompts"):
            self.assertNotIn(gone, cfg)
        self.assertEqual(cfg["agent_name"], "keep me")
        self.assertNotIn("old-one", __import__("json").dumps(put["body"]))

    def test_an_update_that_does_not_stick_is_reported_not_trusted(self):
        class R:
            status_code = 200
            text = ""

        reads = [self.flat(self.OLD), self.flat(self.OLD)]
        with mock.patch.object(bolna, "get_agent", side_effect=reads), mock.patch.object(bolna.requests, "put", lambda *a, **k: R()):
            res = bolna.repoint_agent("a1", self.NEW)
        self.assertFalse(res["ok"])


class SelfHealing(unittest.TestCase):
    def test_agent_is_pointed_at_the_new_address_before_a_web_call_and_only_once(self):
        calls = []
        env = {"BOLNA_API_KEY": "bn-t", "BOLNA_AGENT_ID": "a1", "BOLNA_AGENT_URL": "https://old.trycloudflare.com"}

        class R:
            status_code = 200
            text = "{}"
            def json(self): return {"s": 1}

        with mock.patch.dict(os.environ, env), \
                mock.patch.object(server.tunnel, "public_url", return_value="https://new.trycloudflare.com"), \
                mock.patch.object(server.bolna, "repoint_agent", lambda a, u, t=None: calls.append(u) or {"ok": True}), \
                mock.patch.object(server.envfile, "upsert"), \
                mock.patch.object(server.requests, "post", lambda *a, **k: R()):
            c = server.app.test_client()
            c.post("/api/web/session", json={})
            c.post("/api/web/session", json={})
            self.assertEqual(os.environ["BOLNA_AGENT_URL"], "https://new.trycloudflare.com")
        self.assertEqual(calls, ["https://new.trycloudflare.com"])

    def test_page_has_no_setup_link_or_presenter_notes(self):
        html = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui", "index.html"), encoding="utf-8").read()
        self.assertNotIn('href="/setup"', html)
        self.assertNotIn("Bolna dashboard", html)


class Migration(unittest.TestCase):
    NEW = "https://new-two.trycloudflare.com"

    def agent(self):
        return {"agent_config": {"agent_name": "x", "tasks": [{"tools_config": {"api_tools": {
                    "tools": [{"name": "reschedule_appointment"}],
                    "tools_params": {"reschedule_appointment": {"url": self.NEW + "/tool/reschedule",
                                                                "headers": {"Authorization": "Bearer stale"}},
                                     "someone_elses_tool": {"url": "https://crm.example.com/x",
                                                            "headers": {"Authorization": "Bearer theirs"}}}}}}]},
                "agent_prompts": {"task_1": {"system_prompt": "{rules}\n\nSpeak only in English for the whole call, including the first reply."}}}

    def test_old_prompt_line_and_stale_token_are_fixed_without_touching_other_tools(self):
        put = {}

        class R:
            status_code = 200
            text = ""

        fixed = {"agent_config": {"tasks": []}}
        with mock.patch.object(bolna, "get_agent", side_effect=[self.agent(), self.agent()]), \
                mock.patch.object(bolna.requests, "put", lambda u, json=None, **k: put.update(body=json) or R()):
            res = bolna.repoint_agent("a1", self.NEW, "tok123")
        text = __import__("json").dumps(put["body"])
        self.assertNotIn("Speak only in", text)
        self.assertEqual(put["body"]["agent_prompts"]["task_1"]["system_prompt"], bolna.system_prompt())
        params = put["body"]["agent_config"]["tasks"][0]["tools_config"]["api_tools"]["tools_params"]
        self.assertEqual(params["reschedule_appointment"]["headers"]["Authorization"], "Bearer tok123")
        self.assertEqual(params["someone_elses_tool"]["headers"]["Authorization"], "Bearer theirs")

    def test_transcript_comes_from_bolna_when_the_webhook_never_arrives(self):
        server.CALLS.clear()
        server.WEB.clear()
        server.WEB.update(t=time.time() - 60, record=True, used=True)
        ex = {"id": "exec-9", "status": "completed", "error_message": "", "agent_llm_error": None,
              "termination_reason": "agent_llm_error", "transcript": "assistant: Hello\nuser: kal"}
        with mock.patch.dict(os.environ, {"BOLNA_API_KEY": "bn-t", "BOLNA_AGENT_ID": "a1"}), \
                mock.patch.object(server.bolna, "latest_execution", return_value=ex):
            r = server.app.test_client().get("/api/web/call").get_json()
        self.assertEqual(r["call"]["id"], "exec-9")
        self.assertEqual([t["who"] for t in r["call"]["transcript"]], ["agent", "caller"])
        self.assertIn("agent_llm_error", r["ended"])

    def test_a_call_still_in_progress_is_not_reported_early(self):
        server.CALLS.clear()
        server.WEB.clear()
        server.WEB.update(t=time.time() - 60, record=True, used=True)
        with mock.patch.dict(os.environ, {"BOLNA_API_KEY": "bn-t", "BOLNA_AGENT_ID": "a1"}), \
                mock.patch.object(server.bolna, "latest_execution", return_value={"id": "e", "status": "in-progress"}):
            self.assertIsNone(server.app.test_client().get("/api/web/call").get_json()["call"])


class WebCallIds(unittest.TestCase):
    def test_bolna_placeholders_are_not_call_ids(self):
        for v in (None, "", "None", "null", "{call_sid}", "%(call_sid)s"):
            self.assertIsNone(server.real_id(v))
        self.assertEqual(server.real_id("CA123"), "CA123")

    def test_tool_calls_of_one_web_call_land_on_one_call_and_the_next_web_call_gets_its_own(self):
        server.CALLS.clear()
        h = {"Authorization": f"Bearer {server.tool_token()}"}
        c = server.app.test_client()
        ids = []
        for _ in range(2):
            server.WEB.clear()
            server.WEB.update(t=time.time(), record=True, used=False)
            for _ in range(2):
                c.post("/tool/reschedule", headers=h, json={"date_text": "kal", "call_sid": "None", "prompt_version": "1"})
            ids.append(sorted(server.CALLS))
        self.assertEqual(len(ids[0]), 1)
        self.assertEqual(len(ids[1]), 2)
        self.assertTrue(all(i.startswith("web-") for i in ids[1]))


class TunnelDns(unittest.TestCase):
    def test_a_name_counts_as_live_only_when_public_dns_answers(self):
        from app import tunnel

        class R:
            def __init__(self, j): self.j = j
            def json(self): return self.j

        with mock.patch.object(tunnel.requests, "get", return_value=R({"Status": 3})):
            self.assertFalse(tunnel.resolves("x.trycloudflare.com"))
        with mock.patch.object(tunnel.requests, "get", return_value=R({"Status": 0, "Answer": [{"type": 1, "data": "1.2.3.4"}]})):
            self.assertTrue(tunnel.resolves("x.trycloudflare.com"))
        with mock.patch.object(tunnel.requests, "get", side_effect=tunnel.requests.ConnectionError()):
            self.assertFalse(tunnel.resolves("x.trycloudflare.com"))

    def test_only_our_own_reply_counts_as_the_tunnel_working(self):
        from app import tunnel

        class R:
            def __init__(self, code, j=None): self.status_code, self.j = code, j
            def json(self):
                if self.j is None:
                    raise ValueError("html")
                return self.j

        with mock.patch.object(tunnel.requests, "get", return_value=R(200)):  # "No tunnel here" page
            self.assertFalse(tunnel.answers("https://x.lhr.life"))
        with mock.patch.object(tunnel.requests, "get", return_value=R(200, {"ok": True})):
            self.assertTrue(tunnel.answers("https://x.lhr.life"))

    def test_a_dead_tunnel_is_replaced_before_a_call(self):
        from app import tunnel
        saved = dict(tunnel._state)
        try:
            tunnel._state.update(state="ready", url="https://dead.lhr.life")
            with mock.patch.object(tunnel, "answers", return_value=False), mock.patch.object(tunnel, "_proc", None):
                self.assertFalse(tunnel.verify())
            self.assertIsNone(tunnel._state["url"])
            self.assertEqual(tunnel._state["state"], "starting")
        finally:
            tunnel._state.clear()
            tunnel._state.update(saved)

    def test_a_named_tunnel_comes_first_and_uses_its_fixed_hostname(self):
        from app import tunnel
        with mock.patch.dict(os.environ, {"CF_TUNNEL": "voice-demo", "CF_HOSTNAME": "voice.example.org", "TUNNEL": ""}):
            self.assertEqual(tunnel._order()[0], "named")
            self.assertEqual(tunnel.parse_url("INF Registered tunnel connection connIndex=0", "named"),
                             "https://voice.example.org")
        with mock.patch.dict(os.environ, {"CF_TUNNEL": "", "CF_HOSTNAME": "", "TUNNEL": ""}):
            self.assertNotIn("named", tunnel._order())

    def test_both_tunnel_addresses_are_read(self):
        from app import tunnel
        self.assertEqual(tunnel.parse_url("abc.app.lhr.life tunneled with tls termination, https://abc.app.lhr.life",
                                          "localhost.run"), "https://abc.app.lhr.life")
        self.assertEqual(tunnel.parse_url("|  https://a-b-c.trycloudflare.com  |"), "https://a-b-c.trycloudflare.com")
