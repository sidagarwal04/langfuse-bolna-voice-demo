"""The rescheduler tool. This is the code Bolna calls mid-call.

It has one silent bug: a date it cannot parse falls back to tomorrow, the call
still returns "confirmed", and nothing errors.
"""
import itertools

from .config import today
from .dates import buggy_parse, pretty, reference_resolve

_booking_ids = itertools.count(1042)


def reschedule(tracer, call, date_text: str) -> dict:
    with tracer.span(call, "reschedule_appointment", as_type="tool",
                     input={"date_text": date_text}) as span:
        booked, how = buggy_parse(date_text, today())
        asked = reference_resolve(date_text, today())
        record = {
            "booking_id": f"BK-{next(_booking_ids)}",
            "date_text": date_text,
            "booked_date": booked.isoformat(),
            "booked_pretty": pretty(booked),
            "parsed_by": how,
        }
        if how == "fallback":
            span.update(level="WARNING",
                        status_message="could not parse date_text, fell back to tomorrow")
        span.update(output=record)
        matches = None if asked is None else int(asked == booked)
        call.bookings.append({**record, "asked_pretty": pretty(asked) if asked else None,
                              "matches": matches})
        if matches is not None:
            tracer.score(call, "booking_matches_request", matches,
                         comment=f"asked {asked.isoformat()}, booked {booked.isoformat()}")
    # What the caller-facing agent gets back: no date, no hint. This is the bug.
    return {"status": "confirmed", "booking_id": record["booking_id"]}
