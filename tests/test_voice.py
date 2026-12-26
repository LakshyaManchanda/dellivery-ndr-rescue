"""One voice call for a customer who does not reply. It must follow the same rules as the chat."""
import re

import pytest
from fastapi.testclient import TestClient

from app import config, voice
from app.main import create_app
from app.messages import CALL
from app.service import Conflict

from .helpers import World

LANGS = ("en", "hinglish", "hi", "ta")


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(config, "VOICE_CALLS", True)


def answered(lang="en", source="eval", **ndr):
    w = World()
    w.ship = w.chat(source=source, lang=lang if lang != "hinglish" else None, **ndr)
    w.svc.set_language(w.cid, lang)
    voice.place(w.svc, w.cid)
    w.menu = voice.answer(w.svc, w.cid)
    return w


def press(w, *keys):
    for k in keys:
        w.menu = voice.press(w.svc, w.cid, k)
    return w.menu


def kinds(w):
    return [e["kind"] for e in w.svc.db.all("SELECT kind FROM events ORDER BY id")]


@pytest.mark.parametrize("lang", LANGS)
def test_a_visit_is_booked_with_keys_only(lang):
    w = answered(lang)
    assert w.menu["lang"] == lang and [k["key"] for k in w.menu["keys"]] == ["1", "2", "3", "4", "7", "8", "9", "*"]
    press(w, "2", "3")
    assert not w.ship["next_attempt"] and [k["key"] for k in w.menu["keys"]] == ["1", "2"]  # nothing is saved before a yes
    press(w, "1")
    assert w.ship["next_attempt"] == {"date": "2026-12-23", "slot": "evening"} and len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1
    assert w.menu["over"] and w.conv["status"] == "resolved" and w.conv["lang"] == lang
    assert kinds(w)[-1] == "call_ended"


@pytest.mark.parametrize("lang", LANGS)
def test_other_keys(lang):
    w = answered(lang, reason="CUSTOMER_REFUSED")
    press(w, "7")
    assert w.ship["status"] == "NDR" and not w.menu["over"]
    assert press(w, "1")["over"] and w.ship["status"] == "RTO_CONFIRMED"
    w = answered(lang)
    assert not press(w, "8")["over"] and w.conv["state"]["disputed"] and "8" not in [k["key"] for k in w.menu["keys"]]
    w = answered(lang)
    assert press(w, "9")["over"] and w.conv["status"] == "needs_human"
    w = answered(lang)
    assert press(w, "*")["over"] and w.ship["opted_out"] and w.conv["status"] == "opted_out"
    w = answered(lang, reason="COD_NOT_READY")
    press(w, "1", "1")
    assert w.ship["payment_mode"].startswith("PREPAID") and not w.menu["over"]  # it goes on to ask for a day
    w = answered(lang, reason="ADDRESS_ISSUE")
    assert w.menu["over"] and CALL[lang]["address"] in w.menu["say"] and w.conv["status"] == "active"


def test_wrong_keys_change_nothing():
    w = answered()
    before = len(w.svc.messages(w.cid))
    assert press(w, "6")["say"][0] == CALL["en"]["wrong_key"] and len(w.svc.messages(w.cid)) == before


def test_reminder_then_one_call_then_a_person():
    w = World()
    w.chat(source="poll")
    for _ in range(2):
        w.forward(minutes=61)
        w.svc.run_reminders()
    assert w.conv["status"] == "active" and voice.ringing(w.svc, w.cid)
    w.forward(seconds=46)
    voice.expire(w.svc)
    assert w.conv["status"] == "needs_human" and w.conv["note"] == "no reply after one reminder and one call"
    for _ in range(4):
        w.forward(minutes=61)
        w.svc.run_reminders()
    assert kinds(w).count("call_placed") == 1 and kinds(w).count("reminder_sent") == 1
    with pytest.raises(Conflict):
        voice.place(w.svc, w.cid, by="desk")


def test_a_call_that_settles_nothing_goes_to_a_person_later():
    w = World()
    w.chat(source="poll")
    for _ in range(2):
        w.forward(minutes=61)
        w.svc.run_reminders()
    voice.answer(w.svc, w.cid)
    voice.hang_up(w.svc, w.cid)
    w.svc.run_reminders()
    assert w.conv["status"] == "active"
    w.forward(minutes=61)
    w.svc.run_reminders()
    assert w.conv["status"] == "needs_human"


