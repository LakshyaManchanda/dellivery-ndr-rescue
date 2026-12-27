"""What a critical review of the first version found: misread messages, flattering numbers, night messages."""
from datetime import datetime

import pytest

from app import config
from app.service import IST, Conflict

from .helpers import World
from .test_service import SpyClient, model, reading

NIGHT = datetime(2026, 12, 22, 23, 40, tzinfo=IST)


def no_return_offered(w):
    return not w.conv["state"]["draft"].get("rto") and "rto" not in w.conv["state"]["done"]


# ---------------------------------------------------------------- 1. reading people correctly

@pytest.mark.parametrize("text", [
    "not today", "aaj nahi", "आज नहीं", "any day except thursday", "I don't want to cancel", "cancel nahi karna hai", "no not like that",
    "why was it cancelled?", "courier ne khud cancel kar diya", "he told me to cancel it", "maine mana nahi kiya", "மறுக்கவில்லை",
    "I'll cancel if it doesn't come tomorrow", "can I return it later if I don't like it", "system shows refused but i never refused",
    "aap log har baar cancel kar dete ho", "usne refuse likh diya", "what if I am not home?", "இன்று வேண்டாம்", "I didn't refuse it", "is it cancelled?", "the guy refused to come up"])
def test_a_return_is_offered_only_when_asked_for(text):
    w = World()
    w.chat(text)
    assert no_return_offered(w), w.replies


@pytest.mark.parametrize("text", ["cancel kar do", "please cancel this order", "can you cancel it", "nahi chahiye", "don't want", "no thanks", "வேண்டாம்", "अब नहीं चाहिए"])
def test_a_clear_request_still_gets_the_return(text):
    w = World()
    assert w.chat(text, "yes")["status"] == "RTO_CONFIRMED"


@pytest.mark.parametrize("text", ["I will not be home tomorrow", "kal ghar pe koi nahi hoga", "parso ghar pe nahi milunga", "நாளை வீட்டில் இருக்க மாட்டேன்"])
def test_a_day_they_are_away_is_not_proposed(text):
    w = World()
    w.chat(text)
    assert not (w.conv["state"]["draft"].get("reattempt") or {}).get("date")


@pytest.mark.parametrize("text", ["watchman ko mat dena", "don't give it to the neighbour"])
def test_do_not_leave_it_is_not_leave_it(text):
    w = World()
    w.chat(text, "kal shaam", "haan")
    assert "left with" not in w.sent("reattempt")["note"] and no_return_offered(w)


def test_no_means_no_only_right_after_we_asked():
    w = World()
    w.chat("hello", "no")
    assert no_return_offered(w)
    w = World()
    w.chat("nahi ji")
    assert w.conv["state"]["draft"] == {"rto": True}


@pytest.mark.parametrize("text", [
    "delivery boy asked me for 50 rs extra", "he told me to cancel and asked for otp", "OTP maang raha tha delivery boy", "courier wanted extra money",
    "50 rupaye zyada maang raha tha", "he was rude to me", "डिलीवरी वाला ज़्यादा पैसे मांग रहा था", "idiot asked for a bribe"])
def test_misconduct_goes_to_a_person(text):
    w = World()
    w.chat(text)
    assert w.conv["status"] == "needs_human" and "misconduct" in w.conv["note"] and no_return_offered(w)


@pytest.mark.parametrize("text,date,slot", [
    ("25 ko mat aana, 24 ko aana shaam ko", "2026-12-24", "evening"), ("kl shm ko", "2026-12-23", "evening"), ("tommorow eveing", "2026-12-23", "evening"),
    ("2moro mrng", "2026-12-23", "morning"), ("naalaikku saayangaalam vaanga", "2026-12-23", "evening"), ("tomorrow after 6", "2026-12-23", "evening"),
    ("kal 7 baje ke baad", "2026-12-23", "evening"), ("thrusday morning", "2026-12-24", "morning")])
def test_short_forms_and_typos(text, date, slot):
    w = World()
    assert w.chat(text, "yes")["next_attempt"] == {"date": date, "slot": slot}


def test_a_rejected_day_is_not_offered_again():
    w = World()
    w.chat("any day except thursday")
    assert "Thursday" not in w.replies[0][0] and "Wednesday" in w.replies[0][0]


def test_neighbour_guard_and_door_payment_reach_the_courier():
    w = World()
    w.chat("neighbour ko de dena flat 302", "kal shaam", "haan")
    assert w.tms.ships["DLV1"]["address"]["line1"] == "108, Civil Lines"
    assert "neighbour, flat 302" in w.sent("reattempt")["note"]
    w = World()
    s = w.chat("delivery boy ko upi kar dunga", "kal shaam", "haan", reason="COD_NOT_READY")
    assert s["payment_mode"] == "COD" and "UPI at the door" in w.sent("reattempt")["note"]


