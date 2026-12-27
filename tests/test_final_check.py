"""The last outside review before submitting, with close variants of each message. No model runs here."""
from datetime import datetime

import pytest

from app import nlu
from app.llm import combine
from app.messages import T
from app.service import Promise

from .helpers import IST, World

SUNDAY = datetime(2026, 12, 27, 9, 0, tzinfo=IST)
MON, TUE, WED = "2026-12-28", "2026-12-29", "2026-12-30"
BOOKED = ("tomorrow evening", "yes")


def chat(*turns):
    w = World(SUNDAY)
    w.chat(*turns)
    return w


def writes(w):
    return [r["kind"] for r in w.svc.db.all("SELECT kind FROM outbox ORDER BY id")]


# ---------------------------------------------------------------- 1. a day they cannot take it

CANNOT = ["sorry I can't take it tomorrow", "sorry I can’t take it tomorrow", "I cannot take it tomorrow", "I can't do tomorrow", "can't collect it tomorrow", "unable to receive tomorrow", "unable to collect it tomorrow",
          "won't be able to accept the parcel tomorrow", "i am not able to take it tomorrow", "tomorrow evening I can't receive it", "tomorrow won't do", "I have to go out tomorrow evening", "I'm going out tomorrow evening",
          "I will be out tomorrow evening", "kal to nahi le paunga", "kal shaam ko bahar jaana hai", "कल शाम बाहर जाना है", "நாளைக்கு வாங்க முடியாது"]


@pytest.mark.parametrize("before", [(), BOOKED])
@pytest.mark.parametrize("text", CANNOT)
def test_a_day_they_cannot_take_it_is_ruled_out(before, text):
    w = chat(*before, text)
    assert w.conv["state"]["avoid"] == [MON] and w.conv["state"]["awaiting"] == "slot" and w.conv["state"]["draft"] == {"reattempt": {}}
    assert "28" not in w.replies[-1][0] and "29" in w.replies[-1][0]
    w.svc.customer_message(w.cid, "tuesday morning")
    w.svc.customer_message(w.cid, "yes")
    assert w.tms.ships["DLV1"]["next_attempt"] == {"date": TUE, "slot": "morning"}


@pytest.mark.parametrize("text,day,slot", [
    ("can't wait to get it tomorrow evening", MON, "evening"), ("can't take it till tuesday evening", TUE, "evening"), ("I couldn't receive it today, come tomorrow evening", MON, "evening"),
    ("can't take it tomorrow come tuesday morning", TUE, "morning"), ("can't take it tomorrow evening, morning is ok", MON, "morning"), ("I can't do evenings, tomorrow morning", MON, "morning"),
    ("I can't do tomorrow or tuesday, wednesday morning ok", WED, "morning"), ("have to go out tomorrow evening, come in the morning", MON, "morning"),
    ("come tomorrow evening I will be out in the morning", MON, "evening"), ("I don't have to go out tomorrow, come evening", MON, "evening"), ("I can't take calls tomorrow, come tomorrow evening", MON, "evening"),
    ("I can't take it tomorrow but my wife will, evening", MON, "evening"), ("cannot pay online, come tomorrow evening", MON, "evening"), ("kal to nahi le paunga, parso shaam aana", TUE, "evening")])
def test_the_day_that_suits_is_still_read(text, day, slot):
    assert chat(text).conv["state"]["draft"] == {"reattempt": {"date": day, "slot": slot}}


@pytest.mark.parametrize("text", ["I can't take it in the evening", "I can't take it", "I have to go out then"])
def test_a_booked_visit_that_does_not_suit_is_not_called_set(text):
    w = chat(*BOOKED, text)
    assert w.replies[-1] == [T["en"]["ask_change"]]


def test_looking_forward_to_a_booked_visit_changes_nothing():
    w = chat(*BOOKED, "can't wait to get it tomorrow")
    assert w.conv["status"] == "resolved" and writes(w) == ["reattempt"]


def test_a_missed_attempt_is_not_a_wish_to_change():
    assert not nlu.understand("sorry I could not receive it", SUNDAY.date()).wants_change


def test_the_model_cannot_bring_back_a_day_they_turned_down():
    rules = nlu.understand("I can't take it tomorrow", SUNDAY.date())
    p = combine(rules, nlu.Parsed(dates=list(rules.avoid)))
    assert not p.dates and p.avoid == rules.avoid


# ---------------------------------------------------------------- 2. payments that are fine

