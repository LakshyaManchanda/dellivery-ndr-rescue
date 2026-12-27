"""Messages and workflows from an outside review of the live site. Each one went wrong before it was fixed."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, nlu, telegram, voice
from app.llm import combine
from app.main import create_app
from app.messages import T
from app.service import Conflict

from .helpers import IST, World

MONDAY = datetime(2026, 12, 28, 9, 0, tzinfo=IST)
TUE, WED, THU = "2026-12-29", "2026-12-30", "2026-12-31"


def booked(*turns, **ndr):
    w = World(MONDAY)
    s = w.chat(*turns, **ndr)
    return s["next_attempt"], w


@pytest.mark.parametrize("text,day,slot", [
    ("bhai parso dopahar ko bhej dena, kal main bahar hu", WED, "afternoon"),
    ("Wednesday evening please, tomorrow I have an exam", WED, "evening"),
    ("परसों शाम को भेजना, कल मुझे बाहर जाना है", WED, "evening"),
    ("புதன்கிழமை காலை வாங்க, நாளை வேலை இருக்கு", WED, "morning"),
    ("I'm out on Monday so come Tuesday afternoon", TUE, "afternoon"),
    ("Mangalwar shaam ko aana, kal office hai", TUE, "evening"),
    ("Mangalwar shaam ko aana, aaj office hai", TUE, "evening"),
    ("kal shaadi hai ghar mein, budhwar subah bhej do", WED, "morning"),
    ("busy tomorrow come Wednesday evening", WED, "evening"),
    ("Thursday morning works, on Wednesday morning I am at the hospital", THU, "morning"),
    ("parso subah aana kyunki kal shaam ko shaadi hai", WED, "morning"),
    ("shaam ko aana kal, subah office hai", TUE, "evening"),
    ("Tuesday after office, 7 pm", TUE, "evening"),
    ("tomorrow before lunch", TUE, "morning"), ("wednesday pre-lunch", WED, "morning"), ("kal lunch se pehle", TUE, "morning"),
    ("tomorrow at lunch", TUE, "afternoon"), ("tomorrow after lunch", TUE, "afternoon"), ("कल दोपहर से पहले", TUE, "morning"),
    ("tuesday between 10 and 12", TUE, "morning"), ("kal 4 se 6 ke beech", TUE, "evening"), ("Tuesday 10-12", TUE, "morning"),
    ("tomorrow 2 to 4", TUE, "afternoon"), ("come at 11 tomorrow", TUE, "morning"), ("mangal ko nahi budh ko shaam", WED, "evening"),
    ("come on tuesday not wednesday, evening", TUE, "evening"), ("main kal shaam 5 baje ghar pahunchunga, uske baad aana", TUE, "evening"),
    ("will be in Pune tomorrow, wednesday after 5 is good", WED, "evening"), ("naalaiku velai irukku, budhan maalai vaanga", WED, "evening")])
def test_the_day_and_time_they_want(text, day, slot):
    got, w = booked(text, "yes")
    assert got == {"date": day, "slot": slot}, w.replies


@pytest.mark.parametrize("text", ["Tuesday or Wednesday evening", "either Tuesday or Wednesday works, evening", "kal ya parso shaam ko", "Tuesday 30 Dec evening"])
def test_two_days_are_asked_about(text):
    got, w = booked(text)
    assert not got and w.conv["state"]["which"] == [TUE, WED] and not w.svc.db.all("SELECT 1 FROM outbox")
    w.svc.customer_message(w.cid, "Wednesday")
    w.svc.customer_message(w.cid, "yes")
    assert w.tms.ships["DLV1"]["next_attempt"] == {"date": WED, "slot": "evening"}


def test_either_day_is_fine():
    got, w = booked("Tuesday or Wednesday evening", "any time", "yes")
    assert got == {"date": TUE, "slot": "evening"}


def test_a_day_away_is_not_a_booking():
    got, w = booked("kal main bahar hu")
    assert w.conv["state"]["avoid"] == [TUE] and w.conv["state"]["awaiting"] == "slot"


def test_the_hour_they_are_busy_is_not_the_time_they_want():
    got, w = booked("kal meeting hai 11 baje, uske baad aana")
    assert w.conv["state"]["draft"] == {"reattempt": {"date": TUE}} and w.conv["state"]["awaiting"] == "slot"


def test_a_wrong_flat_number_is_an_address_problem():
    got, w = booked("flat ka number galat hai")
    assert w.conv["status"] == "active" and w.conv["state"]["awaiting"] == "address"


def test_a_corrected_day_still_wins():
    got, w = booked("Tuesday evening, sorry, Wednesday evening", "yes")
    assert got == {"date": WED, "slot": "evening"}


@pytest.mark.parametrize("text", ["காசு திருப்பி தருவீங்களா", "பணம் திருப்பி கிடைக்குமா?", "Will I get a refund if I return it?", "paise wapas milenge?", "will you return my money", "mera paisa wapas karo", "paisa kab wapas milega"])
def test_a_refund_question_never_returns_the_order(text):
    w = World(MONDAY)
    s = w.chat(text, "yes")
    assert s["status"] == "NDR" and w.replies[0][0].startswith(T[w.conv["lang"]]["refund_unpaid"])


def test_a_refund_question_after_paying_online_goes_to_the_desk():
    w = World(MONDAY)
    w.chat("I want to pay online", "yes", "when do I get my refund?")
    assert w.conv["status"] == "needs_human"


@pytest.mark.parametrize("text", [
    "maine to order kiya hi nahi, koi galti hai", "मैंने कुछ मंगाया ही नहीं", "मैंने ये ऑर्डर किया ही नहीं", "நான் எதுவும் ஆர்டர் செய்யல",
    "venam, return pannidunga", "maine kuch mangwaya hi nahi", "திருப்பி அனுப்புங்க", "எனக்கு வேணாம்", "i never placed any order", "ye order maine nahi kiya", "wrong order, i didn't buy this"])
def test_not_ordered_or_not_wanted(text):
    w = World(MONDAY)
    s = w.chat(text)
    assert s["status"] == "NDR" and w.conv["state"]["draft"] == {"rto": True}
    w.svc.customer_message(w.cid, "yes")
    assert w.tms.ships["DLV1"]["status"] == "RTO_CONFIRMED"


@pytest.mark.parametrize("text", ["band karo ye sab", "ab bas band karo", "ये सब बंद करो", "stop all this", "leave me alone, stop all this", "இதெல்லாம் நிறுத்துங்க"])
def test_other_ways_to_say_stop(text):
    w = World(MONDAY)
    assert w.chat(text)["opted_out"] and w.conv["status"] == "opted_out"


@pytest.mark.parametrize("text", ["shop band hai kal", "phone band tha", "stop the delivery"])
def test_not_a_stop(text):
    assert "opt_out" not in nlu.understand(text, MONDAY.date()).intents


@pytest.mark.parametrize("text,yes", [("फोन पे से पैसे दे दूँ?", 1), ("ஜி பே பண்ணலாமா", 1), ("गूगल पे कर दूँ", 1), ("फोन पे बात करनी है", 0), ("phone pe baat karo", 0)])
def test_payment_apps_in_other_scripts(text, yes):
    assert ("prepaid" in nlu.understand(text, MONDAY.date()).intents) == bool(yes)


def test_a_bare_address_does_not_change_the_language():
    w = World(MONDAY)
    w.chat("221B Baker Residency, 5th Main, HSR Layout, opp. Decathlon, 560102", reason="ADDRESS_ISSUE")
    assert w.replies[0][0].startswith("Please check: deliver to 221B Baker Residency, 5th Main, HSR Layout (landmark: Opposite Decathlon)")
    assert nlu.detect_language("main ghar par nahi hoon", "en") == "hinglish"


def test_no_keeps_the_day():
    got, w = booked("tomorrow morning", "no", "evening", "yes")
    assert got == {"date": TUE, "slot": "evening"}


def test_yes_after_no_books_nothing():
    got, w = booked("tomorrow morning", "no", "yes")
    assert not got


def test_a_customer_who_says_the_address_is_right_is_not_asked_twice():
    w = World(MONDAY)
    s = w.chat("Address wahi hai, courier ko bolo phone kare", "kal shaam", "haan", reason="ADDRESS_ISSUE")
    assert s["next_attempt"] == {"date": TUE, "slot": "evening"} and "Call before delivery" in w.sent("reattempt")["note"]
    w = World(MONDAY)
    w.chat("the address is correct", "the address is correct", reason="ADDRESS_ISSUE")
    assert "landmark" in w.replies[0][0] and "Which day" in w.replies[1][0]


def test_away_for_longer_goes_to_the_desk_at_once():
    w = World(MONDAY)
    w.chat("Mai gaon me hu 10 din baad aaunga")
    assert w.conv["status"] == "needs_human" and "Available" not in w.replies[0][0]
    w = World(MONDAY)
    w.chat("going to delhi, back next monday")
    assert w.conv["status"] == "needs_human"
    w = World(MONDAY)
    w.chat("10 din baad bhej dena")  # they want it later, but may be home: offer the days first
    assert w.conv["status"] == "active"


# ---------------------------------------------------------------- the model as a second reader

def test_the_model_is_asked_about_risky_messages():
    read = lambda t: nlu.unsure(nlu.understand(t, MONDAY.date()))
    assert read("parso aana, kal bahar hu") and read("return karna hai, refund milega") and read("subah nahi, shaam ko kal")
    assert not read("tomorrow evening")


def test_when_the_readers_disagree_the_customer_decides():
    day = MONDAY.date() + timedelta(days=1)
    rules, model = nlu.Parsed(dates=[day], slot="evening"), nlu.Parsed(dates=[day + timedelta(days=1)], slot="morning")
    both = combine(rules, model)
    assert both.date is None and both.choice == [day, day + timedelta(days=1)] and both.slot is None


# ---------------------------------------------------------------- workflow

def test_a_chat_handed_back_with_a_visit_is_left_alone(monkeypatch):
    monkeypatch.setattr(config, "VOICE_CALLS", True)
    w = World(MONDAY)
    w.chat()
    w.svc.takeover(w.cid, True)
    w.svc.desk_write(w.cid, "reattempt", {"date": TUE, "slot": "evening"})
    w.svc.takeover(w.cid, False)
    assert w.conv["status"] == "resolved"
    w.svc.db.update_conv(w.cid, status="active")  # even if something made it active again
    n = len(w.svc.messages(w.cid))
    for _ in range(5):
        w.forward(minutes=61)
        w.svc.run_reminders()
    assert len(w.svc.messages(w.cid)) == n and not voice.row(w.svc, w.cid) and w.conv["status"] == "active"


def test_the_desk_corrects_an_address_and_switches_payment(monkeypatch):
    monkeypatch.setattr(config, "OPS_PASSWORD", "pw")
    w = World(MONDAY)
    s = w.chat(reason="ADDRESS_ISSUE")
    good = {"line1": "Flat 302, Shanti Apartments", "landmark": "SBI ATM", "pincode": "560038"}
    with pytest.raises(Conflict):
        w.svc.desk_write(w.cid, "address", good)  # not taken over
    w.svc.takeover(w.cid, True)
    n = len(w.svc.messages(w.cid))
    for bad in ({**good, "pincode": "56003"}, {**good, "pincode": "302001"}, {**good, "line1": " "}):
        with pytest.raises(Conflict):
            w.svc.desk_write(w.cid, "address", bad)
    assert len(w.svc.messages(w.cid)) == n and not w.tms.events("DLV1", "ADDRESS_UPDATED")
    assert w.svc.desk_write(w.cid, "address", good) == "ok" and w.svc.desk_write(w.cid, "prepaid", {}) == "ok"
    assert w.tms.ships["DLV1"]["address"] == {**good, "city": "Bengaluru"} and s["awb"] == "DLV1"
    web = TestClient(create_app(w.svc, eval_hooks=True, background=False))
    seen = web.get(f"/api/ops/conversations/{w.cid}", auth=(config.OPS_USER, "pw")).json()
    assert seen["shipment"]["address"]["line1"] == good["line1"] and seen["online"]
    for again in ("address", "prepaid"):
        with pytest.raises(Conflict):
            w.svc.desk_write(w.cid, again, good)
    assert w.conv["status"] == "human"


def test_an_unpaid_visit_is_explained_and_shown_to_the_desk():
    w = World(MONDAY)
    s = w.chat("I want to pay online", "yes", "tomorrow evening", "yes")
    assert "If it is not paid by then" in w.replies[3][0] and w.svc.metrics()["unpaid"] == 1
    s = w.tms.ships["DLV1"]
    w.svc.check_payments()
    assert w.svc.metrics()["unpaid"] == 1
    s["payment_mode"] = "PREPAID"
    w.forward(minutes=31)
    w.svc.check_payments()
    assert w.svc.metrics()["unpaid"] == 0


def test_a_cash_visit_says_nothing_about_payment():
    got, w = booked("tomorrow evening", "yes")
    assert "pay" not in w.replies[1][0].lower() and w.svc.metrics()["unpaid"] == 0


def test_a_slow_tms_during_a_call_is_not_a_handover(monkeypatch):
    monkeypatch.setattr(config, "VOICE_CALLS", True)
    w = World(MONDAY)
    w.chat()
    voice.place(w.svc, w.cid)
    voice.answer(w.svc, w.cid)
    for key in "23":
        voice.press(w.svc, w.cid, key)
    w.tms.fail = 1.0
    last = voice.press(w.svc, w.cid, "1")
    assert last["over"] and "We are saving this now" in " ".join(last["say"]) and w.conv["status"] == "active"
    w.tms.fail = 0
    w.svc.flush_outbox()
    assert w.conv["status"] == "resolved" and len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1


def test_no_reminder_while_a_write_is_waiting():
    w = World(MONDAY)
    w.chat("tomorrow evening")
    w.tms.fail = 1.0
    w.svc.customer_message(w.cid, "yes")
    n = len(w.svc.messages(w.cid))
    w.forward(minutes=90)
    w.svc.run_reminders()
    assert len(w.svc.messages(w.cid)) == n


def test_outreach_stops_after_the_trial_batch(monkeypatch):
    monkeypatch.setattr(config, "TMS_API_KEY", "k")
    monkeypatch.setattr(config, "OUTREACH_MAX", 2)
    w = World(MONDAY)
    w.forward(hours=2)
    for i in range(5):
        w.tms.add(awb=f"A{i}", phone=f"916702152{i}")
    w.svc.poll()
    for _ in range(4):
        w.svc.outreach(2)
    assert w.svc.webhook("A4") is None or w.svc.outreach_left() == 0
    m = w.svc.metrics()
    assert m["contacted"] == 2 and m["median_minutes_to_contact"] == 90


# ---------------------------------------------------------------- web

def test_head_requests_and_named_logins(monkeypatch):
    monkeypatch.setattr(config, "OPS_USERS", {"asha": "a-pass", "ravi": "r-pass"})
    monkeypatch.setattr(config, "DEMO_PASSWORD", "")
    monkeypatch.setattr(config, "OPS_PASSWORD", "shared")
    w = World(MONDAY)
    w.chat()
    web = TestClient(create_app(w.svc, eval_hooks=True, background=False))
    assert web.head("/").status_code == web.head("/healthz").status_code == 200
    url, h = f"/api/ops/conversations/{w.cid}", {"X-Ops": "1"}
    assert web.get(url, auth=("ops", "shared")).status_code == 401 and web.get(url, auth=("asha", "r-pass")).status_code == 401
    assert web.post(url + "/takeover", auth=("asha", "a-pass"), headers=h).status_code == 200
    web.post(url + "/messages", auth=("ravi", "r-pass"), headers=h, json={"text": "Hello"})
    r = web.post(url + "/action", auth=("ravi", "r-pass"), headers=h, json={"kind": "reattempt", "date": TUE, "slot": "evening"})
    assert r.json() == {"result": "ok"}
    d = web.get(url, auth=("asha", "a-pass")).json()
    events = {e["kind"]: e["detail"] for e in d["events"]}
    assert events["human_takeover"] == "by asha" and events["reattempt_scheduled"].endswith("by ravi")
    assert [m["by"] for m in d["messages"] if m["text"] == "Hello"] == ["ravi"]
    page = web.get(d["chat_url"].replace("/c/", "/api/chat/")).text
    assert "ravi" not in page and "asha" not in page


def test_the_example_settings_hold_no_comments_as_values():
    text = (Path(__file__).parents[1] / ".env.example").read_text(encoding="utf8")
    assert not [line for line in text.splitlines() if "=" in line and not line.startswith("#") and "#" in line]


# ---------------------------------------------------------------- Telegram

def bot_for(w):
    sent = []

    def answer(req):
        sent.append((req.url.path.rsplit("/", 1)[1], json.loads(req.content)))
        return httpx.Response(200, json={"ok": True, "result": {"username": "ndr_bot"}})
    bot = telegram.Bot(w.svc, "1:x", httpx.Client(transport=httpx.MockTransport(answer)))
    bot.name = "ndr_bot"

    def flush():
        while not bot.out.empty():
            bot.deliver(*bot.out.get())
        return sent
    say = lambda text=None, chat=7, **kw: bot.receive({"message": {"chat": {"id": chat, "type": "private"}, "text": text, **kw}})
    return bot, say, flush


def test_a_delivery_is_settled_in_telegram():
    w = World(MONDAY)
    w.chat()
    bot, say, flush = bot_for(w)
    token = w.conv["token"]
    assert bot.link(token) == f"https://t.me/ndr_bot?start={token}"
    say("hello")
    assert flush()[-1][1]["text"] == T["en"]["tg_start"] and len(w.svc.messages(w.cid)) == 1  # a stranger reaches no chat
    say(f"/start {token}")
    first = flush()[-1][1]
    assert first["text"] == w.first[0]
    say(first["reply_markup"]["keyboard"][1][2]["text"])  # Tuesday, evening
    say(flush()[-1][1]["reply_markup"]["keyboard"][0][0]["text"])
    assert w.tms.ships["DLV1"]["next_attempt"] == {"date": TUE, "slot": "evening"}
    assert "Done!" in flush()[-1][1]["text"] and flush()[-1][1]["reply_markup"] == {"remove_keyboard": True}


def test_telegram_stop_is_final():
    w = World(MONDAY)
    w.chat()
    bot, say, flush = bot_for(w)
    say(f"/start {w.conv['token']}")
    say("/stop")
    n = len(flush())
    say("hello?")
    say(voice={"file_id": "x"})
    say(f"/start {w.conv['token']}")
    assert w.conv["status"] == "opted_out" and len(flush()) == n


def test_the_bot_token_is_masked_in_logs():
    from app.privacy import mask
    assert "AAF" not in mask("https://api.telegram.org/bot8123456789:AAF" + "x" * 32 + "/getMe")
