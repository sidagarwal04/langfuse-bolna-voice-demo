import os
import sys
import unittest

os.environ.update({"DEMO_TODAY": "2026-12-19", "DEMO_FAKE_LLM": "1", "DEMO_NO_LANGFUSE": "1",
                   "TOOL_TOKEN": "t0ken"})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402
from app import promptstore  # noqa: E402


def walk(nodes):
    for n in nodes:
        yield n
        yield from walk(n["children"])


class Flow(unittest.TestCase):
    def setUp(self):
        self.c = server.app.test_client()
        promptstore.promote(server.tracer, "original")

    def call(self, *texts):
        cid = self.c.post("/api/call/start").get_json()["call_id"]
        reply = None
        for t in texts:
            reply = self.c.post("/api/turn", json={"call_id": cid, "text": t}).get_json()
        return cid, reply

    def test_original_prompt_books_the_wrong_day_with_no_error(self):
        cid, r = self.call("Move my appointment to next Tuesday.")
        self.assertIn("next Tuesday", r["reply"])             # the transcript looks perfect
        done = self.c.post("/api/call/end", json={"call_id": cid}).get_json()
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["errors"], 0)                    # and nothing errored
        b = done["bookings"][0]
        self.assertEqual(b["booked_date"], "2026-12-20")       # but Sunday got booked
        self.assertEqual(b["parsed_by"], "fallback")
        self.assertEqual(b["matches"], 0)
        spans = {n["name"]: n for n in walk(done["trace"])}
        self.assertEqual(spans["reschedule_appointment"]["level"], "WARNING")
        self.assertEqual(spans["reschedule_appointment"]["input"], {"date_text": "next Tuesday"})
        scores = {s["name"]: s["value"] for s in done["scores"]}
        self.assertEqual(scores["booking_matches_request"], 0)
        self.assertEqual(scores["bolna_status_completed"], 1)

    def test_fixed_prompt_reads_back_and_books_the_right_day(self):
        promptstore.promote(server.tracer, "fixed")
        cid, r = self.call("Move my appointment to next Tuesday.")
        self.assertIn("22 December", r["reply"])
        self.assertIn("Shall I book", r["reply"])
        r = self.c.post("/api/turn", json={"call_id": cid, "text": "Yes"}).get_json()
        b = r["call"]["bookings"][0]
        self.assertEqual(b["booked_date"], "2026-12-22")
        self.assertEqual(b["parsed_by"], "iso")
        self.assertEqual(b["matches"], 1)

    def test_fixed_prompt_asks_about_kal(self):
        promptstore.promote(server.tracer, "fixed")
        _, r = self.call("Kal ke liye move kar do.")
        self.assertEqual(r["call"]["bookings"], [])
        self.assertIn("tomorrow", r["reply"])

    def test_bolna_tool_and_webhook_land_on_one_call(self):
        h = {"Authorization": "Bearer t0ken"}
        r = self.c.post("/tool/reschedule", json={"date_text": "next Tuesday", "call_sid": "CA123",
                                                  "prompt_version": "1"})
        self.assertEqual(r.status_code, 401)
        r = self.c.post("/tool/reschedule", headers=h, json={"date_text": "next Tuesday",
                                                            "call_sid": "CA123", "prompt_version": "1"})
        self.assertEqual(r.get_json()["status"], "confirmed")
        self.assertNotIn("booked_date", r.get_json())          # the agent never learns the date
        self.c.post("/bolna/webhook", json={"id": "exec-9", "status": "call-disconnected"})
        self.c.post("/bolna/webhook", json={
            "id": "exec-9", "status": "completed", "transcript": "assistant: hi\nuser: hello",
            "conversation_duration": 41, "total_cost": 4.2,
            "telephony_data": {"provider_call_id": "CA123"}})
        d = self.c.get("/api/call/CA123").get_json()
        self.assertEqual(d["status"], "completed")
        names = [n["name"] for n in walk(d["trace"])]
        self.assertIn("bolna tool request", names)
        self.assertIn("bolna call completed", names)
        self.assertEqual(d["bolna"]["conversation_duration"], 41)
        self.assertEqual(d["bookings"][0]["matches"], 0)

    def test_state_endpoint(self):
        s = self.c.get("/api/state").get_json()
        self.assertEqual(s["prompt"]["name"], "Original")
        self.assertEqual(s["model"], "simulated")
        self.assertFalse(s["langfuse"])


class PromptExists(unittest.TestCase):
    def test_missing_prompt_is_false_not_a_crash(self):
        class NotFoundError(Exception):
            pass

        class Lf:
            def get_prompt(self, *a, **k):
                raise NotFoundError("Prompt not found: 'voice-rescheduler' with version 1")

        self.assertFalse(promptstore.prompt_exists(Lf(), 1))

    def test_found_prompt_is_true_and_other_errors_surface(self):
        class Ok:
            def get_prompt(self, *a, **k):
                return object()

        class Down:
            def get_prompt(self, *a, **k):
                raise ConnectionError("network down")

        self.assertTrue(promptstore.prompt_exists(Ok(), 1))
        with self.assertRaises(ConnectionError):
            promptstore.prompt_exists(Down(), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
