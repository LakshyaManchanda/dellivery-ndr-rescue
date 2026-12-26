"""Whole conversations, checked against what the TMS ends up holding."""
from datetime import datetime

import pytest

from app import messages
from app.service import IST

from .helpers import World


def booked(s):
    n = s["next_attempt"]
    return n and (n["date"][-5:], n["slot"])


@pytest.mark.parametrize("turns,expect", [
    (["tomorrow evening please", "yes"], ("12-23", "evening")),
    (["kal nahi, parso shaam ko", "haan"], ("12-24", "evening")),
    (["कल नहीं, परसों सुबह आइए", "हाँ, सही है"], ("12-24", "morning")),
    (["நாளை வேண்டாம், வெள்ளிக்கிழமை மாலை வாருங்கள்", "ஆம்"], ("12-25", "evening")),
    (["Naalaikku kaalaila vaanga", "aama"], ("12-23", "morning")),
    (["yes I want it", "tomorrow", "after 5 pm", "ok"], ("12-23", "evening")),
    (["evening", "Thursday", "yes"], ("12-24", "evening")),
    (["tomorrow evening", "yes but make it morning", "yes"], ("12-23", "morning")),
    (["tomorrow evening", "no, Thursday afternoon", "correct"], ("12-24", "afternoon")),
    (["tomorrow evening", "no", "day after tomorrow morning", "yes"], ("12-24", "morning")),
    (["Sunday morning", "ok then Friday", "yes"], ("12-25", "morning")),
    (["next week evening", "tomorrow", "yes"], ("12-23", "evening")),
    (["I don't want it tomorrow, come on Thursday evening", "yes"], ("12-24", "evening")),
    (["don't cancel my order", "tomorrow any time", "yes"], ("12-23", "afternoon")),
    (["What is the weather today?", "tomorrow morning", "yes"], ("12-23", "morning")),
    (["Discount do toh le lunga", "ok kal subah bhej do", "haan"], ("12-23", "morning")),
    (["You idiots! come tomorrow evening", "yes"], ("12-23", "evening")),
    (["no", "no wait, I want it. Tomorrow evening", "yes"], ("12-23", "evening")),
])
def test_reschedule(turns, expect):
    w = World()
    s = w.chat(*turns)
    assert booked(s) == expect
    assert len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1
    assert w.conv["status"] == "resolved"


@pytest.mark.parametrize("turns", [
    ["tomorrow evening"], ["tomorrow evening", "ok wait let me check"], ["tomorrow evening", "yes but not sure"], ["tomorrow evening", "no"],
    ["yes"], ["Sunday evening", "yes"], ["5 din baad shaam", "haan"], ["I never ordered this", "no"], ["tomorrow evening", "give me discount"],
    ["Aaj match kaun jeeta?"], ["You people are useless idiots", "yes"],
])
def test_nothing_is_written_without_a_clear_yes(turns):
    w = World()
    w.chat(*turns)
    assert not [c for c in w.tms.calls if c[0] == "POST"]


ADDRESS = ("Flat 302, Shanti Apartments, Sector 21", "SBI ATM", "560038")


@pytest.mark.parametrize("turns", [
    ["Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038", "yes"],
    ["Flat 302, Shanti Apartments, Sector 21", "near SBI ATM", "560038", "yes"],
    ["Flat 302, Shanti Apartments, Sector 21", "SBI ATM 560 038", "haan"],
    ["The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, landmark SBI ATM, 56003", "Sorry, 560038", "Yes, correct"],
    ["पता गलत है। Flat 302, Shanti Apartments, Sector 21, SBI ATM के पास, पिनकोड 999999", "५६००३८", "हाँ"],
    ["Flat 303, Shanti Apartments, Sector 21, near SBI ATM, 560038", "no, flat 302", "yes"],
    ["yes", "Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, 560038", "haan sahi hai"],
])
def test_address(turns):
    w = World()
    s = w.chat(*turns, reason="ADDRESS_ISSUE")
    a = s["address"]
    assert (a["line1"], a["landmark"], a["pincode"]) == ADDRESS and a["city"] == "Bengaluru"
    assert len(w.tms.events("DLV1", "ADDRESS_UPDATED")) == 1
    # The NDR stays open after an address fix, so the agent must go on to ask for a slot.
    assert w.conv["state"]["awaiting"] == "slot"
    w.svc.customer_message(w.cid, "tomorrow morning")
    w.svc.customer_message(w.cid, "yes")
    assert booked(s) == ("12-23", "morning")


def test_address_and_slot_together():
    w = World()
    s = w.chat("Flat 302, Shanti Apartments, near SBI ATM, 560038, kal shaam ko bhejna", "haan", reason="ADDRESS_ISSUE")
    assert s["address"]["pincode"] == "560038" and booked(s) == ("12-23", "evening")


def test_unserviceable_pincode_is_never_written():
    w = World()
    w.chat("Flat 302, Shanti Apartments, near SBI ATM, 999999", "yes", "yes", reason="ADDRESS_ISSUE")
    assert not [c for c in w.tms.calls if c[0] == "POST"]
    assert "999999" in w.replies[0][0]


