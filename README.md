# Your voice agent is lying to you

A 10 minute live demo for the Voice AI Mixer (Bengaluru, 19 Dec 2026). A Bolna voice agent moves a clinic appointment. Every call ends as `completed` with zero errors, and the wrong day gets booked. Langfuse shows why, and a prompt label fixes it with no redeploy.

## The bug in one paragraph

The agent has one tool, `reschedule_appointment(date_text)`. The Original prompt says "Book the date the caller says", so the model passes the caller's own words ("next Tuesday", "kal"). The tool only understands ISO dates, "today" and "tomorrow". Anything else silently falls back to tomorrow, and the tool still returns `confirmed`. The caller hears "booked for next Tuesday". The calendar says Sunday.

## Run it in two minutes, with no keys

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python server.py            # http://localhost:8080
```

With no keys the demo uses a small simulated model and a local trace view, so you can rehearse anywhere. The header shows `Model simulated` and `Langfuse off (local view)` so nobody is misled. Pin the date for rehearsals with `DEMO_TODAY=2026-12-19`.

## Turn on the real parts

1. Copy `.env.example` to `.env`.
2. **Langfuse.** Create a free project, paste the keys and host, then run `python setup_langfuse.py`. It creates the prompt `voice-rescheduler` with two versions and points the `production` label at Original. Re-running it resets the demo.
3. **Model.** Add `OPENAI_API_KEY` to use a real model for the browser caller.
4. **Bolna agent.** Run `python bolna/create_agent.py`, copy the printed `agent_id` into `.env`, then in the Bolna dashboard open the agent, Tools tab, Add a custom tool, Write manually, and paste the JSON the script prints. Bolna's API reference documents only `transfer_call` under tools, which is why this one step is manual.
5. **Public URL.** Bolna must reach your laptop: `ngrok http 8080`, then put the https address in `PUBLIC_URL` and run `bolna/create_agent.py --function` again to refresh the pasted JSON. The webhook URL is set on the agent. Allow Bolna's IPs if you sit behind a firewall: 13.203.39.153, 13.126.9.249, 13.202.133.53.
6. **Real call.** `python place_call.py +91XXXXXXXXXX`. It fetches the `production` prompt from Langfuse and hands it to Bolna as the `{rules}` variable. Tick "Follow real Bolna calls" in the UI to watch it appear.

## How Langfuse hooks into Bolna

Bolna has no built in Langfuse switch, so the demo uses the two places Bolna calls your code.

| Bolna calls | What it does here |
| --- | --- |
| Custom function `POST /tool/reschedule` | Traced with the Langfuse SDK. The Bolna call ID becomes the trace ID seed and the session, so every tool call in one phone call lands in one trace. |
| Post call webhook `POST /bolna/webhook` | On `completed`, adds the transcript, cost and latency to the same trace and a `bolna_status_completed` score. |

The fix works the same way: the prompt lives in Langfuse, `place_call.py` reads the `production` label at call time. Inbound calls would need the prompt fetched by a tool at call start instead.

## Demo script (about 8 minutes)

**Act 1, flying blind (2 min).** Start a call, say "Move my appointment to next Tuesday." The agent says it is booked for next Tuesday. Point at the dashboard: `completed`, `errors: 0`, a clean transcript. Then the calendar: Sunday. Nobody got an alert.

**Act 2, turn on the lights (3 min).** Click "Open the trace". Walk the tree: caller turn, LLM generation, the tool span with a `WARNING` and the input `next Tuesday`. Show the scores: `bolna_status_completed: 1` next to `booking_matches_request: 0`. Say in Hindi or Kannada once to show language: "kal ke liye move kar do".

**Act 3, fix it without a deploy (3 min).** Click "Promote Fixed prompt" (or `python promote.py fixed`). Start a new call. The agent resolves the date, reads it back, you say yes, the calendar shows Tuesday, the score is 1. In Langfuse the call links to prompt version 2.

If the phone call fails on stage, switch to the browser caller. It needs no phone and shows the same three acts.

## What is tested, and what is not

Tested here: the full flow with the simulated model (`python -m unittest tests.test_flow -v`, 5 tests covering the bug, the fix, the ambiguous "kal", and a fake Bolna tool call plus webhook landing on one call). The Langfuse SDK was pointed at a local fake server (`python tests/wire_check.py`) and sent the spans, the trace name, both scores and the trace ID. The UI was driven in headless Chromium.

**Not tested, because it needs your accounts:** a real OpenAI model (the Original prompt must actually make it pass the raw words; if it resolves the date anyway, tighten the first Original rule), the real Langfuse cloud (label moves, trace link), a real Bolna call (custom function attach, variable substitution, the exact webhook fields, Hindi and Kannada quality), browser speech recognition (Chrome works best), and ngrok. The webhook matcher searches the whole payload for the call ID because I could not confirm which field carries it. Do one full rehearsal before the event.

## The talk deck

`deck/voice-agent-lying.html` is the 20 slide talk as one offline file: fonts are embedded, so it works with no internet.
Open it in a browser. Arrow keys or space to move, `N` for speaker notes, `F` for full screen. The mouse cursor hides itself after 1.5 seconds.
Slide sources are in `deck/src`. Edit them, then run `python deck/build_deck.py` to rebuild the file.

## Files

`server.py` Flask app and Bolna endpoints. `app/` tracing, prompts, tool, model, date logic. `ui/index.html` the demo screen. `setup_langfuse.py`, `promote.py`, `place_call.py`, `bolna/create_agent.py`. `tests/` the checks above.
