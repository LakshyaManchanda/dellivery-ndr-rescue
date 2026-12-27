"""Days and times the customer asks us not to come, with close variants of each message. No model runs here."""
from datetime import datetime

import pytest

from app.messages import T
from app.service import Promise

from .helpers import IST, World

SUNDAY = datetime(2026, 12, 27, 9, 0, tzinfo=IST)
MON, TUE, WED = "2026-12-28", "2026-12-29", "2026-12-30"
BOOKED = ("tomorrow evening", "yes")
EVENING = {"reattempt": {"date": MON, "slot": "evening"}}


def chat(*turns):
    w = World(SUNDAY)
    w.chat(*turns)
    return w


def writes(w):
    return [r["kind"] for r in w.svc.db.all("SELECT kind FROM outbox ORDER BY id")]


# ---------------------------------------------------------------- 1. do not come on that day

@pytest.mark.parametrize("before", [(), BOOKED])
@pytest.mark.parametrize("text", ["do not deliver tomorrow", "Please don't deliver it tomorrow", "do not come tomorrow evening", "don't bring it tomorrow", "don't send anyone tomorrow", "never come tomorrow", "tomorrow don't come",
                                  "there will be nobody tomorrow", "there will be no one tomorrow", "kal delivery mat karna", "kal order mat bhejna", "kal mat aana", "कल डिलीवरी मत करना", "நாளைக்கு வர வேண்டாம்"])
def test_a_refused_day_is_not_offered(before, text):
    w = chat(*before, text)
    assert w.conv["state"]["avoid"] == [MON] and w.conv["state"]["awaiting"] == "slot"
    assert "28" not in w.replies[-1][0] and "29" in w.replies[-1][0]
    w.svc.customer_message(w.cid, "tuesday morning")
    w.svc.customer_message(w.cid, "yes")
    assert w.tms.ships["DLV1"]["next_attempt"] == {"date": TUE, "slot": "morning"}


def test_not_today_leaves_the_other_days():
    reply = chat("don't send it today").replies[-1][0]
    assert "27" not in reply and "28" in reply


@pytest.mark.parametrize("text", ["don't deliver in the morning", "don't come in the morning"])
def test_a_refused_time_is_not_offered(text):
    w = chat(*BOOKED, text)
    assert not w.conv["state"]["draft"] and writes(w) == ["reattempt"] and "morning" not in w.replies[-1][0]


@pytest.mark.parametrize("text,date,slot", [
    ("don't deliver tomorrow, come wednesday morning", WED, "morning"), ("don't come before 5 tomorrow", MON, "evening"), ("don't deliver in the morning, come tomorrow evening", MON, "evening"),
    ("don't deliver tomorrow morning, evening is fine", MON, "evening"), ("don't bring it late, tomorrow evening", MON, "evening"), ("why don't you come tomorrow evening", MON, "evening"),
    ("don't come today, tomorrow evening", MON, "evening")])
def test_the_day_they_do_want_is_kept(text, date, slot):
    assert chat(text).conv["state"]["draft"] == {"reattempt": {"date": date, "slot": slot}}


@pytest.mark.parametrize("text", ["don't send the same boy tomorrow", "if you don't deliver tomorrow I will cancel"])
def test_tomorrow_still_stands(text):
    assert chat(text).conv["state"]["draft"] == {"reattempt": {"date": MON}}


def test_do_not_send_it_offers_to_cancel():
    assert chat("don't send it").conv["state"]["draft"] == {"rto": True}


# ---------------------------------------------------------------- 2. tomorrow still suits

def test_no_longer_busy():
    assert chat("I'm no longer busy tomorrow evening").conv["state"]["draft"] == EVENING


@pytest.mark.parametrize("text", ["I'm busy tomorrow but leave it with my neighbour", "busy tomorrow. guard ko de dena", "I have to go out tomorrow, leave it with the guard", "I can't take it tomorrow, give it to the guard"])
def test_someone_else_can_take_it(text):
    w = chat(text)
    assert w.conv["state"]["draft"] == {"reattempt": {"date": MON}} and w.conv["state"]["awaiting"] == "slot"


def test_do_not_come_is_not_undone_by_the_guard():
    assert chat("don't come tomorrow, leave it with the guard").conv["state"]["avoid"] == [MON]


# ---------------------------------------------------------------- 3. from one day to another

@pytest.mark.parametrize("text", ["busy monday to tuesday", "I'm busy from monday to tuesday", "busy monday - tuesday", "monday se tuesday tak busy hu", "not available monday to tuesday", "don't come monday to tuesday", "सोमवार से मंगलवार तक व्यस्त हूँ"])
def test_a_busy_stretch_rules_out_each_day(text):
    w = chat(text)
    assert w.conv["state"]["avoid"] == [MON, TUE] and "30" in w.replies[-1][0]
    assert "28" not in w.replies[-1][0] and "29" not in w.replies[-1][0]


@pytest.mark.parametrize("turns", [["busy monday to wednesday"], ["busy till wednesday"], ["I'm busy tomorrow", "busy on tuesday too", "wednesday also busy"]])
def test_no_day_left_goes_to_the_desk(turns):
    w = chat(*turns)
    assert w.conv["status"] == "needs_human" and w.replies[-1][0] == T["en"]["away"] and not writes(w)


def test_two_busy_days_leave_the_one_between():
    w = chat("I'm busy monday and wednesday")
    assert w.conv["state"]["avoid"] == [MON, WED] and "29" in w.replies[-1][0]


@pytest.mark.parametrize("text,date", [("available monday to wednesday", MON), ("busy monday to wednesday aana", WED)])
def test_a_stretch_that_suits_is_kept(text, date):
    assert chat(text).conv["state"]["draft"] == {"reattempt": {"date": date}}


# ---------------------------------------------------------------- 4. what the desk may promise

@pytest.fixture
def desk():
    w = chat("hello")
    w.svc.takeover(w.cid, True)
    return w


@pytest.mark.parametrize("text", ["You do not have to pay", "You don't need to pay.", "No need to pay", "You pay nothing", "I'll knock off 100", "I will knock ₹100 off", "400 ki jagah 300 de dena", "400 की जगह 300 दे देना", "aapko kuch nahi dena hai", "सिर्फ ₹300 दीजिए"])
def test_a_promise_of_money_is_held(desk, text):
    with pytest.raises(Promise):
        desk.svc.desk_message(desk.cid, text)


@pytest.mark.parametrize("text", ["सिर्फ ₹399 दीजिए", "Please pay the courier ₹399 in cash", "You do not have to pay now, pay at the door", "You do not have to pay online", "The courier will knock on door 302"])
def test_an_ordinary_message_is_sent(desk, text):
    desk.svc.desk_message(desk.cid, text)
