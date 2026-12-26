"""Example conversations for the home page. The real agent answers; no TMS, no database, no customer."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import nlu
from .agent import Agent
from .messages import SLOT, UI, day

PLACE = {"en": "12 Gandhi Road, near SBI ATM, 560038", "hinglish": "Makan 12, Gandhi Nagar, SBI ATM ke paas, 226010",
         "hi": "मकान 12, गांधी नगर, हनुमान मंदिर के पास, 226010", "ta": "12, காந்தி தெரு, near SBI ATM, 600017"}
NAME = {"en": "Meera", "hinglish": "Meera", "hi": "मीरा", "ta": "மீரா"}
REASONS = ("CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY")


def example(reason, lang):
    if reason not in REASONS or lang not in UI:
        raise KeyError(reason)
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    ui, state = UI[lang], {"done": {}}
    ndr = {"brand": "Nila Home", "reason_code": reason, "cod_amount": 649, "items": [{"name": "Table lamp"}],
           "customer": {"name": NAME[lang]}, "address": {}}
    when = next(d for d in (now.date() + timedelta(days=i) for i in range(1, 4)) if d.weekday() != 6)
    slot = f"{day(when, lang)}, {SLOT[lang]['evening']}"
    turns = {"CUSTOMER_NOT_REACHABLE": [ui["say_nobody"], slot, ui["say_yes"]], "ADDRESS_ISSUE": [PLACE[lang], ui["say_yes"], slot, ui["say_yes"]],
             "FUTURE_DELIVERY_REQUESTED": [slot, ui["say_yes"]], "CUSTOMER_REFUSED": [ui["say_nowant"], ui["say_yes_return"]],
             "COD_NOT_READY": [ui["say_online"], ui["say_yes"], slot, ui["say_yes"]]}[reason]
    agent = Agent(ndr, state, lang, now)
    log = [{"sender": "agent", "text": agent.opener()}]
    for text in turns:
        agent = Agent(ndr, agent.s, lang, now)
        turn = agent.handle(nlu.understand(text, now.date(), agent.awaiting_fields(), reason == "ADDRESS_ISSUE"))
        replies = list(turn.replies)
        if turn.writes:
            replies += agent.finished([(k, p, "ok", {}) for k, p in turn.writes])
        log += [{"sender": "customer", "text": text}, {"sender": "agent", "text": "\n".join(replies)}]
    return {"messages": log, "outcome": next((k for k in ("rto", "reattempt", "address", "prepaid") if k in agent.s["done"]), None)}
