"""The review after the final check, with close variants of each message. No model runs here."""
from datetime import datetime

import pytest

from app.messages import T
from app.service import Promise

from .helpers import IST, World

SUNDAY = datetime(2026, 12, 27, 9, 0, tzinfo=IST)
MON, TUE = "2026-12-28", "2026-12-29"
BOOKED = ("tomorrow evening", "yes")
EVENING = {"reattempt": {"date": MON, "slot": "evening"}}


def chat(*turns):
    w = World(SUNDAY)
    w.chat(*turns)
    return w


def writes(w):
    return [r["kind"] for r in w.svc.db.all("SELECT kind FROM outbox ORDER BY id")]


# ---------------------------------------------------------------- 1. busy on that day

BUSY = ["I'm busy tomorrow", "I am very busy tomorrow", "i will be busy tomorrow evening", "I am stuck at work tomorrow", "leaving town tomorrow", "please skip tomorrow", "kal busy hu", "kal main busy hoon", "kal meeting hai",
        "I have a meeting tomorrow", "I have a doctor's appointment tomorrow evening", "nobody will be there tomorrow", "tomorrow is a problem", "I can't be there tomorrow", "कल मैं व्यस्त हूँ", "कल मीटिंग है", "நாளைக்கு பிஸி",
        "something came up tomorrow", "my plans changed for tomorrow", "நாளைக்கு வர வேண்டாம்", "naalaiku vara vendam"]


@pytest.mark.parametrize("before", [(), BOOKED])
@pytest.mark.parametrize("text", BUSY)
def test_a_busy_day_is_ruled_out(before, text):
    w = chat(*before, text)
    assert w.conv["state"]["avoid"] == [MON] and w.conv["state"]["awaiting"] == "slot"
    assert "28" not in w.replies[-1][0] and "29" in w.replies[-1][0]
    w.svc.customer_message(w.cid, "tuesday morning")
    w.svc.customer_message(w.cid, "yes")
    assert w.tms.ships["DLV1"]["next_attempt"] == {"date": TUE, "slot": "morning"}


@pytest.mark.parametrize("text", ["can we do it some other day", "another time please", "any other day?", "kisi aur din aana", "किसी और दिन आना", "வேற நாள் வாங்க"])
def test_some_other_day_asks_what_to_change(text):
    w = chat(*BOOKED, text)
    assert w.replies[-1][0] in {t["ask_change"] for t in T.values()} and writes(w) == ["reattempt"]


def test_a_busy_morning_is_not_offered():
    w = chat("I'm busy in the morning tomorrow")
    assert w.conv["state"]["draft"] == {"reattempt": {}} and "28" not in w.replies[-1][0]


@pytest.mark.parametrize("text", ["I'm busy in the morning tomorrow, come in the evening", "I'm not busy tomorrow evening", "my brother will be home, I am busy tomorrow evening", "I am busy today, come tomorrow evening",
                                  "I'm busy tomorrow evening but my wife will be home", "I have a meeting tomorrow morning, evening is fine", "busy till 5 tomorrow, come in the evening", "skip today, tomorrow evening please"])
def test_a_day_that_still_suits_is_kept(text):
    assert chat(text).conv["state"]["draft"] == EVENING


@pytest.mark.parametrize("text", ["I will be home tomorrow evening", "I'm not busy tomorrow evening", "tomorrow evening is not a problem"])
def test_a_booking_that_suits_stays(text):
    w = chat(*BOOKED, text)
    assert writes(w) == ["reattempt"] and "28" in w.replies[-1][0] and not w.conv["state"]["draft"]


@pytest.mark.parametrize("lang,text", [("en", "is it confirmed for tomorrow?"), ("hinglish", "kal kitne baje aayega?"), ("hi", "कल कितने बजे आएगा?"), ("ta", "எப்போது வரும்?")])
def test_a_booked_visit_can_always_be_moved(lang, text):
    reply = chat(*BOOKED, text).replies[-1][0]
    assert reply.endswith(T[lang]["same_reattempt"].split("{slot}")[1])
    assert "Nothing more" not in reply


