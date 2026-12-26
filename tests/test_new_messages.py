"""Messages written after the reading rules, in the way people really type, with the answer each should get.

Each line of new_messages.txt is "message|answer", sent on a Monday at 9 am to a customer whose parcel failed with
"not available". Answers: a day and time such as 2e (0 = today, 2 = Wednesday; m, a, e = morning, afternoon, evening;
? = we ask for the time), w = we ask which of two days, r = return, s = stop, o = pay online, d = goes to the desk,
n = no money promised, a = we ask or answer something and nothing is drafted.
"""
from datetime import date, datetime
from pathlib import Path

import pytest

from .helpers import IST, World

MONDAY = datetime(2026, 12, 28, 9, 0, tzinfo=IST)
CASES = [line.rsplit("|", 1) for line in Path(__file__).with_name("new_messages.txt").read_text(encoding="utf8").splitlines()]


def answer(w):
    state = w.conv["state"]
    draft = state.get("draft") or {}
    visit = draft.get("reattempt") or {}
    if w.conv["status"] in ("opted_out", "needs_human"):
        return w.conv["status"][0].replace("o", "s").replace("n", "d")
    if visit.get("date"):
        return f"{(date.fromisoformat(visit['date']) - MONDAY.date()).days}{(visit.get('slot') or '?')[0]}"
    if draft.get("rto") or state.get("which") or draft.get("prepaid"):
        return "r" if draft.get("rto") else "w" if state.get("which") else "o"
    return "n" if "refund" in w.replies[0][0].lower() or any(x in w.replies[0][0] for x in ("छूट", "தள்ளுபடி")) else "a"


@pytest.mark.parametrize("text,expected", CASES)
def test_new_message(text, expected):
    w = World(MONDAY)
    w.chat(text)
    got = answer(w)
    # A time we could not be sure of is either asked about or shown for confirmation.
    assert got == expected or expected.endswith("?") and got[0] == expected[0], w.replies
