"""One outbound voice call for a customer who did not answer the chat or the reminder.

The customer's page rings, a voice reads the question, and the customer answers with number keys, like any phone menu.
Every key is turned into the same words the chat buttons send, so a call follows the same checks, the same confirmation
and the same single TMS write as a chat. Nothing is recorded and the customer's voice is never captured.

`press` takes a key and returns what to say next. A phone company's keypad webhook could call it in the same way.
"""
import json
from datetime import timedelta

from . import config
from .agent import Agent
from .messages import CALL, UI
from .service import Conflict, NotFound, _iso, _parse

LIVE = ("ringing", "answered")


def row(svc, conv_id):
    return svc.db.one("SELECT * FROM calls WHERE conv_id=?", conv_id)


def place(svc, conv_id, by="agent"):
    """Ring once. There is never a second call about the same failed delivery."""
    with svc.lock(conv_id):
        conv = svc.conv(conv_id)
        if not config.VOICE_CALLS:
            raise Conflict("voice calls are off")
        if conv["status"] not in ("active", "needs_human"):
            raise Conflict("customer opted out" if conv["status"] == "opted_out" else f"conversation is {conv['status']}")
        if {"reattempt", "rto"} & conv["state"].get("done", {}).keys():
            raise Conflict("this delivery is already settled")
        if row(svc, conv_id):
            raise Conflict("we already called about this delivery")
        if conv["source"] not in ("eval", "demo", "sample") and svc.quiet_hours():
            raise Conflict(f"it is night, calls go out after {config.QUIET_TO}:00")
        svc.db.run("INSERT INTO calls(conv_id,status,placed_at) VALUES(?,'ringing',?)", conv_id, _iso(svc.now()))
        svc.event(conv, "call_placed", "by " + svc.who() if by == "desk" else "no reply to the reminder")


def _end(svc, conv, status):
    svc.db.run("UPDATE calls SET status=?, ended_at=? WHERE conv_id=?", status, _iso(svc.now()), conv["id"])
    svc.event(conv, "call_" + status)
    if status in ("missed", "declined") and conv["status"] == "active":
        note = "no reply after one reminder and one call" if conv["reminded_at"] else "no answer to our call"
        svc.db.update_conv(conv["id"], status="needs_human", note=note)
        svc.event(conv, "flagged", note)


def expire(svc):
    """Close calls nobody picked up, and calls whose page was simply closed."""
    now = svc.now()
    for c in svc.db.all("SELECT * FROM calls WHERE status IN ('ringing','answered')"):
        ringing = c["status"] == "ringing"
        if now - _parse(c["placed_at"] if ringing else c["answered_at"]) < timedelta(seconds=config.CALL_RING_SECONDS if ringing else 600):
            continue
        with svc.lock(c["conv_id"]):
            fresh = row(svc, c["conv_id"])
            if fresh["status"] == c["status"]:
                _end(svc, svc.conv(c["conv_id"]), "missed" if ringing else "ended")


def ringing(svc, conv_id):
    c = row(svc, conv_id)
    return bool(c and c["status"] == "ringing" and svc.conv(conv_id)["status"] in ("active", "needs_human"))


def screen(svc, conv_id):
    """The words on the customer's screen while it rings, or nothing."""
    if not ringing(svc, conv_id):
        return None
    conv = svc.conv(conv_id)
    t = CALL[conv["lang"] or "en"]
    return {k: t[k].format(brand=conv["brand"]) for k in ("calling", "about", "answer", "decline", "end", "again", "no_voice", "demo")}


def answer(svc, conv_id):
    with svc.lock(conv_id):
        conv = svc.conv(conv_id)
        if not ringing(svc, conv_id):
            raise Conflict("the call has ended")
        svc.db.run("UPDATE calls SET status='answered', answered_at=? WHERE conv_id=?", _iso(svc.now()), conv_id)
        svc.event(conv, "call_answered")
        items = conv["ndr"].get("items") or []
        hello = CALL[conv["lang"] or "en"]["hello"].format(brand=conv["brand"], item=", ".join(i["name"] for i in items))
        return _menu(svc, conv_id, [hello])


def hang_up(svc, conv_id):
    with svc.lock(conv_id):
        c = row(svc, conv_id)
        if c and c["status"] in LIVE:
            _end(svc, svc.conv(conv_id), "declined" if c["status"] == "ringing" else "ended")