# ---------------------------------------------------------------- 2. payment, with and without trouble

@pytest.mark.parametrize("text", ["I don't have any problem with payment, tomorrow evening", "I do not have any issue with the payment, come tomorrow evening", "no trouble with payment, tomorrow evening", "payment ka koi issue nahi hai, kal shaam aao",
                                  "payment ki koi dikkat nahi hai, kal shaam aao", "भुगतान में कोई दिक्कत नहीं है, कल शाम आइए"])
def test_no_payment_trouble_books_the_day(text):
    w = chat(text)
    assert w.conv["status"] == "active" and w.conv["state"]["draft"] == EVENING


@pytest.mark.parametrize("text", ["upi me dikkat aa rahi hai", "payment me pareshani ho rahi hai", "payment mein gadbad hai", "I am having trouble with UPI payment", "यूपीआई में दिक्कत आ रही है", "I had no problem with payment before but now it failed"])
def test_payment_trouble_goes_to_the_desk(text):
    w = chat(text)
    assert w.conv["status"] == "needs_human" and not writes(w)


# ---------------------------------------------------------------- 3. do not send my order

@pytest.mark.parametrize("text", ["do not send my order", "don't send the parcel please", "Please do not deliver my order.", "dont bring it", "order mat bhejo", "mera order mat bhejna", "parcel mat lao", "मेरा ऑर्डर मत भेजो", "ऑर्डर मत भेजिए",
                                  "ஆர்டர் அனுப்பாதீங்க", "order anuppadhinga"])
def test_do_not_send_offers_to_cancel(text):
    w = chat(text)
    assert w.conv["state"]["draft"] == {"rto": True} and w.conv["state"]["awaiting"] == "confirm" and not writes(w)


@pytest.mark.parametrize("text", ["don't send my order today, send tomorrow evening", "aaj order mat bhejo, kal shaam ko bhejo"])
def test_do_not_send_today_is_a_booking(text):
    assert chat(text).conv["state"]["draft"] == EVENING


@pytest.mark.parametrize("text", ["don't send my order today", "do not send my order to the office", "don't send it in the morning", "kal order mat bhejo", "don't send my order back"])
def test_do_not_send_there_or_then_keeps_the_order(text):
    w = chat(text)
    assert w.conv["status"] == "active" and not w.conv["state"]["draft"].get("rto")


# ---------------------------------------------------------------- 4. what the desk may promise

@pytest.fixture
def desk():
    w = chat("hello")
    w.svc.takeover(w.cid, True)
    return w


@pytest.mark.parametrize("text", ["You can pay just 300 instead of 399", "Pay only half", "just pay ₹300", "you only pay half", "I'll credit 100 to your account", "We will adjust 100 rupees in your next order", "₹100 will be credited to you", "aap sirf 300 dena", "aadha paisa de do"])
def test_a_promise_of_money_is_held(desk, text):
    with pytest.raises(Promise):
        desk.svc.desk_message(desk.cid, text)


@pytest.mark.parametrize("text", ["Please pay the courier ₹399 in cash", "Please pay only ₹399 to the courier", "You can pay by credit card", "We can adjust the time to the evening", "Only pay the courier at the door", "Your order number is 399"])
def test_an_ordinary_message_is_sent(desk, text):
    desk.svc.desk_message(desk.cid, text)


@pytest.mark.parametrize("text", ["I'm busy right now", "in a meeting now"])
def test_busy_right_now_is_not_a_hurry(text):
    assert chat(text).replies[-1][0].startswith(T["en"]["a_later"])


def test_asking_whether_upi_is_a_problem_is_not_a_failed_payment():
    assert chat("is it a problem if I pay by upi").conv["state"]["draft"] == {"prepaid": True}