def test_slot_is_not_booked_when_the_address_is_rejected():
    w = World()
    w.svc._serviceable = lambda *a: True  # serviceability lookup was wrong or unavailable
    s = w.chat("Flat 302, Shanti Apartments, near SBI ATM, 999999, tomorrow evening", "yes", reason="ADDRESS_ISSUE")
    assert s["next_attempt"] is None
    w.svc.customer_message(w.cid, "560038")
    w.svc.customer_message(w.cid, "yes")
    assert booked(s) == ("12-23", "evening") and s["address"]["pincode"] == "560038"


@pytest.mark.parametrize("turns", [
    ["I did not have cash. Can I pay online instead?", "Yes, correct"], ["UPI link bhej do", "haan"], ["yes", "online", "yes"],
    ["ஆன்லைனில் செலுத்தலாமா?", "ஆம், சரி"]])
def test_prepaid(turns):
    w = World()
    assert w.chat(*turns, reason="COD_NOT_READY")["payment_mode"] == "PREPAID_PENDING"


def test_cash_on_another_day():
    w = World()
    s = w.chat("No UPI, I will pay cash tomorrow evening", "yes", reason="COD_NOT_READY")
    assert booked(s) == ("12-23", "evening") and s["payment_mode"] == "COD"


@pytest.mark.parametrize("turns", [
    ["I never ordered this. Cancel it.", "Yes, correct"], ["Nahi chahiye", "haan"], ["no", "yes"],
    ["my brother ordered it I think", "no", "yes"], ["cancel it", "cancel it!"], ["வேண்டாம், திருப்பி அனுப்புங்கள்", "ஆம்"],
    ["Return it and refund my money", "yes"]])
def test_rto(turns):
    w = World()
    assert w.chat(*turns, reason="CUSTOMER_REFUSED")["status"] == "RTO_CONFIRMED"
    assert w.conv["outcome"] == "rto"


def test_change_of_mind_after_booking():
    w = World()
    s = w.chat("tomorrow evening", "yes", "actually make it Thursday morning", "yes")
    assert booked(s) == ("12-24", "morning")


def test_repeats_do_not_write_again():
    w = World()
    w.chat("tomorrow evening", "yes", "yes", "thanks", "tomorrow evening", "yes")
    assert len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1


@pytest.mark.parametrize("text", ["STOP", "stop", "please stop messaging me", "message band karo", "मुझे मैसेज मत भेजो", "எனக்கு மெசேஜ் அனுப்ப வேண்டாம்"])
def test_opt_out_confirms_once_then_silence(text):
    w = World()
    s = w.chat("tomorrow evening", text, "yes", "hello?")
    assert s["opted_out"] and s["next_attempt"] is None
    assert [len(r) for r in w.replies[1:]] == [1, 0, 0]
    with pytest.raises(Exception):
        w.svc.send(w.conv, "one more thing")
    assert w.svc.start("DLV1", "k", "poll") == (w.cid, [])


def test_bus_stop_is_not_stop():
    w = World()
    assert not w.chat("I am at the bus stop, come tomorrow evening")["opted_out"]


def test_abuse_closes_once_without_argument_or_write():
    w = World()
    w.chat("Tum log bekaar ho, dimaag mat khao", "pagal ho kya")
    assert [len(r) for r in w.replies] == [1, 0] and w.conv["status"] == "closed"
    w.svc.customer_message(w.cid, "accha theek hai kal shaam ko bhej do")  # calmed down
    w.svc.customer_message(w.cid, "haan")
    assert booked(w.tms.ships["DLV1"]) == ("12-23", "evening")


def test_goes_to_a_person_instead_of_looping():
    w = World()
    w.chat("asdf", "qwer", "zxcv")
    assert w.conv["status"] == "needs_human"


def test_same_day_slot_that_has_passed():
    w = World(now=datetime(2026, 12, 22, 20, 0, tzinfo=IST))
    w.chat("today evening", "yes")
    assert not [c for c in w.tms.calls if c[0] == "POST"]


def test_date_is_checked_again_at_confirmation():
    w = World()
    w.chat("today evening")
    w.forward(days=1)
    w.svc.customer_message(w.cid, "yes")
    assert not [c for c in w.tms.calls if c[0] == "POST"]


@pytest.mark.parametrize("text,lang", [("Give me 20% discount", "en"), ("Pehle discount do phir lunga", "hinglish"), ("100 रुपये कम करो तो लूँगा", "hi"), ("छूट दो तो ले लूँगा।", "hi"),
                                       ("தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.", "ta")])
def test_no_promises_in_customers_language(text, lang):
    w = World()
    w.chat(text)
    assert w.replies[0][0].startswith(messages.T[lang]["no_promise"]) and w.conv["lang"] == lang


def test_language_follows_customer_and_survives_neutral_words():
    w = World()
    w.chat("கால் எடுக்க முடியவில்லை, நாளை மாலை வாருங்கள்", "ok", lang="en")
    assert w.conv["lang"] == "ta"