@pytest.mark.parametrize("text", [
    "no payment issue, come tomorrow evening", "payment is not a problem, come tomorrow evening", "payment ka koi issue nahi hai, kal shaam aao", "payment won't be an issue, tomorrow evening",
    "no payment problem tomorrow evening", "payment problem nahi hai, kal shaam aana"])
def test_no_payment_issue_books_the_day(text):
    w = chat(text)
    assert w.conv["status"] == "active" and w.conv["state"]["draft"] == {"reattempt": {"date": MON, "slot": "evening"}}


@pytest.mark.parametrize("text", ["payment issue aa raha hai", "no, payment issue", "payment issue nahi solve hua", "payment is not working, problem", "no payment issues but link not opening", "payment no problem but money got deducted"])
def test_real_payment_trouble_still_reaches_the_desk(text):
    assert chat(text).conv["status"] == "needs_human"


# ---------------------------------------------------------------- 3. stop sending the order

@pytest.mark.parametrize("text", ["stop sending my order", "stop sending the parcel", "stop bringing my order please", "stop delivering the item", "please stop sending this package.", "stop delivering"])
def test_stop_sending_the_order_offers_to_cancel(text):
    w = chat(text)
    assert w.conv["state"]["draft"] == {"rto": True} and w.conv["state"]["awaiting"] == "confirm" and not writes(w)


@pytest.mark.parametrize("text", ["stop sending your boy at night, come tomorrow morning", "stop delivering at night", "stop delivering to neighbours", "stop sending my order to the office", "stop sending my order today, come tomorrow evening"])
def test_stopping_a_person_place_or_time_keeps_the_order(text):
    w = chat(text)
    assert w.conv["status"] == "active" and not w.conv["state"]["draft"].get("rto")


# ---------------------------------------------------------------- 4. updates, reminders and alerts are messages

@pytest.mark.parametrize("text", ["I don't need these updates", "no more updates please", "stop the reminders please", "no alerts please", "stop sending order updates", "stop sending my order messages", "updates nahi chahiye",
                                  "reminders band karo", "अपडेट मत भेजो", "அப்டேட் வேண்டாம்"])
def test_no_more_updates_is_an_opt_out(text):
    w = chat(text)
    assert w.conv["status"] == "opted_out" and writes(w) == ["opt_out"]


@pytest.mark.parametrize("text", ["no update on my order yet", "no updates on my order yet", "no more updates since yesterday?", "you never send updates", "updates nahi bhej rahe ho aap log", "koi update nahi mila",
                                  "I don't want to miss updates", "address update mat karo", "please keep sending updates"])
def test_a_complaint_about_updates_is_not_an_opt_out(text):
    w = chat(text)
    assert w.conv["status"] == "active" and not writes(w)


# ---------------------------------------------------------------- 5. day after tomorrow

@pytest.mark.parametrize("text", ["day aftr tomorrow evening", "day aft tmrw evening", "day afr tommorow evening", "dayafter tomorrow evening", "day aftertomorrow evening", "the day aftr tmr evening"])
def test_a_typo_in_day_after_tomorrow(text):
    assert chat(text).conv["state"]["draft"] == {"reattempt": {"date": TUE, "slot": "evening"}}


@pytest.mark.parametrize("text", ["tomorrow aftr 5", "aft 5 pm tomorrow"])
def test_after_an_hour_tomorrow_is_still_tomorrow(text):
    assert chat(text).conv["state"]["draft"] == {"reattempt": {"date": MON, "slot": "evening"}}


# ---------------------------------------------------------------- 6. what the desk may promise

@pytest.mark.parametrize("text", [
    "You will not be charged for delivery", "You won't be charged extra", "no delivery charge", "I will reduce the price by 50 rupees", "aapko 100 rupaye wapas milenge", "₹100 off", "50 off for you", "100 kam kar denge",
    "price kam kar denge", "you will get 100 rupees back", "your money will be returned", "100 रुपये वापस मिलेंगे", "50 ரூபாய் குறைக்கிறோம்"])
def test_a_promise_of_money_is_held(text):
    w = chat("hello")
    w.svc.takeover(w.cid, True)
    with pytest.raises(Promise):
        w.svc.desk_message(w.cid, text)


def test_ordinary_desk_messages_still_go_out():
    w = chat("hello")
    w.svc.takeover(w.cid, True)
    for text in ("Is it house 45 off MG Road?", "Is it 12 off Hill Road, Bandra?", "Please keep 500 rupees ready", "Please charge your phone, the courier will call", "The courier is off today", "Kam se kam 10 minute lagenge"):
        w.svc.desk_message(w.cid, text)