def test_instructions_after_booking_go_to_a_person_not_a_second_booking():
    w = World()
    w.chat("tomorrow evening", "yes", "leave it with the security guard")
    assert w.conv["status"] == "needs_human" and len(w.tms.events("DLV1", "REATTEMPT_SCHEDULED")) == 1


def test_unknown_script_gets_an_honest_answer():
    w = World()
    w.chat("రేపు సాయంత్రం రండి")
    assert w.conv["status"] == "needs_human" and "only read" in w.replies[0][0]


def test_model_cannot_turn_a_complaint_into_a_return():
    w = World(reader=model(SpyClient(reading(intents=["rto"], declines=True))))
    w.chat("maine mana nahi kiya, courier jhooth bol raha hai")
    assert no_return_offered(w)


# ---------------------------------------------------------------- 2. honest numbers

def test_an_address_without_a_slot_is_not_a_rescue():
    w = World()
    w.chat("Flat 302, Shanti Apartments, near SBI ATM, 560038", "yes", reason="ADDRESS_ISSUE")
    m = w.svc.metrics()
    assert (m["rescued"], m["fixed_no_slot"], m["unresolved"], m["median_minutes_to_resolve"]) == (0, 1, 1, None)


def test_silent_customers_hold_the_median_back():
    w = World()
    w.chat("tomorrow evening", "yes")
    for i in range(3):
        w.chat(awb=f"S{i}")
    m = w.svc.metrics()
    assert m["median_minutes_to_resolve"] is None and m["median_minutes_resolved_only"] is not None
    assert m["resolved_within_2h_pct"] == 25.0


def test_every_message_and_desk_case_is_paid_for():
    w = World()
    w.chat("I want to talk to a person")
    m = w.svc.metrics()
    assert m["cost_inr"] == round(2 * config.WA_MESSAGE_INR + config.DESK_CASE_INR, 2)


def test_uncontacted_parcels_count_as_late(monkeypatch):
    monkeypatch.setattr(config, "TMS_API_KEY", "k")
    w = World(now=datetime(2026, 12, 22, 9, 0, tzinfo=IST))
    w.forward(minutes=40)
    for i in range(4):
        w.tms.add(f"A{i}", phone=f"987650000{i}")
    w.svc.poll()
    w.svc.outreach(1)
    w.forward(hours=1)
    assert w.svc.metrics()["contacted_within_30_min_pct"] == 25.0


# ---------------------------------------------------------------- 3. "nobody came"

def test_a_disputed_visit_is_followed_up_by_the_desk():
    w = World()
    w.chat("nobody came", "tomorrow evening", "yes")
    assert w.conv["status"] == "resolved"  # the parcel moves on; the dispute has its own follow-up
    view = w.svc.dispute_view(w.conv)
    assert view["status"] == "open" and "DLV1" in view["request"] and "call log" in view["request"]
    assert not any(x in view["request"] for x in ("Kavya", "9167021521", "Civil"))
    assert "last report was wrong" in w.sent("reattempt")["note"]
    w.svc.dispute(w.cid, "asked")
    w.svc.dispute(w.cid, "no_proof")
    m = w.svc.metrics()
    assert m["disputes_open"] == 0 and m["disputes_by_place"] == [{"place": "Mumbai", "contacted": 1, "disputed": 1, "no_proof": 1}]


def test_only_disputed_visits_can_be_followed_up():
    w = World()
    w.chat("tomorrow evening")
    with pytest.raises(Conflict):
        w.svc.dispute(w.cid, "asked")


# ---------------------------------------------------------------- 4. night, one chat per phone, map links

def test_nobody_is_messaged_at_night(monkeypatch):
    monkeypatch.setattr(config, "TMS_API_KEY", "k")
    w = World(now=NIGHT)
    w.tms.add("A1")
    w.svc.poll()
    w.svc.outreach(5)
    assert w.svc.webhook("A1") is None and w.svc.metrics()["contacted"] == 0
    w.forward(hours=9, minutes=30)  # 09:10
    w.svc.outreach(5)
    assert w.svc.metrics()["contacted"] == 1


