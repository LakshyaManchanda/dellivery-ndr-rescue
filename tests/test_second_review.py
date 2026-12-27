"""The second outside review of the live site, with close variants of each message. No model runs here, so the rules answer alone."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import config, nlu
from app.llm import combine
from app.main import create_app
from app.messages import T
from app.service import Conflict, Promise

from .helpers import IST, World

SUNDAY = datetime(2026, 12, 27, 9, 0, tzinfo=IST)
MON, TUE, WED = "2026-12-28", "2026-12-29", "2026-12-30"
FLAT, NO_PIN = "Flat 5, Rose Apartments, 560038", "Flat 5, Rose Apartments, near SBI bank"
BAD_ADDRESS = {"reason": "ADDRESS_ISSUE", "remark": "Address incomplete"}


def chat(*turns, **ndr):
    w = World(SUNDAY)
    w.chat(*turns, **ndr)
    return w


def writes(w):
    return [r["kind"] for r in w.svc.db.all("SELECT kind FROM outbox ORDER BY id")]


# ---------------------------------------------------------------- 1 and 2. opt-outs

@pytest.mark.parametrize("text", [
    "ab mujhe koi msg nahi chahiye", "मुझे अब कोई मैसेज नहीं चाहिए", "enakku message venam", "இனிமே எனக்கு மெசேஜ் பண்ணாதீங்க", "message anupadhinga",
    "msg podadhinga pls", "enakku inime message panna vendam", "மெசேஜ் போடாதீங்க", "எனக்கு செய்தி அனுப்பாதீர்கள்", "sms varakoodathu",
    "I don't want any more messages from you", "please no more messages", "no need to message me", "mujhe aapke messages nahi chahiye",
    "whatsapp mat kijiye", "message bhejna band kijiye", "मुझे मैसेज करना बंद करो", "संदेश मत भेजिए", "quit messaging me", "mat bhejo message",
    "don't call me again", "I don't want calls", "mujhe call nahi chahiye", "stop calling me", "STOP CALLING ME", "stop sending"])
def test_no_more_messages_is_an_opt_out(text):
    w = chat(text)
    assert w.conv["status"] == "opted_out" and w.tms.ships["DLV1"]["opted_out"] and writes(w) == ["opt_out"]


@pytest.mark.parametrize("text", ["I don't want this", "mujhe order nahi chahiye", "msg dekha tha par order nahi chahiye", "I got your message but I don't want it", "message mila, ab nahi chahiye"])
def test_not_wanting_the_order_is_still_a_return(text):
    assert chat(text).conv["state"]["draft"] == {"rto": True}


@pytest.mark.parametrize("text", ["mujhe koi message nahi aaya", "message me before coming", "maine message nahi dekha tha", "I don't need a call, just come tomorrow morning"])
def test_talk_of_messages_is_not_an_opt_out(text):
    w = chat(text)
    assert w.conv["status"] == "active" and not writes(w) and not w.conv["state"]["draft"].get("rto")


@pytest.mark.parametrize("text", ["don't send me anything", "kuch mat bhejo", "message mila nahi chahiye", "எதுவும் அனுப்பாதீங்க"])
@pytest.mark.parametrize("answer,status,draft", [("messages", "opted_out", {}), ("stop", "opted_out", {}), ("cancel the order", "active", {"rto": True}), ("no", "active", {}),
                                                 ("come tomorrow morning", "active", {"reattempt": {"date": MON, "slot": "morning"}})])
def test_an_unclear_stop_is_asked_about(text, answer, status, draft):
    w = chat(text)
    assert w.replies[0] == [T[w.conv["lang"]]["ask_stop_or"]] and not writes(w)
    w.svc.customer_message(w.cid, answer)
    assert w.conv["status"] == status and w.conv["state"]["draft"] == draft


def test_yes_does_not_answer_which_of_two():
    w = chat("don't send me anything", "yes")
    assert w.conv["state"]["awaiting"] == "stop_or" and not writes(w)


# ---------------------------------------------------------------- 3. "stop" followed by something else

@pytest.mark.parametrize("text,slot", [
    ("stop sending your boy at night, come tomorrow morning", "morning"), ("STOP sending the boy at night, come tomorrow evening", "evening"),
    ("stop delivery today, come tomorrow evening", "evening"), ("stop calling at night, come tomorrow morning", "morning"),
    ("don't message at night, come tomorrow morning", "morning")])
def test_a_stop_with_a_day_books_the_day(text, slot):
    w = chat(text, "yes")
    assert w.tms.ships["DLV1"]["next_attempt"] == {"date": MON, "slot": slot} and writes(w) == ["reattempt"]


@pytest.mark.parametrize("text", ["stop the delivery guy from calling at midnight", "stop coming at night"])
def test_stopping_the_courier_keeps_the_order(text):
    w = chat(text, "yes")
    assert w.conv["status"] == "active" and not writes(w) and not w.conv["state"]["draft"]


def test_the_courier_is_told_not_to_call_late():
    w = chat("stop the delivery guy from calling at midnight", "tomorrow morning", "yes")
    assert "Do not call or come late at night" in w.sent("reattempt")["note"]


def test_stop_delivery_at_one_place_asks_for_the_other():
    w = chat("stop delivery at my office, bring to home tomorrow morning")
    assert w.conv["state"]["awaiting"] == "address" and not w.conv["state"]["draft"].get("rto")
    for text in (NO_PIN + ", 560038", "yes"):
        w.svc.customer_message(w.cid, text)
    assert w.tms.ships["DLV1"]["next_attempt"] == {"date": MON, "slot": "morning"} and writes(w) == ["address", "reattempt"]


@pytest.mark.parametrize("text", ["stop delivery", "stop the delivery please", "STOP DELIVERY", "stop my order now, I don't want it", "stop order and return it"])
def test_stop_delivery_alone_is_a_return(text):
    assert chat(text).conv["state"]["draft"] == {"rto": True}


def test_the_model_cannot_opt_out_someone_who_names_a_day():
    today = SUNDAY.date()
    rules = nlu.understand("stop sending your boy at night, come tomorrow morning", today)
    p = combine(rules, nlu.Parsed(intents={"opt_out", "rto"}))
    assert not p.intents & {"opt_out", "rto"}


# ---------------------------------------------------------------- 4. next week

@pytest.mark.parametrize("text", ["somvar ko agle hafte aana", "Monday next week", "next week Monday evening", "tuesday of next week", "wed next wk pls", "अगले हफ्ते सोमवार को आना",
                                  "அடுத்த வாரம் திங்கள் வாங்க", "adutha vaaram thingal vaanga"])
def test_a_weekday_next_week_goes_to_the_desk(text):
    w = chat(text)
    assert w.conv["status"] == "needs_human" and w.replies[0] == [T[w.conv["lang"]]["away"]] and not writes(w)


@pytest.mark.parametrize("text", ["not next week, come monday morning", "next monday morning", "come monday morning, next week I'm away"])
def test_this_monday_is_still_this_monday(text):
    assert chat(text).conv["state"]["draft"] == {"reattempt": {"date": MON, "slot": "morning"}}


# ---------------------------------------------------------------- 5. after a booking

@pytest.mark.parametrize("text", ["will it come today?", "Kal kitne baje aayega?", "when will it come", "what time will you come", "kal aayega na?", "कल कितने बजे आएगा?", "எப்போ வரும்?", "naalaiku varuma", "is it confirmed?"])
def test_a_question_is_answered_from_the_booking(text):
    w = chat("tomorrow evening", "yes", text)
    lang = w.conv["lang"]
    assert w.replies[-1][0].startswith(T[lang]["same_reattempt"].split("{")[0]) and "28" in w.replies[-1][0]
    assert w.conv["status"] == "resolved" and w.conv["state"]["awaiting"] is None and writes(w) == ["reattempt"]


@pytest.mark.parametrize("text,day,slot", [("I need it in the morning instead", MON, "morning"), ("mujhe subah chahiye", MON, "morning"), ("make it wednesday", WED, "evening"),
                                           ("can you come on Tuesday morning instead?", TUE, "morning")])
def test_only_what_they_change_changes(text, day, slot):
    w = chat("tomorrow evening", "yes", text)
    assert w.conv["state"]["draft"] == {"reattempt": {"date": day, "slot": slot}} and w.tms.ships["DLV1"]["next_attempt"]["slot"] == "evening"
    w.svc.customer_message(w.cid, "yes")
    assert w.tms.ships["DLV1"]["next_attempt"] == {"date": day, "slot": slot}


def test_change_the_time_asks_to_what():
    w = chat("tomorrow evening", "yes", "change the time")
    assert w.replies[-1] == [T["en"]["ask_change"]]
    w.svc.customer_message(w.cid, "morning")
    assert w.conv["state"]["draft"] == {"reattempt": {"date": MON, "slot": "morning"}}


# ---------------------------------------------------------------- 6. the address step

@pytest.mark.parametrize("text", ["why do you keep asking", "I already told you", "baar baar kyu puch rahe ho", "पता नहीं", "எத்தனை தடவை சொல்றது", "Nakshatra", "it has been 3 days"])
def test_a_complaint_is_not_a_landmark(text):
    w = chat(FLAT, text, **BAD_ADDRESS)
    assert w.conv["state"]["draft"] == {"address": {"line1": "Flat 5, Rose Apartments", "pincode": "560038"}}


@pytest.mark.parametrize("text", ["Shiv Mandir", "Sharma sweets", "opposite Phoenix", "metro station ke paas", "SBI ATM"])
def test_a_place_is_a_landmark(text):
    w = chat(FLAT, text, **BAD_ADDRESS)
    assert w.conv["state"]["awaiting"] == "confirm" and w.conv["state"]["draft"]["address"]["landmark"]


def test_the_same_question_is_asked_twice_and_then_a_person_helps():
    w = chat(NO_PIN, "I dont know the pincode", "I really have no idea about pincode", **BAD_ADDRESS)
    assert w.conv["status"] == "needs_human" and w.conv["note"] == "customer could not complete the address" and w.replies[-1] == [T["en"]["address_help"]]
    w.svc.customer_message(w.cid, "560038")  # they found it after all
    w.svc.customer_message(w.cid, "yes")
    assert writes(w) == ["address"] and w.tms.ships["DLV1"]["address"]["landmark"] == "SBI bank"


def test_a_day_given_at_the_address_step_is_kept():
    w = chat("come tomorrow morning", NO_PIN + ", 560038", "yes", **BAD_ADDRESS)
    assert w.tms.ships["DLV1"]["next_attempt"] == {"date": MON, "slot": "morning"}
    w = chat(FLAT, "just come tomorrow evening near SBI bank", **BAD_ADDRESS)
    assert w.conv["state"]["draft"]["address"]["landmark"] == "SBI bank" and w.conv["state"]["draft"]["reattempt"] == {"date": MON, "slot": "evening"}


# ---------------------------------------------------------------- 7. payments

@pytest.mark.parametrize("text", ["payment failed, money got deducted", "link is not opening", "paise kat gaye par payment nahi hua", "link nahi khul raha", "पैसे कट गए", "लिंक नहीं खुल रहा",
                                  "லிங்க் ஓபன் ஆகல", "பணம் கட் ஆயிடுச்சு", "upi not working", "I paid twice", "transaction declined"])
@pytest.mark.parametrize("before", [(), ("pay online",), ("pay online", "yes"), ("tomorrow evening",), ("tomorrow evening", "yes")])
def test_payment_trouble_reaches_the_desk_at_every_step(before, text):
    w = chat(*before, text)
    assert w.conv["status"] == "needs_human" and "payment problem" in w.conv["note"]
    assert w.replies[-1][0].startswith(T[w.conv["lang"]]["pay_problem"])


def test_payment_trouble_at_the_address_step():
    w = chat(FLAT, "link is not opening", **BAD_ADDRESS)
    assert w.conv["status"] == "needs_human" and w.conv["state"]["draft"]["address"]["pincode"] == "560038"


@pytest.mark.parametrize("text", ["I will pay cash, no problem, tomorrow evening", "no problem with payment, come tomorrow evening", "payment online karna hai", "my phone was not working"])
def test_not_payment_trouble(text):
    assert chat(text).conv["status"] == "active"


# ---------------------------------------------------------------- 8 and 9

def test_off_a_road_is_not_a_discount():
    w = chat("It is house 45 off MG Road, behind Trinity church, pincode 560038", **BAD_ADDRESS)
    assert w.replies[0][0].startswith("Please check: deliver to House 45 off MG Road (landmark: Behind Trinity church)")
    for text in ("give 50 off", "100 rs off karo", "45 off please"):
        assert "refund" in chat(text).replies[0][0]


@pytest.mark.parametrize("text,slot", [
    ("I won't be there tomorrow but my mother will, morning is ok", "morning"), ("I will not be home tomorrow but my wife will be home, come in the evening", "evening"),
    ("tomorrow I'm not available but the guard will take it, evening", "evening"), ("kal main ghar pe nahi hu lekin mummy hongi, subah aana", "morning"),
    ("நாளை நான் வீட்டில் இல்லை, அம்மா இருப்பாங்க, காலை வாங்க", "morning")])
def test_someone_else_is_at_home(text, slot):
    assert chat(text).conv["state"]["draft"] == {"reattempt": {"date": MON, "slot": slot}}


@pytest.mark.parametrize("text", ["nobody will be home tomorrow", "my mother will not be home tomorrow", "I can't be there tomorrow and neither will my wife", "kal ghar pe koi nahi hoga"])
def test_nobody_is_at_home(text):
    assert chat(text).conv["state"]["avoid"] == [MON]


# ---------------------------------------------------------------- 10. what the desk may promise

@pytest.mark.parametrize("text", ["We will give you 50% discount and full refund", "delivery will be free", "aapke paise wapas mil jayenge", "हम छूट देंगे", "பணம் திருப்பி தருவோம்"])
def test_a_desk_promise_needs_a_second_look(text):
    w = chat("hello")
    w.svc.takeover(w.cid, True)
    n = len(w.svc.messages(w.cid))
    with pytest.raises(Promise):
        w.svc.desk_message(w.cid, text)
    assert len(w.svc.messages(w.cid)) == n
    w.svc.desk_message(w.cid, text, confirmed=True)
    assert len(w.svc.messages(w.cid)) == n + 1 and w.svc.db.one("SELECT 1 FROM events WHERE kind='promise_confirmed'")


def test_ordinary_desk_messages_go_out():
    w = chat("hello")
    w.svc.takeover(w.cid, True)
    for text in ("Are you free tomorrow evening?", "Feel free to call us", "Is it house 45 off MG Road?"):
        w.svc.desk_message(w.cid, text)


def test_the_api_asks_too(monkeypatch):
    monkeypatch.setattr(config, "OPS_USERS", {})
    monkeypatch.setattr(config, "DEMO_PASSWORD", "")
    monkeypatch.setattr(config, "OPS_PASSWORD", "shared")
    w = chat("hello")
    w.svc.takeover(w.cid, True)
    web = TestClient(create_app(w.svc, background=False))
    send = lambda **kw: web.post(f"/api/ops/conversations/{w.cid}/messages", auth=("ops", "shared"), headers={"X-Ops": "1"}, json={"text": "Full refund for you", **kw})
    r = send()
    assert r.status_code == 409 and r.json()["promise"] is True
    assert send(confirmed=True).status_code == 200
    assert issubclass(Promise, Conflict)


# ---------------------------------------------------------------- 11. contact within 30 minutes

def test_parcels_that_failed_before_we_started_are_counted_apart(monkeypatch):
    monkeypatch.setattr(config, "TMS_API_KEY", "k")
    w = World(SUNDAY + timedelta(hours=1))  # the fake TMS reports failures at 9:30
    for i in range(5):
        w.tms.add(f"OLD{i}", phone=f"987650000{i}")
    w.svc.poll()
    w.svc.outreach(1)
    m = w.svc.metrics()
    assert (m["contacted_within_30_min_pct"], m["timed_cases"], m["older_waiting"], m["older_contacted"], m["waiting"]) == (None, 0, 4, 1, 4)
    for i, late in enumerate((5, 50)):  # two new failures: one is contacted at once, one waits
        awb = w.tms.add(f"NEW{i}", phone=f"987651000{i}")
        w.tms.ndrs[awb]["attempted_at"] = w.now.astimezone(IST).isoformat()
        w.svc.poll()
        if late == 5:
            w.forward(minutes=5)
            w.svc.start(awb, "k", "webhook")
            w.svc.db.run("UPDATE ndrs SET handled=1 WHERE awb=?", awb)
    w.forward(minutes=50)
    m = w.svc.metrics()
    assert (m["contacted_within_30_min_pct"], m["timed_cases"], m["older_waiting"], m["median_minutes_to_contact"]) == (50.0, 2, 4, 5)


def test_a_restart_keeps_the_first_start_time():
    w = World(SUNDAY)
    first = w.svc.metrics()["started_at"]
    w.forward(days=1)
    from app.service import Service
    assert Service(w.svc.db, w.client, w.svc.reader, lambda: w.now).metrics()["started_at"] == first
