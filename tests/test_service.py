import json
import logging
import threading
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, nlu, privacy
from app.llm import SCHEMA, Reader, Reading, combine
from app.main import create_app
from app.service import Conflict

from .helpers import World


@pytest.mark.parametrize("fault", ["lost", "timeout", "500"])
def test_lost_response_books_once(fault):
    w = World()
    w.tms.script = [fault, "lost"]
    w.chat("tomorrow evening", "yes")
    assert len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1
    assert "Done" in w.replies[1][0]


@pytest.mark.parametrize("seed", range(8))
def test_random_faults_never_double_book(seed):
    w = World(fail=0.2, lose=0.4, seed=seed)
    s = w.chat("Flat 302, Shanti Apartments, near SBI ATM, 560038", "yes", "tomorrow evening", "yes", reason="ADDRESS_ISSUE")
    for _ in range(5):
        w.svc.flush_outbox()
    assert s["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}
    assert [len(w.tms.events("DLV1", k)) for k in ("ADDRESS_UPDATED", "REATTEMPT_SCHEDULED")] == [1, 1]


def test_every_response_lost_is_settled_by_reading_the_shipment():
    w = World()
    w.tms.script = ["lost"] * 7
    w.chat("tomorrow evening", "yes")
    assert "Done" in w.replies[1][0] and len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1


def test_outage_is_not_reported_as_success_and_recovers():
    w = World()
    w.chat("tomorrow evening")
    w.tms.fail = 1.0
    reply = w.svc.customer_message(w.cid, "yes")[0]
    assert "not confirmed yet" in reply and w.conv["status"] == "active"  # still being saved, not a case for the desk yet
    w.forward(minutes=11)
    w.svc.flush_outbox()
    assert w.conv["status"] == "needs_human" and "not confirmed yet" in w.conv["note"]
    w.tms.fail = 0
    w.svc.flush_outbox()
    w.svc.flush_outbox()
    assert len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1 and w.conv["status"] == "resolved"
    assert "Done" in w.svc.messages(w.cid)[-1]["text"]


def test_opt_out_holds_even_if_the_tms_is_down():
    w = World()
    w.chat()
    w.tms.fail = 1.0
    w.svc.customer_message(w.cid, "STOP")
    assert w.conv["status"] == "opted_out"
    w.tms.fail = 0
    w.svc.flush_outbox()
    assert w.tms.ships["DLV1"]["opted_out"] and w.conv["status"] == "opted_out"


def test_a_slot_waits_behind_an_address_that_is_not_saved_yet():
    w = World()
    w.chat("Flat 302, Shanti Apartments, near SBI ATM, 560038", reason="ADDRESS_ISSUE")
    w.tms.script = ["500"] * 50
    w.svc.customer_message(w.cid, "yes")
    w.tms.script = []
    w.svc.customer_message(w.cid, "tomorrow evening")
    assert "not confirmed" in w.svc.customer_message(w.cid, "yes")[0] and not w.tms.ships["DLV1"]["next_attempt"]
    w.svc.flush_outbox()
    assert [e["event"] for e in w.tms.events("DLV1")][1:] == ["ADDRESS_UPDATED", "REATTEMPT_SCHEDULED"]


def test_retries_slow_down_during_an_outage():
    w = World()
    w.chat("tomorrow evening")
    w.tms.fail = 1.0
    w.svc.customer_message(w.cid, "yes")
    tries = lambda: w.svc.db.one("SELECT attempts FROM outbox")["attempts"]
    for _ in range(40):  # ten minutes of 15-second ticks
        w.svc.flush_outbox(due_only=True)
        w.forward(seconds=15)
    assert 4 <= tries() <= 8
    w.tms.fail = 0
    w.forward(minutes=10)
    w.svc.flush_outbox(due_only=True)
    assert len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1


def test_background_retry_runs_on_a_clock_that_moves():
    w = World()
    w.chat("tomorrow evening")
    w.tms.script = ["500"] * 50
    w.svc.customer_message(w.cid, "yes")
    w.tms.script = []
    frozen, ticks = w.svc.now, iter(range(1, 10**6))
    w.svc.now = lambda: frozen() + timedelta(microseconds=next(ticks))
    w.svc.flush_outbox(due_only=True)
    assert len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1


def test_simultaneous_confirmations_write_once():
    w = World()
    w.chat("tomorrow evening")
    threads = [threading.Thread(target=w.svc.customer_message, args=(w.cid, "yes")) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1


def test_one_reminder_then_a_person():
    w = World()
    w.chat()
    for _ in range(5):
        w.forward(minutes=config.REMINDER_AFTER_MIN + 1)
        w.svc.run_reminders()
    assert len(w.svc.messages(w.cid)) == 2 and w.conv["status"] == "needs_human"
    assert not [c for c in w.tms.calls if c[0] == "POST"]
    with pytest.raises(Conflict):
        w.svc.remind(w.cid)


def test_no_reminder_after_resolution():
    w = World()
    w.chat("tomorrow evening", "yes")
    n = len(w.svc.messages(w.cid))
    w.forward(days=1)
    w.svc.run_reminders()
    assert len(w.svc.messages(w.cid)) == n


def test_takeover_silences_agent_but_not_opt_out():
    w = World()
    w.chat()
    w.svc.takeover(w.cid, True)
    assert w.svc.customer_message(w.cid, "tomorrow evening") == []
    w.svc.desk_message(w.cid, "Hello, this is the desk")
    assert w.svc.desk_write(w.cid, "reattempt", {"date": "2026-12-24", "slot": "morning"}) == "ok"
    with pytest.raises(Conflict):  # the same slot twice
        w.svc.desk_write(w.cid, "reattempt", {"date": "2026-12-24", "slot": "morning"})
    with pytest.raises(Conflict):  # Sunday, and too far
        w.svc.desk_write(w.cid, "reattempt", {"date": "2026-12-27", "slot": "morning"})
    assert len(w.svc.customer_message(w.cid, "STOP")) == 1
    with pytest.raises(Conflict):
        w.svc.desk_message(w.cid, "wait!")


def test_opt_out_covers_the_customers_other_shipments():
    w = World()
    w.chat("tomorrow evening", "yes", source="poll", awb="DLV2")
    other = w.cid
    w.chat("STOP", source="poll")
    assert w.svc.conv(other)["status"] == "opted_out"
    w.tms.add("DLV3")
    assert w.svc.start("DLV3", "k", "poll")[1] == []


def test_poll_and_outreach(monkeypatch):
    monkeypatch.setattr(config, "TMS_API_KEY", "k")
    w = World()
    for i in range(120):
        w.tms.add(f"A{i}", phone=f"98765{i:05d}")
    assert w.svc.poll() == 120 and w.svc.poll() == 0
    w.svc.outreach(5)
    w.svc.outreach(5)
    assert w.svc.metrics()["contacted"] == 10 and w.svc.metrics()["waiting"] == 110
    w.svc.webhook("A0")
    w.svc.webhook("A0")  # duplicate delivery
    assert w.svc.db.one("SELECT COUNT(*) n FROM conversations WHERE awb='A0'")["n"] == 1
    w.tms.add("A0", phone="9876500000", ndr_id="SECOND")  # failed again: a new NDR on the same AWB
    w.svc.poll_state["last_sweep"] = None
    assert w.svc.poll() == 1


def test_metrics():
    w = World()
    w.chat("tomorrow evening", "yes")
    w.tms.add("DLV2")
    w.svc.start("DLV2", "k", "eval")
    m = w.svc.metrics()
    assert (m["contacted"], m["resolved"], m["rescued_pct"], m["rescued"], m["unresolved"]) == (2, 1, 50.0, 1, 1)


# ---------------------------------------------------------------- safety

class SpyClient:
    """Stands in for the HTTP client of the language model service."""
    def __init__(self, result=None, error=None, status=200, headers=None):
        self.prompts, self.urls, self.result, self.error, self.status, self.headers = [], [], result, error, status, headers

    def post(self, url, headers, json):
        self.urls.append(url)
        self.prompts.append(" ".join(m["content"] for m in json["messages"]))
        if self.error:
            raise self.error
        content = self.result if isinstance(self.result, str) else self.result.model_dump_json() if self.result else ""
        return httpx.Response(self.status, headers=self.headers, json={
            "choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 900, "completion_tokens": 60}})


GROQ = {"name": "groq", "key": "gsk_test", "url": "http://groq", "model": "m", "extra": {}}
OPENROUTER = {**GROQ, "name": "openrouter", "url": "http://openrouter"}


def model(spy, *services, always=True):
    return Reader(spy, list(services) or [GROQ], always)


def reading(**kw):
    return Reading(**{**dict(intents=[], confirms=False, declines=False, hedged=False, delivery_date=None, slot=None, beyond_three_days=False), **kw})


def test_no_pii_reaches_the_llm():
    spy = SpyClient(reading())
    w = World(reader=model(spy))
    w.chat("I am Kavya Sharma, call 91670 21521 or +91 9876543210, mail k.s@x.in", "I stay near Hanuman temple", "108, Civil Lines", "Flat 9, Rose Street 560038",
           "Rose Street wala ghar", "my upi is kavya@okaxis", "560 038", reason="ADDRESS_ISSUE")
    sent = " ".join(spy.prompts).lower()
    assert spy.prompts
    for secret in ("kavya", "sharma", "91670", "21521", "98765", "k.s@x.in", "hanuman", "civil lines", "rose", "560038", "560 038", "okaxis"):
        assert secret not in sent, secret


def test_llm_reading_is_used_and_costed(monkeypatch):
    monkeypatch.setattr(config, "LLM_PRICE_IN", 1.0)
    w = World(reader=model(SpyClient(reading(intents=["want"], delivery_date="2026-12-24", slot="evening"))))
    w.chat("the day my cousin arrives, after sunset")
    assert w.conv["state"]["draft"]["reattempt"] == {"date": "2026-12-24", "slot": "evening"}
    assert w.svc.metrics()["cost_parts"]["model"] > 0


def test_llm_cannot_book_an_invalid_date_or_force_a_yes():
    w = World(reader=model(SpyClient(reading(delivery_date="2026-12-27", slot="evening", confirms=True))))
    w.chat("ok", "ok")
    assert not [c for c in w.tms.calls if c[0] == "POST"]
    rules = nlu.understand("no no, not correct", w.now.date())
    assert not combine(rules, nlu.Parsed(yes=True)).yes


def test_llm_failure_falls_back_to_rules():
    w = World(reader=model(SpyClient(error=TimeoutError())))
    assert w.chat("tomorrow evening", "yes")["next_attempt"]


def test_llm_is_asked_only_when_the_parser_is_unsure():
    spy = SpyClient(reading())
    w = World(reader=model(spy, always=False))
    w.chat("tomorrow evening", "yes")
    assert not spy.prompts and w.conv["status"] == "resolved"
    w.chat("the day my cousin arrives")
    assert len(spy.prompts) == 1


def test_llm_over_its_limit_is_left_alone_and_the_second_service_is_asked():
    spy = SpyClient(status=429, headers={"retry-after": "120"})
    w = World(reader=model(spy, GROQ, OPENROUTER))
    assert w.chat("tomorrow evening", "yes")["next_attempt"]
    assert spy.urls == ["http://groq", "http://openrouter"]  # nobody is asked again on the second message


@pytest.mark.parametrize("answer", ["", "not json", '{"intents": ["pay_me"]}', "[]"])
def test_unusable_llm_answer_falls_back_to_rules(answer):
    w = World(reader=model(SpyClient(answer)))
    assert w.chat("tomorrow evening", "yes")["next_attempt"]


def test_llm_alone_cannot_confirm_a_return():
    spy = SpyClient(reading(confirms=True))
    w = World(reader=model(spy, always=False))
    assert w.chat("I do not want this order", "go for that one")["status"] != "RTO_CONFIRMED" and spy.prompts
    assert w.svc.customer_message(w.cid, "yes") and w.tms.ships[w.conv["awb"]]["status"] == "RTO_CONFIRMED"


def test_llm_schema_matches_what_we_validate():
    assert set(SCHEMA["properties"]) == set(SCHEMA["required"]) == set(Reading.model_fields)


@pytest.mark.parametrize("text", ["Is this a scam?", "How do I know you are real", "is this message genuine", "yeh fraud to nahi hai", "asli ho ya nakli", "bharosa kaise karun", "क्या यह फ्रॉड है?", "धोखा तो नहीं है", "இது மோசடியா?"])
def test_a_worried_customer_gets_a_way_to_check(text):
    w = World()
    s = w.chat(*[text] * 5)
    assert all("DLV" in r[0] and "OTP" in r[0] for r in w.replies) and w.conv["status"] == "active" and not s["next_attempt"]


def test_doubt_does_not_confirm_a_booking():
    w = World()
    s = w.chat("tomorrow evening", "is this real?")
    assert not s["next_attempt"] and "OTP" in w.replies[1][0]
    w.svc.customer_message(w.cid, "yes")
    assert s["next_attempt"]


def test_logs_are_masked():
    rec = logging.LogRecord("x", 20, "", 0, "call %s key tms_abc123 pin 560038", ("9876543210",), None)
    privacy.MaskingFilter().filter(rec)
    assert not any(s in rec.getMessage() for s in ("98765", "tms_abc", "560038"))


# ---------------------------------------------------------------- HTTP

@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(config, "OPS_PASSWORD", "pw")
    w = World()
    w.tms.add()
    w.http = TestClient(create_app(w.svc, eval_hooks=True, background=False))
    return w


def test_eval_hooks_contract(web):
    r = web.http.post("/api/eval/conversations", json={"awb": "DLV1", "tms_api_key": "k"}).json()
    assert set(r) == {"conversation_id", "messages"} and r["messages"][0]["text"]
    url = f"/api/eval/conversations/{r['conversation_id']}/messages"
    web.http.post(url, json={"text": "tomorrow evening"})
    last = web.http.post(url, json={"text": "Yes, correct"}).json()
    assert set(last) == {"messages"} and set(last["messages"][0]) == {"text"}
    assert web.tms.ships["DLV1"]["next_attempt"]["slot"] == "evening"
    assert web.http.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "k"}).status_code == 404


def test_eval_hooks_are_off_without_the_flag():
    w = World()
    http = TestClient(create_app(w.svc, eval_hooks=False, background=False))
    assert http.post("/api/eval/conversations", json={"awb": "A", "tms_api_key": "k"}).status_code == 404


def test_console_needs_login_and_header(web):
    cid = web.svc.start("DLV1", "k", "poll")[0]
    assert web.http.get("/api/ops/metrics").status_code == 401
    assert web.http.get("/api/ops/metrics", auth=("ops", "no")).status_code == 401
    assert web.http.post(f"/api/ops/conversations/{cid}/takeover", auth=("ops", "pw")).status_code == 403
    detail = web.http.get(f"/api/ops/conversations/{cid}", auth=("ops", "pw")).json()
    assert detail["customer"]["phone"].endswith("1521") and "9167021521" not in json.dumps(detail)
    ok = dict(auth=("ops", "pw"), headers={"X-Ops": "1"})
    assert web.http.post(f"/api/ops/conversations/{cid}/takeover", **ok).status_code == 200
    assert web.http.post(f"/api/ops/conversations/{cid}/messages", json={"text": "hi"}, **ok).status_code == 200
    # An eval caller must not be able to drive a real customer's conversation.
    assert web.http.post(f"/api/eval/conversations/{cid}/messages", json={"text": "STOP"}).status_code == 404
    rows = web.http.get("/api/ops/conversations?status=human&q=kavya", auth=("ops", "pw")).json()
    assert [r["id"] for r in rows] == [cid]


def test_customer_chat(web):
    cid = web.svc.start("DLV1", "k", "poll")[0]
    token = web.svc.conv(cid)["token"]
    web.http.post(f"/api/chat/{token}", json={"text": "tomorrow evening"})
    assert len(web.http.get(f"/api/chat/{token}").json()["messages"]) == 3
    assert web.http.get("/api/chat/guess").status_code == 404


def test_brand_config(monkeypatch):
    monkeypatch.setitem(config._brands, "Plum", {"allowed_actions": ["reattempt", "address"], "tone": "formal"})
    w = World()
    s = w.chat("UPI link bhej do", "haan", reason="COD_NOT_READY")
    assert s["payment_mode"] == "COD" and w.first[0].startswith("Dear") and "online" not in w.first[0]


def test_agent_never_promises():
    from app.messages import T
    for lang in T:
        for key, text in T[lang].items():
            if key not in ("no_promise", "refund_unpaid"):
                assert not nlu._MONEY.search(text), (lang, key)
