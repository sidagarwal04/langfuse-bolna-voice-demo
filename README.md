# Your voice agent is lying to you

A 10 minute live demo of how a voice agent can fail silently, and how Langfuse shows it. A Bolna voice agent moves a clinic appointment. Every call ends as `completed` with zero errors, and the wrong day gets booked. Langfuse shows why, and a prompt label fixes it with no redeploy.

## The bug in one paragraph

The agent has one tool, `reschedule_appointment(date_text)`. The Original prompt says "Book the date the caller says", so the model passes the caller's own words ("next Tuesday", "kal"). The tool only understands ISO dates, "today" and "tomorrow". Anything else silently falls back to tomorrow, and the tool still returns `confirmed`. The caller hears "booked for next Tuesday". The calendar says Sunday.

At call time the server fills in today's date and weekday, then adds the current time and the next eight days by name (English, with the Hindi weekday in parentheses, and no ISO dates). Original still says to book the words the caller used, so the tool keeps falling back to tomorrow.

## Setup: one command, then follow the page

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
brew install cloudflared      # only for real phone calls, once
python server.py
```

`python server.py` opens **http://localhost:8080/setup** and starts a public tunnel for you. Bolna reads the tool address once per call, so it must not change mid-call. Best is a Cloudflare named tunnel on your own domain: run `python setup_tunnel.py voice.yourdomain.com` once (it logs in to Cloudflare in the browser and writes `CF_TUNNEL` and `CF_HOSTNAME` to `.env`), and the address never changes. Without it the server uses a free Cloudflare quick tunnel, but only after public DNS knows the new name: quick-tunnel names can take minutes to resolve, and until then Bolna refuses to call them ("blocked by outbound URL policy"). The last resort is localhost.run, which is live at once but moves to a new address every few minutes on the free tier. The server checks the address every 20 seconds and before each call, and replaces a dead tunnel. `TUNNEL=` in `.env` forces one. The page has five steps, top to bottom:

1. **Your keys.** Paste the Langfuse and Bolna keys. That is all a phone call needs, because the agent runs on Bolna's own LLM (Gemma 4 26B). An OpenAI key and a Sarvam key are optional, only for the browser mic demo, and sit in a collapsed section. With the Sarvam key, Auto mode waits for you to speak first, detects Hindi, Kannada or English on the server, greets you in that language and keeps replying in it; without it, Auto listens for Hindi and English only. The model is `saarika:v2.5`, change it with `SARVAM_STT_MODEL`; each recording is capped at 25 seconds. The caller language you pick in the demo decides what language the agent greets and replies in (Hindi, Kannada or English); the phone agent gets the same through its welcome message and prompt. Create the agent once, then set its model, voice and transcriber in the Bolna dashboard (Intelligence and Languages & Voice tabs): creating the agent again reads those from Bolna and keeps them, so nothing about them lives in `.env`. Step 4 is optional: pick the voice the agent speaks with (Bolna lists the providers, models and voices for a language, and you can play a preview). Keys are saved to a local `.env`, checked, and take effect with no restart.
2. **Public address.** Shows the tunnel address and turns green when Bolna can reach it. Nothing to run.
3. **Langfuse prompts.** One button creates `voice-rescheduler` with Original and Fixed and points `production` at Original. Press it again to reset the demo.
4. **Bolna agent.** One button creates the agent with the reschedule tool and the webhook, both pointed at your tunnel.
5. **Test call.** Type your number, press Call me.

No keys at all? Open **http://localhost:8080** directly. The demo runs with a simulated model and a local trace view, so you can rehearse anywhere. The header shows `Model: simulated` and `Langfuse Local view` so nobody is misled. To rehearse with fixed dates, set `DEMO_TODAY` to any day, for example `DEMO_TODAY=2026-12-19`.

Good to know:
- The free tunnel address changes every time the server restarts. The page tells you when the agent points at an old address, and "Create agent again" fixes it. On the day, start the server once before you rehearse and leave it running.
- The tool is sent to Bolna through the API. If Bolna does not accept it, the page says so and shows the JSON to paste in the agent's Tools tab, Add a custom tool, Write manually.
- Behind a firewall, allow Bolna's IPs: 13.203.39.153, 13.126.9.249, 13.202.133.53.
- Prefer a terminal? `python setup_langfuse.py`, `python bolna/create_agent.py` and `python place_call.py +91...` still work with a hand-edited `.env`.

## Languages on the Bolna agent

The agent is one multilingual Bolna agent (`multilingual_config`): English, Hindi and Kannada, starting in English, with the switch trigger on "requested or auto detected". When the caller speaks a full sentence in Hindi, Bolna switches the transcriber, the voice and the prompt to Hindi together, and stays there until the caller clearly moves again. A bare "namaste" or "haan" does not switch it; that is Bolna's rule, not ours. Each language's prompt is the same Langfuse prompt (`{rules}`) plus one line saying which language and script to answer in. The tool's wait line and the "are you still there" message have a version per language too. Each language's voice and transcriber start from the agent's main ones, and you can change them per language in the dashboard's Languages tab; the server keeps them. It does put its own prompt back on every re-point, because the demo's prompt lives in Langfuse.

## How Langfuse hooks into Bolna

Bolna has no built in Langfuse switch, so the demo uses the two places Bolna calls your code.

| Bolna calls | What it does here |
| --- | --- |
| Custom function `POST /tool/reschedule` | Traced with the Langfuse SDK. The Bolna call ID becomes the trace ID seed and the session, so every tool call in one phone call lands in one trace. |
| Post call webhook `POST /bolna/webhook` | On `completed`, adds the transcript, cost and latency to the same trace and a `bolna_status_completed` score. |

The fix works the same way: the prompt lives in Langfuse, and the call button on the setup page (or `place_call.py`) reads the `production` label at call time. Inbound calls would need the prompt fetched by a tool at call start instead.

## Demo script (about 8 minutes)

**Act 1, flying blind (2 min).** Start a call, say "Move my appointment to next Tuesday." The agent says it is booked for next Tuesday. Point at the dashboard: `completed`, `errors: 0`, a clean transcript. Then the calendar: Sunday. Nobody got an alert. With Langfuse keys saved, the browser demo starts with the Langfuse pill on "not connected" (add `?langfuse=on` to the URL to start connected), so "Open the trace" says there is nothing to see. That is the point of this act.

**Act 2, turn on the lights (3 min).** Click the Langfuse pill to connect it, place the same call again, then click "Open the trace". Walk the tree: caller turn, LLM generation, the tool span with a `WARNING` and the input `next Tuesday`. Show the scores: `bolna_status_completed: 1` next to `booking_matches_request: 0`. Say in Hindi or Kannada once to show language: "kal ke liye move kar do".

**Act 3, fix it without a deploy (3 min).** Click "Promote Fixed prompt". A dialog shows the Fixed prompt with the lines that changed highlighted; confirm to promote (or run `python promote.py fixed`). Start a new call. The agent resolves the date, reads it back, you say yes, the calendar shows Tuesday, the score is 1. In Langfuse the call links to prompt version 2.

**Browser calls.** Once the Bolna agent exists, the demo page opens in "Bolna web call" mode: you talk to the real agent in the tab (Bolna's Web Call SDK), no phone needed. The brain, ears and voice are whatever the agent has in the Bolna dashboard, read live and shown on the page, so switching the brain there (for example to a Sarvam model) applies to the next call with no change here. The page is built for an audience: no setup link, no address banner, no practice switch. Add `?debug=1` to the URL for the presenter view (the practice switch and the address check), and open `/setup` directly for keys, voice and the phone test call. A quick tunnel gets a new address on every start, so the server points the agent at the current one by itself, at startup and again just before each web call. Our server mints the short-lived session, so your Bolna key never reaches the page. The prompt is passed at call start the same way as for a phone call. The page shows the transcript while you talk, from Bolna Web Call SDK 3.2 interim events. The trace still fills in when Bolna calls the tool. After the call, the finished transcript, cost and latency come from the post-call webhook, or from Bolna's call report if the webhook never arrives. To start a call in Hindi or Kannada, add that language under Languages & Voice in the dashboard first; Bolna rejects a language the agent does not have. If the SDK is not enabled for your account, the page shows Bolna's error. The script loads from jsDelivr (`@bolna/web-call@3.2.0`; `BOLNA_WEBCALL_SDK` overrides the URL).

"Practice here" is the old scripted browser caller (stand-in model, optional OpenAI and Sarvam keys). Use it with no Bolna agent, or as a fallback if the phone and web paths fail on stage. It shows the same three acts.

## What is tested, and what is not

Tested here: `python -m unittest discover -s tests` runs 75 tests. Also run against the live Bolna agent: real web calls from headless Chrome with Hindi speech as the microphone. The agent started in English and switched to Hindi on the first full Hindi sentence (transcript in Devanagari, Hindi voice, Hindi replies and wait line). With Original it booked the wrong day and said it was fine; with Fixed it read the date back in Hindi, booked `2026-12-19` and scored 1. The tool call and both webhooks reached the server, and the call landed in Langfuse as one trace. They cover the bug, the fix, the ambiguous "kal", a fake Bolna tool call plus webhook landing on one call, the setup page endpoints, the `.env` writer, the tunnel address parser and the missing-prompt case in Langfuse setup. The Langfuse SDK was pointed at a local fake server (`python tests/wire_check.py`) and sent the spans, the trace name, both scores and the trace ID. The UI was driven in headless Chromium, including the agent greeting first when the mic goes on, and the mic flow with a fake speech engine that streams partial transcripts.

**Not tested, because it needs your accounts:** the voice picker against your account (the two endpoints and their fields come from Bolna's docs; it was run against a fake Bolna server, and the `provider_config` shape the saved voice is sent in is unconfirmed), the Bolna LLM provider and model names (the agent uses Bolna's own provider with Gemma 4 26B; I could not find the exact `provider` and `model` strings in Bolna's docs, so the defaults `bolna` and `gemma-4-26b` are a guess. If agent creation fails, copy the exact names from the LLM tab of any agent in your dashboard into `BOLNA_LLM_PROVIDER` and `BOLNA_LLM_MODEL` in `.env`. Bolna's Gemma migration page also lists only Hindi and English, so check Kannada before relying on it), a real model for the browser caller (the Original prompt must actually make it pass the raw words; if it resolves the date anyway, tighten the first Original rule), the real Langfuse cloud (label moves, trace link), a real Bolna call (custom function attach, variable substitution, the exact webhook fields, Hindi and Kannada quality), browser speech recognition (Chrome works best), the Cloudflare tunnel, and the setup page against live accounts (it was exercised with fakes: the Bolna create call, the `api_tools` shape for attaching the tool, and the `/user/me` key check are taken from Bolna's docs, not confirmed against a real account). The webhook matcher searches the whole payload for the call ID because I could not confirm which field carries it. Do one full rehearsal before the event.

## Troubleshooting

| You see | Cause and fix |
| --- | --- |
| `Prompt not found ... version 1` during setup | A fresh Langfuse project has no prompt yet. Fixed in the current code: `git pull`, then press Create prompts on the setup page. |
| `ngrok: command not found` after `pip install ngrok` | That installs a Python library, not the command. You do not need ngrok: the server starts a Cloudflare tunnel itself. Run `brew install cloudflared` once. |
| Tunnel logs say `connection refused` | The server was not running on that port, or the tunnel dialed IPv6. The built-in tunnel uses `127.0.0.1`, so just run `python server.py` and leave it running. |
| Step 4 says the address changed | The free tunnel address changes when the server restarts. Press Create agent again. |
| Maya says "sorry, there seems to be a technical issue" after "one moment" | The tool call failed. Bolna's debugging page for the call shows why; "blocked by outbound URL policy" means Bolna could not resolve the tunnel's name. Fixed in the current code: the server waits for public DNS, or uses localhost.run. Restart `python server.py`. |
| You speak Hindi and Maya answers in English | The agent was English-only (transcriber and voice set to `en`). Fixed in the current code: restart `python server.py` and the agent gets English, Hindi and Kannada. A single word like "namaste" does not switch it; a full sentence does. |
| Each word of one sentence appears as its own caller bubble | Some browsers stream partial transcripts. Fixed in the current code: one live bubble, then one turn when you pause. Chrome works best. |
| The tool is missing in the agent's Tools tab | Bolna did not accept it through the API. Open "If the tool is missing" on the setup page and paste the JSON. |

## The talk deck

`deck/voice-agent-lying.html` is the 20 slide talk as one offline file, in the same case-file style as the GITEX talk. Fonts and images are embedded, so it works with no internet.
Open it in a browser. Arrow keys or space to move, `N` for speaker notes, `F` for full screen. The mouse cursor hides itself after 1.5 seconds.
Slide sources are in `deck/src`. Edit them, then run `python deck/build_deck.py` to rebuild the file.

## Files

`server.py` Flask app, Bolna endpoints and setup endpoints. `app/` tracing, prompts, tool, model, date logic, `.env` writer, tunnel, Bolna client. `ui/index.html` the demo screen, `ui/setup.html` the setup page. `setup_langfuse.py`, `promote.py`, `place_call.py`, `bolna/create_agent.py`. `tests/` the checks above.