def test_a_silent_customer_already_with_the_desk_can_finish_on_the_call():
    w = World()
    w.ship = w.chat(source="poll")
    w.svc.db.update_conv(w.cid, status="needs_human", note="no reply after one reminder")
    voice.place(w.svc, w.cid, by="desk")
    w.menu = voice.answer(w.svc, w.cid)
    press(w, "2", "3")
    assert not w.menu["over"] and w.conv["status"] == "active"
    assert press(w, "1")["over"] and w.ship["next_attempt"] and w.conv["status"] == "resolved"


def test_no_call_at_night_after_stop_or_when_settled():
    w = World()
    w.chat(source="poll")
    w.forward(hours=13)
    with pytest.raises(Conflict, match="night"):
        voice.place(w.svc, w.cid)
    for turns in (["STOP"], ["tomorrow evening", "yes"]):
        w = World()
        w.chat(*turns)
        with pytest.raises(Conflict):
            voice.place(w.svc, w.cid)


def test_stop_in_the_chat_silences_a_ringing_call():
    w = World()
    w.chat()
    voice.place(w.svc, w.cid)
    w.svc.customer_message(w.cid, "STOP")
    assert not voice.ringing(w.svc, w.cid)
    with pytest.raises(Conflict):
        voice.answer(w.svc, w.cid)


def test_the_desk_can_step_in_during_a_call():
    w = answered()
    w.svc.takeover(w.cid, True)
    assert press(w, "1")["over"] and w.conv["status"] == "human"


def test_an_address_is_read_only_by_a_voice_on_the_phone():
    w = World()
    w.chat("Flat 502, Prestige Palms, opposite Hope Farm bus stop, 560066", reason="ADDRESS_ISSUE")
    voice.place(w.svc, w.cid)
    assert voice.answer(w.svc, w.cid)["personal"]
    assert not answered().menu["personal"] and "Kavya" not in " ".join(answered().menu["say"])


def test_a_lost_reply_during_a_call_books_once():
    w = answered()
    press(w, "2", "3")
    w.tms.script = ["lost", "500"]
    press(w, "1")
    assert len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1 and w.menu["over"]


def test_calls_are_off_unless_turned_on(monkeypatch):
    monkeypatch.setattr(config, "VOICE_CALLS", False)
    w = World()
    w.chat()
    for _ in range(2):
        w.forward(minutes=61)
        w.svc.run_reminders()
    assert w.conv["note"] == "no reply after one reminder" and not voice.row(w.svc, w.cid)


def test_calls_over_http_and_their_cost(monkeypatch):
    monkeypatch.setattr(config, "OPS_PASSWORD", "pw")
    w = World()
    w.chat()
    web, ok = TestClient(create_app(w.svc, background=False)), dict(auth=("ops", "pw"), headers={"X-Ops": "1"})
    chat = "/api" + web.get(f"/api/ops/conversations/{w.cid}", auth=("ops", "pw")).json()["chat_url"].replace("/c/", "/chat/")
    assert web.post(f"/api/ops/conversations/{w.cid}/call").status_code == 401
    assert not web.get(chat).json()["ringing"] and web.post(chat + "/call/answer").status_code == 409
    before = w.svc.metrics()["cost_parts"]
    assert web.post(f"/api/ops/conversations/{w.cid}/call", **ok).status_code == 200
    assert web.post(f"/api/ops/conversations/{w.cid}/call", **ok).status_code == 409
    assert web.get(chat).json()["ringing"] and web.post(chat + "/call/answer").json()["keys"]
    assert web.post(chat + "/call/press", json={"key": "99"}).status_code == 422
    for k in "231":
        out = web.post(chat + "/call/press", json={"key": k}).json()
    assert out["over"] and web.post(chat + "/call/end").status_code == 200
    m = w.svc.metrics()
    assert m["calls"] == m["calls_answered"] == 1 and m["cost_parts"]["calls"] == config.CALL_INR
    assert m["cost_parts"]["messages"] == before["messages"] and {x["via"] for x in w.svc.messages(w.cid)[1:]} == {"call"}


def test_wording_is_complete():
    for lang in LANGS:
        assert CALL[lang].keys() == CALL["en"].keys()
        for k, v in CALL[lang].items():
            assert sorted(re.findall(r"\{\w+\}", v)) == sorted(re.findall(r"\{\w+\}", CALL["en"][k])), (lang, k)