def press(svc, conv_id, key):
    with svc.lock(conv_id):
        c = row(svc, conv_id)
        if not c or c["status"] != "answered":
            raise Conflict("the call has ended")
        conv = svc.conv(conv_id)
        if conv["status"] == "human":  # a person from the desk stepped in during the call
            return _menu(svc, conv_id)
        t = CALL[conv["lang"] or "en"]
        action = next((k for k in _keys(svc, conv, c["day"]) if k["key"] == key), None)
        if not action:
            return _menu(svc, conv_id, [t["wrong_key"]])
        if action["day"]:
            svc.db.run("UPDATE calls SET day=? WHERE conv_id=?", action["day"], conv_id)
        elif action["send"]:
            svc.db.run("UPDATE calls SET day=NULL WHERE conv_id=?", conv_id)
            svc.customer_message(conv_id, action["send"], via="call")
            if key == "8":
                return _menu(svc, conv_id, [t["sorry"]])
        return _menu(svc, conv_id)


def _agent(svc, conv):
    return Agent(conv["ndr"], conv["state"], conv["lang"] or "en", svc.now())


def _keys(svc, conv, day):
    """What each number does now: the words it sends into the chat, or the day it picks."""
    agent = _agent(svc, conv)
    c, lang = agent.choices(), agent.lang
    u, t, keys = UI[lang], CALL[lang], []

    def add(key, label, say, send=None, day=None):
        keys.append({"key": str(key), "label": label, "say": say.format(key=key, label=label), "send": send, "day": day})
    if conv["status"] == "opted_out" or not c["kind"] or c["kind"] == "closed":
        return []
    if c["kind"] == "when":
        chosen = next((d for d in c["days"] if d["date"] == day), None)
        if chosen:
            for n, s in enumerate(chosen["slots"], 1):
                add(n, s["label"], t["option"], send=f"{chosen['label']}, {s['label']}")
        else:
            for n, d in enumerate(c["days"], 1):
                add(n, d["label"], t["option"], day=d["date"])
    elif c["kind"] == "pay":
        add(1, u["online"], t["option"], send=u["say_online"])
        add(2, u["cash"], t["option"], send=u["say_cash"])
    elif c["kind"] == "confirm":
        back = c["is_return"]
        add(1, u["yes_return" if back else "yes"], t["option"], send=u["say_yes_return" if back else "say_yes"])
        add(2, u["no_return" if back else "no"], t["option"], send=u["say_no_return" if back else "say_no"])
        return keys
    if not day:
        if c["return"]:
            add(7, u["nowant"], t["option"], send=u["say_nowant"])
        if not c["disputed"]:
            add(8, u["nobody"], t["option"], send=u["say_nobody"])
        if conv["status"] != "needs_human":
            add(9, u["person"], t["option"], send=u["say_person"])
    return keys + [{"key": "*", "label": u["stop"], "say": t["star"], "send": "STOP", "day": None}]


def _menu(svc, conv_id, lead=()):
    conv, c = svc.conv(conv_id), row(svc, conv_id)
    agent = _agent(svc, conv)
    lang, done, kind = agent.lang, agent.s["done"], agent.choices()["kind"]
    t, u, say, personal = CALL[lang], UI[lang], list(lead), False
    keys = [] if conv["status"] == "human" else _keys(svc, conv, c["day"])
    if conv["status"] == "needs_human" and conv["note"] and conv["last_customer_at"] and conv["last_customer_at"] >= c["answered_at"]:
        keys = []  # what they just told us needs a person, so do not keep them on the line
    if keys and kind != "address":
        if kind == "confirm":
            say.append(t["check"].format(what=agent.describe()))
            personal = bool(agent.draft.get("address"))
        elif kind == "pay":
            say.append(t["pay"])
        else:
            say.append(u["pick_slot"] if c["day"] else u["pick_day"])
        say += [k["say"] for k in keys]
        over = False
    else:
        over = True
        if conv["status"] == "opted_out":
            say.append(t["stopped"])
        elif conv["status"] != "human" and svc.waiting_write(conv_id):
            say.append(t["saving"])  # the TMS is slow, which is not a reason to send them to a person
        elif conv["status"] in ("human", "needs_human"):
            say.append(t["team"])
        elif kind == "address":  # a street name cannot be entered on a keypad
            say.append(t["address"])
        elif "rto" in done:
            say.append(t["returned"].format(brand=conv["brand"]))
        elif "reattempt" in done:
            say.append(t["booked"].format(**agent.when(done["reattempt"])))
            if agent.unpaid():
                say.append(agent.t("pay_before"))
        say.append(t["bye"])
        _end(svc, conv, "ended")
    # `personal` tells the page to use only a voice that lives on the phone, because an address is about to be read.
    return {"say": say, "lang": lang, "personal": personal, "over": over, "keys": [] if over else [{"key": k["key"], "label": k["label"]} for k in keys]}
