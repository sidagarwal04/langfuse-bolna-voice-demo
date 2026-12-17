"""One caller turn: prompt from Langfuse, LLM, tool, LLM again."""
import json

from . import i18n, promptstore, tools
from .llm import TOOLS  # noqa: F401  (kept for clarity of what the model sees)


def start_call(tracer, call_id, mode):
    from .tracing import Call
    text, name, version, client = promptstore.active(tracer)
    call = Call(call_id, mode, tracer, prompt_name=name, prompt_version=version)
    call.prompt_client = client
    call.prompt_text = text
    return call


def greet(call, text):  # text: the greeting in the caller's language
    """The agent speaks first, like Bolna's welcome message. No LLM call; it joins the history once."""
    with call.lock:
        if call.transcript:
            return call.transcript[0]["text"]
        call.transcript.append({"who": "agent", "text": text})
        call.history.append({"role": "assistant", "content": text})
    return text


def run_turn(tracer, model, call, user_text):
    with call.lock, tracer.call_context(call):
        turn = len([t for t in call.transcript if t["who"] == "caller"]) + 1
        with tracer.span(call, f"caller turn {turn}", as_type="span",
                         input={"caller_said": user_text}) as turn_span:
            call.transcript.append({"who": "caller", "text": user_text})
            call.history.append({"role": "user", "content": user_text})
            reply = ""
            for _ in range(3):
                lang = getattr(call, "language", "en")
                system = call.prompt_text + (f"\nCALLER_LANGUAGE: {lang} ({i18n.NAMES[lang]}). "
                                              f"Reply only in {i18n.NAMES[lang]}.")
                messages = [{"role": "system", "content": system}] + call.history
                gen_kw = {"model": model.name, "input": messages}
                if call.prompt_client is not None:
                    gen_kw["prompt"] = call.prompt_client
                with tracer.span(call, "llm", as_type="generation", **gen_kw) as gen:
                    out = model.chat(messages)
                    gen.update(model=model.name,  # the model that really answered, even after a fallback
                               output={"content": out["content"], "tool_calls": out["tool_calls"]},
                               **({"usage_details": out["usage"]} if out["usage"] else {}))
                if not out["tool_calls"]:
                    reply = out["content"]
                    call.history.append({"role": "assistant", "content": reply})
                    break
                call.history.append({
                    "role": "assistant", "content": out["content"] or None,
                    "tool_calls": [{"id": c["id"], "type": "function",
                                    "function": {"name": c["name"], "arguments": json.dumps(c["args"])}}
                                   for c in out["tool_calls"]]})
                for c in out["tool_calls"]:
                    result = tools.reschedule(tracer, call, c["args"].get("date_text", ""))
                    call.history.append({"role": "tool", "tool_call_id": c["id"],
                                         "content": json.dumps(result)})
            call.transcript.append({"who": "agent", "text": reply})
            turn_span.update(output={"agent_said": reply})
    return reply