def test_reminder_waits_for_morning_but_replies_do_not():
    w = World(now=datetime(2026, 12, 22, 20, 30, tzinfo=IST))
    w.chat(source="poll")
    w.forward(hours=2)
    w.svc.run_reminders()
    assert len(w.svc.messages(w.cid)) == 1
    with pytest.raises(Conflict):
        w.svc.remind(w.cid)
    assert w.svc.customer_message(w.cid, "tomorrow evening")  # they wrote at 22:30, so we answer
    w.forward(hours=11)
    w.svc.run_reminders()
    assert w.conv["reminded_at"]


def test_two_parcels_one_chat_at_a_time(monkeypatch):
    monkeypatch.setattr(config, "TMS_API_KEY", "k")
    w = World()
    for awb, phone in (("A1", "9876500001"), ("A2", "9876500001"), ("B1", "9876500002")):
        w.tms.add(awb, phone=phone)
    w.svc.poll()
    w.svc.outreach(5)
    chats = {r["awb"]: r["id"] for r in w.svc.db.all("SELECT id,awb FROM conversations")}
    assert len(chats) == 2 and "B1" in chats
    first = next(a for a in chats if a.startswith("A"))
    second = {"A1": "A2", "A2": "A1"}[first]
    w.svc.customer_message(chats[first], "tomorrow evening")
    w.svc.customer_message(chats[first], "yes")
    w.svc.outreach(5)
    cid = w.svc.db.one("SELECT id FROM conversations WHERE awb=?", second)["id"]
    assert "same time" in w.svc.messages(cid)[0]["text"]
    w.svc.customer_message(cid, "yes")
    assert w.tms.ships[second]["next_attempt"] == w.tms.ships[first]["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}


def test_second_parcel_joins_a_case_that_is_with_the_desk():
    w = World()
    w.chat("I want to talk to a person", source="poll", awb="A1")
    w.chat(source="poll", awb="A2")
    assert w.first == [] and w.conv["status"] == "needs_human" and "A1" in w.conv["note"]


@pytest.mark.parametrize("link", ["https://maps.app.goo.gl/abc123XYZ", "https://maps.google.com/?q=12.97160,77.59460", "maps.app.goo.gl/abc123XYZ"])
def test_map_link_goes_to_the_courier_and_never_into_the_address(link):
    w = World()
    s = w.chat(link, "Flat 302, Shanti Apartments, near SBI ATM, 560038", "yes", "tomorrow evening", "yes", reason="ADDRESS_ISSUE")
    assert s["address"]["line1"] == "Flat 302, Shanti Apartments" and link in w.sent("reattempt")["note"]
    spy = SpyClient(reading())
    World(reader=model(spy)).chat(link, f"come here {link} tomorrow", reason="ADDRESS_ISSUE")
    assert not any("goo.gl" in p or "77.59" in p for p in spy.prompts)


def test_house_number_before_a_landmark_is_kept():
    w = World()
    a = w.chat("H.no 45 gali no 3 shiv mandir ke pass uttam nagar 110059", "haan", reason="ADDRESS_ISSUE")["address"]
    assert (a["line1"], a["landmark"], a["pincode"]) == ("H.no 45 gali no 3, uttam nagar", "shiv mandir", "110059")


# ---------------------------------------------------------------- found on the live site, 26 December

@pytest.mark.parametrize("text", [
    "can I collect it from your office", "I will pick it up from the hub", "main khud aakar le lunga hub se", "nearest branch address bhejo, I will come",
    "can I exchange the size", "is there any extra charge for redelivery", "delivery charge kitna lagega dobara"])
def test_questions_only_the_desk_can_answer(text):
    w = World()
    s = w.chat(text)
    assert (w.conv["status"], w.conv["note"]) == ("needs_human", "customer asks something only a person can decide"), w.conv["note"]
    assert len(s["timeline"]) == 1


@pytest.mark.parametrize("text", ["he took extra charge", "delivery boy asked extra 50 rs", "courier ne extra paise mange"])
def test_extra_money_is_still_misconduct(text):
    w = World()
    w.chat(text)
    assert "misconduct" in w.conv["note"]


@pytest.mark.parametrize("text", ["my office is near the hub cafe, come tomorrow evening", "come to my office tomorrow evening", "tomorrow evening, I will take it at the office"])
def test_an_office_address_is_not_a_pickup(text):
    w = World()
    w.chat(text)
    assert w.conv["status"] == "active"


def test_a_customer_who_is_away_reaches_a_person():
    w = World()
    w.chat("I am out of station till 5 January", "after 5 January only")
    assert w.conv["status"] == "needs_human" and w.conv["note"] == "customer wants a day we cannot book yet"


def test_paying_by_card_at_the_door_is_not_an_online_payment():
    w = World()
    w.chat("I want to pay by card at the door")
    assert not w.conv["state"]["draft"].get("prepaid")
