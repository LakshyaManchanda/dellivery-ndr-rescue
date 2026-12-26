"""The customer's page: everything it offers must be understood, and "nobody came" must never look like a refusal."""
import re

import pytest
from fastapi.testclient import TestClient

from app import config, preview
from app.llm import Reading, Reader, combine
from app.main import create_app
from app.messages import UI
from app.service import Conflict

from .helpers import World

LANGS = ("en", "hinglish", "hi", "ta")


def tap(w, **pick):
    """Send what the page would send for the choices on screen."""
    v = w.svc.chat_view(w.cid)
    c, u = v["choices"], v["ui"]
    text = {"when": lambda: "{}, {}".format(c["days"][1]["label"], c["days"][1]["slots"][-1]["label"]),
            "address": lambda: f"12 Gandhi Road, {u['near']} SBI ATM, 560038", "pay": lambda: u[pick.get("pay", "say_online")],
            "confirm": lambda: u["say_yes_return"] if c["is_return"] else u["say_yes"]}[c["kind"]]()
    w.svc.customer_message(w.cid, text)
    return w.svc.chat_view(w.cid)


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("reason,taps", [("CUSTOMER_NOT_REACHABLE", 2), ("ADDRESS_ISSUE", 4), ("COD_NOT_READY", 4)])
def test_a_delivery_can_be_fixed_by_tapping_only(lang, reason, taps):
    w = World()
    s = w.chat(reason=reason)
    w.svc.set_language(w.cid, lang)
    for _ in range(taps):
        v = tap(w)
    assert v["lang"] == lang and v["delivery"]["id"] == "booked"
    assert s["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}
    assert v["choices"]["kind"] is None


@pytest.mark.parametrize("lang", LANGS)
def test_other_taps(lang):
    w = World()
    s = w.chat(reason="COD_NOT_READY")
    w.svc.set_language(w.cid, lang)
    assert tap(w, pay="say_cash")["choices"]["kind"] == "when" and s["payment_mode"] == "COD"
    w.svc.customer_message(w.cid, UI[lang]["say_nowant"])
    assert w.svc.chat_view(w.cid)["choices"]["is_return"]
    w.svc.customer_message(w.cid, UI[lang]["say_no_return"])
    assert w.svc.chat_view(w.cid)["choices"]["kind"] == "when" and s["status"] == "NDR"
    tap(w)
    w.svc.customer_message(w.cid, UI[lang]["say_no"])
    assert w.svc.chat_view(w.cid)["choices"]["kind"] == "when" and not s["next_attempt"]
    w.svc.customer_message(w.cid, UI[lang]["say_person"])
    assert w.conv["status"] == "needs_human" and w.conv["lang"] == lang


@pytest.mark.parametrize("text", [
    "No one came or called me", "I was at home all day, nobody came", "The courier never came", "he didn't even call", "I did not get any call",
    "fake delivery attempt", "koi nahi aaya", "Mere paas koi nahi aaya", "main ghar par hi tha, koi aaya hi nahi", "delivery boy nahi aaya", "mujhe koi call nahi aaya",
    "कोई नहीं आया", "मैं घर पर ही था, कोई आया ही नहीं", "डिलीवरी वाला नहीं आया", "யாரும் வரவில்லை", "கூரியர் வரவில்லை", "useless, nobody came yesterday"])
def test_nobody_came_is_not_a_refusal(text):
    w = World()
    s = w.chat(text)
    c = w.conv
    assert not c["state"]["draft"] and c["status"] == "active" and len(s["timeline"]) == 1
    assert c["state"]["disputed"] and w.svc.chat_view(w.cid)["choices"]["kind"] == "when"
    assert w.svc.metrics()["disputed"] == 1
    assert len(w.svc.db.all("SELECT 1 FROM events WHERE kind='visit_disputed'")) == 1


def test_nobody_came_with_a_day_or_a_cancellation():
    w = World()
    s = w.chat("Nobody came today. Come tomorrow evening", "yes")
    assert s["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}
    w = World()
    s = w.chat("nobody came, just cancel it", "yes")
    assert s["status"] == "RTO_CONFIRMED"


@pytest.mark.parametrize("text", ["mujhe order nahi chahiye", "I never ordered this", "nahi chahiye", "எனக்கு வேண்டாம்"])
def test_real_refusals_are_still_refusals(text):
    w = World()
    w.chat(text)
    assert w.conv["state"]["draft"] == {"rto": True}


def test_model_cannot_turn_nobody_came_into_no():
    from app import nlu
    from datetime import date
    rules = nlu.understand("koi nahi aaya", date(2026, 12, 22))
    model = Reader._convert(Reading(intents=[], confirms=False, declines=True, hedged=False, delivery_date=None, slot=None, beyond_three_days=False))
    p = combine(rules, model)
    assert "no_visit" in p.intents and not p.no


def test_language_choice():
    w = World()
    w.chat()
    w.svc.set_language(w.cid, "ta")
    w.svc.set_language(w.cid, "ta")
    texts = [m["text"] for m in w.svc.messages(w.cid)]
    assert len(texts) == 2 and texts[1].startswith("வணக்கம்")
    with pytest.raises(Conflict):
        w.svc.set_language(w.cid, "fr")
    w.svc.customer_message(w.cid, "STOP")
    w.svc.set_language(w.cid, "en")  # after STOP nothing is sent
    assert w.svc.messages(w.cid)[-1]["text"].startswith("சரி")


def test_customer_page_shows_no_phone_or_stored_address():
    w = World()
    w.chat()
    api = TestClient(create_app(w.svc, background=False))
    body = api.get(f"/api/chat/{w.conv['token']}").text
    ndr = w.conv["ndr"]
    assert ndr["customer"]["phone"] not in body and ndr["address"]["line1"] not in body
    assert api.post(f"/api/chat/{w.conv['token']}/language", json={"lang": "hi"}).status_code == 200


def test_pages_and_preview():
    api = TestClient(create_app(World().svc, background=False))
    for path in ("/", "/static/base.css", "/static/door.js"):
        assert api.get(path).status_code == 200
    assert api.get("/api/preview?lang=xx").status_code == 404
    assert api.get("/ops").status_code == 401
    for reason in preview.REASONS:
        for lang in LANGS:
            r = api.get("/api/preview", params={"reason": reason, "lang": lang}).json()
            assert r["outcome"] == ("rto" if reason == "CUSTOMER_REFUSED" else "reattempt")


def test_every_language_has_the_same_words():
    for lang in LANGS:
        assert UI[lang].keys() == UI["en"].keys()
        for k, v in UI[lang].items():
            assert sorted(re.findall(r"\{\w+\}", v)) == sorted(re.findall(r"\{\w+\}", UI["en"][k])) and v.strip()
    assert set(config.LANGS) == set(UI)
