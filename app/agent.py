"""Conversation policy. Pure logic: takes the state and one parsed message, returns replies and TMS writes.

State:
  draft     what we are collecting: {"address": {...}, "prepaid": bool, "reattempt": {"date","slot"}, "rto": bool}
  awaiting  what the last question asked for: open | slot | address | pay | confirm | change | stop_or | None
  done      last value written per kind, so that repeats are answered without a second write
  asked_want  we just asked "do you still want it?", so a plain "no" means they do not
  avoid     days the customer turned down
  extra     what the courier should know: {"call", "leave", "map", "upi"}; goes into the booking note
  which     two days they named, when we asked which one they meant
  addr_asked  [fields, times]: the address question asked last and how often; after two it goes to a person
  misses    consecutive messages we could not use; three go to a person
Nothing is written without an explicit yes to a message that shows exactly what will be written.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import config, nlu, questions
from .messages import SLOT, day, reason, say

# Last hour (IST) at which a slot can still be booked for the same day.
SAME_DAY_CUTOFF = {"morning": 10, "afternoon": 14, "evening": 19}
MAX_MISSES = 3
# Why a message goes to the desk, most serious first.
DESK_NOTES = {
    "misconduct": "customer reports courier misconduct (OTP, extra money or behaviour)",
    "pay_problem": "customer reports a payment problem (failed, money deducted or a broken link)",
    "problem": "customer reports a problem with the order",
    "other_language": "customer writes in a language the agent cannot read",
    "desk": "customer asks something only a person can decide",
    "human": "customer asked for a person"}
TEXTS = {"desk": "human"}


@dataclass
class Turn:
    replies: list = field(default_factory=list)
    writes: list = field(default_factory=list)   # [(kind, payload)] in order
    status: str | None = None                    # new conversation status
    note: str | None = None                      # why a person should look
    disputed: bool = False                       # the customer says nobody came or called


class Agent:
    def __init__(self, ndr, state, lang, now):
        self.ndr, self.lang, self.now, self.today = ndr, lang, now, now.date()
        self.s = {"draft": {}, "awaiting": "open", "done": {}, "misses": 0, **state}
        cfg = config.brand_config(ndr.get("brand"))
        self.allowed, self.tone = set(cfg["allowed_actions"]), cfg["tone"]
        if lang not in cfg["languages"]:
            self.lang = cfg["languages"][0]
        self.turn = Turn()

    # ------------------------------------------------------------ helpers
    @property
    def draft(self):
        return self.s["draft"]

    def ctx(self):
        items = self.ndr.get("items") or [{}]
        return {"brand": self.ndr.get("brand", ""), "awb": self.ndr.get("awb", ""), "item": items[0].get("name", "order"),
                "amount": self.ndr.get("cod_amount", ""), "reason": reason(self.ndr.get("reason_code"), self.lang),
                "name": ((self.ndr.get("customer") or {}).get("name") or "").split(" ")[0], "contact": config.OPS_CONTACT}

    def t(self, key, **kw):
        return say(self.lang, key, **{**self.ctx(), **kw})

    def reply(self, text):
        self.turn.replies.append(text)
        return self.turn

    def open_days(self):
        """The days we can offer. If the customer turned all of them down, all of them, so a question still has an answer."""
        return self.free_days() or self.free_days(turned_down=True)

    def free_days(self, turned_down=False):
        out = []
        for i in range(4):
            d = self.today + timedelta(days=i)
            if d.weekday() != 6 and (i or self.now.hour <= SAME_DAY_CUTOFF["evening"]):
                out.append(d)
        return [d for d in out if turned_down or d.isoformat() not in self.s.get("avoid", [])]

    def days(self):
        return ", ".join(day(d, self.lang) for d in self.open_days())

    def date_problem(self, d, slot=None):
        if d < self.today:
            return "bad_past"
        if d > self.today + timedelta(days=3):
            return "bad_far"
        if d.weekday() == 6:
            return "bad_sunday"
        if d == self.today and self.now.hour > SAME_DAY_CUTOFF[slot if slot in SAME_DAY_CUTOFF else "evening"]:
            return "bad_today"

    # ------------------------------------------------------------ opening
    def opener(self):
        code = self.ndr.get("reason_code")
        ask = {"ADDRESS_ISSUE": "open_address", "CUSTOMER_REFUSED": "open_refused"}.get(code, "open_slot")
        if code == "COD_NOT_READY":
            ask = "open_cod" if "prepaid" in self.allowed else "open_cod_only"
        self.s["awaiting"] = {"open_address": "address", "open_cod": "pay"}.get(ask, "open")
        self.s["asked_want"] = ask in ("open_slot", "open_refused")
        if ask == "open_address":
            self.draft["address"] = self._address_on_file()
            self.s["addr_asked"] = [self.missing_address(), 1]
        return self.t(f"hello_{self.tone}") + self.t("intro") + self.t(ask) + self.t("stop_hint")

    def opener_same_visit(self, booked):
        """Another parcel for someone who has just booked: offer the same day and time."""
        self.s.update(draft={"reattempt": {k: booked[k] for k in ("date", "slot")}}, awaiting="confirm")
        return self.t(f"hello_{self.tone}") + self.t("open_same", **self.when(booked)) + self.t("stop_hint")

    def restate(self):
        """The current question again, after the customer picks another language."""
        if self.s["awaiting"] == "confirm" and self.draft:
            return self.t("confirm", what=self.describe())
        if self.s["awaiting"] in ("open", "slot", "address", "pay", "change", "stop_or"):
            return self.question()

    def choices(self):
        """What the customer can tap right now. Every tap is sent as an ordinary message."""
        a, d = self.s["awaiting"], self.draft
        days = []
        for i in range(4):
            on = self.today + timedelta(days=i)
            slots = [{"id": s, "label": SLOT[self.lang][s]} for s in SLOT["en"] if not self.date_problem(on, s)]
            if slots:
                days.append({"date": on.isoformat(), "label": day(on, self.lang), "slots": slots})
        kind = {"open": "when", "slot": "when", "change": "when"}.get(a, a)
        out = {"kind": kind, "days": days, "return": "rto" in self.allowed, "disputed": bool(self.s.get("disputed"))}
        if kind == "address":
            out["fields"] = self.missing_address()
        if kind == "confirm":
            out["summary"], out["is_return"] = self.describe(), bool(d.get("rto"))
        if kind == "when" and (d.get("reattempt") or {}).get("date"):
            out["picked"] = d["reattempt"]["date"]
        return out

    def _address_on_file(self):
        """What the courier's remark tells us we can keep from the old address."""
        remark, old = (self.ndr.get("courier_remark") or "").lower(), self.ndr.get("address") or {}
        keep = ("line1", "pincode") if "landmark" in remark else ("line1",) if "pincode" in remark else ()
        return {k: old[k] for k in keep if old.get(k)}

    # ------------------------------------------------------------ expected address fields
    def missing_address(self):
        a = self.draft.get("address")
        if a is None:
            return []
        out = [f for f in ("line1", "landmark", "pincode") if a.get(f) is None]
        if "line1" not in out and not re.search(r"\d", a["line1"]) and not a.get("line1_ok"):
            out.insert(0, "line1")
        return out

    def awaiting_fields(self):
        return tuple(self.missing_address()) if self.s["awaiting"] == "address" else ()

    # ------------------------------------------------------------ one customer message
    def handle(self, p):
        """p: nlu.Parsed"""
        i, d = p.intents, self.draft
        prefix = ""
        asked_want = self.s.pop("asked_want", False)

        if "opt_out" in i:
            self.s.update(draft={}, awaiting=None)
            self.turn.writes.append(("opt_out", {}))
            self.turn.status = "opted_out"
            return self.reply(self.t("opt_out"))

        if "stop_or_return" in i:
            self.s.update(draft={}, awaiting="stop_or")
            return self.missed(self.question())
        if self.s["awaiting"] == "stop_or" and "rto" not in i:
            if not (p.no or p.date or p.slot or p.address or i):
                return self.missed(self.question())
            self.s["awaiting"] = None if "reattempt" in self.s["done"] else "open"  # neither: carry on with the delivery
            if p.no:
                p.no = p.bare_no = False
                i.add("want")

        if "refund" in i and self.may_have_paid():
            i.discard("discount")
            i.add("desk")  # only a person can look into money already paid
        if "misconduct" in i:
            i.discard("rto")  # "he told me to cancel" is about the courier
        actionable = bool(p.date or p.slot or p.address or p.leave or p.map_link or i & {"rto", "prepaid", "address_change", "no_visit"})
        if "abuse" in i and not i & {"misconduct", "problem"}:
            if not actionable:
                self.s.update(draft={}, awaiting="closed")
                if self.s.get("abuse_closed"):
                    return self.turn
                self.s["abuse_closed"] = True
                self.turn.status = "closed"
                self.turn.note = "abusive message, closed politely"
                return self.reply(self.t("abuse"))
            prefix += "" if "no_visit" in i else self.t("sorry")
        if "wrong_number" in i and not p.date:
            self.s.update(draft={}, awaiting=None)
            self.turn.status, self.turn.note = "needs_human", "customer says wrong number"
            return self.reply(self.t("wrong_number"))
        kind = next((k for k in DESK_NOTES if k in i), None)
        if kind:
            self.turn.status, self.turn.note = "needs_human", DESK_NOTES[kind]
            if kind == "pay_problem" and d.keys() - {"prepaid", "rto"} and not actionable:
                d.pop("prepaid", None)  # the address or day they gave still counts
                return self.progress(p, prefix + self.t(kind) + " ")
            if kind in ("problem", "other_language") or not actionable:
                self.s.update(draft={}, awaiting=None if "reattempt" in self.s["done"] else "open")
                return self.reply(prefix + self.t(TEXTS.get(kind, kind)))
            prefix += self.t(TEXTS.get(kind, kind)) + " "
        if "discount" in i:
            prefix += self.t("refund_unpaid" if "refund" in i else "no_promise")
        if "trust" in i:
            prefix += self.t("trust")
            i.discard("info")
        if "no_visit" in i:
            if not self.s.get("disputed"):
                prefix += self.t("no_visit")
            self.s["disputed"] = self.turn.disputed = True
        if "family" in i and not (p.date or p.slot or p.address or i & {"prepaid"}) and d.get("rto") is None \
                and not self.s.get("family_asked"):
            self.s.update(awaiting="open", family_asked=True, asked_want=True)
            return self.reply(prefix + self.t("family"))

        # ---- what the courier should know
        if "stop_part" in i:
            prefix = self.t("sorry") + prefix
        extra = {k: v for k, v in (("call", p.call_first), ("no_late", p.no_late), ("leave", p.leave), ("map", p.map_link), ("upi", "door_upi" in i)) if v}
        new_extra = any(self.s.get("extra", {}).get(k) != v for k, v in extra.items())
        self.s.setdefault("extra", {}).update(extra)
        if p.map_link:
            prefix += self.t("got_map")
        elif "send_map" in i:
            prefix += self.t("send_map")
        if "door_upi" in i:
            prefix += self.t("door_upi")
        if new_extra and "reattempt" in self.s["done"] and not (p.date or p.slot or p.address or d):
            # The TMS takes a note only with a booking, and booking twice is not allowed, so a person passes it on.
            self.turn.status, self.turn.note = "needs_human", "new instructions for a booked visit"
            return self.reply(prefix + self.t("human"))

        # ---- a question or a remark: answer it, then carry on
        quiet = not (p.date or p.slot or p.address or p.leave or p.map_link or p.too_far or p.avoid or p.choice
                     or i & {"rto", "prepaid", "address_change", "no_visit", "discount", "door_upi", "address_ok"})
        if p.wants_change and not p.ask and quiet and self.s["awaiting"] in ("open", "slot"):
            p.ask = "days"
        if p.ask in ("told", "help", "later", "why") and p.fed_up and self.s["awaiting"] == "address":
            p.ask = ""  # the address step has its own answer
        if p.ask and quiet:
            agrees = self.s["awaiting"] == "confirm" and p.yes and not (p.no or p.hedge) and p.ask in questions.STILL_YES
            if not agrees:
                return self.answer(p, prefix)
            if p.ask in ("call", "who"):
                prefix += self.about(p.ask)
        if p.ask in questions.ALWAYS and not (p.ask == "hour" and p.asks_visit and "reattempt" in self.s["done"]):
            prefix += self.about(p.ask)

        # ---- a question about the visit that is booked: answer it from the booking
        booked = self.s["done"].get("reattempt")
        if p.asks_visit and booked and not d and booked["date"] >= self.today.isoformat() \
                and not (p.address or p.map_link or p.leave or i & {"rto", "prepaid", "address_change", "no_visit", "discount"}):
            self.s.update(awaiting=None, misses=0)
            return self.reply(prefix + self.t("same_reattempt", **self.when(booked)))

        # ---- two days named: ask which one, never guess
        which = self.s.get("which")
        if which and not (p.dates or p.choice) and (p.yes or p.slot == "any") and not p.no:
            p.dates = [date.fromisoformat(which[0])]  # "either is fine"
        if p.choice and not p.dates:
            fits = [x for x in p.choice if not self.date_problem(x, p.slot)]
            if len(fits) < 2:
                p.dates = fits or p.choice[-1:]
            elif "rto" not in i:
                self.s["which"] = [x.isoformat() for x in fits]
                p.leave = p.leave or None
                if self.merge(p) == "blocked":
                    self.s.pop("which")
                    return self.reply(prefix + self.t("no_action") + self.t("ask_when", days=self.days()))
                d = self.draft
                d.pop("rto", None)
                d.setdefault("reattempt", {}).pop("date", None)
                self.s.update(awaiting="slot", misses=0)
                return self.reply(prefix + self.question())

        # ---- pending confirmation
        changed = self.merge(p)
        d = self.draft
        if changed == "blocked":
            self.s["awaiting"] = "open"
            return self.reply(prefix + self.t("no_action") + self.t("ask_when", days=self.days()))
        if self.s["awaiting"] == "confirm" and d:
            insist = d.get("rto") and "rto" in i and not changed
            if (insist or (p.yes and not p.no)) and not changed and not (p.hedge and not insist) and "discount" not in i:
                return self.commit(prefix)
            if not changed:
                if p.wants_change and "discount" not in i:
                    self.s.update(awaiting="change", misses=0)
                    return self.reply(prefix + self.t("ask_change"))
                if p.map_link or i & {"send_map", "trust"}:
                    return self.reply(prefix + self.t("reconfirm", what=self.describe()))
                if "discount" in i or "info" in i or "off_topic" in i:
                    lead = prefix if "discount" in i else self.t("info") if "info" in i else self.t("redirect")
                    return self.reply(lead + self.t("reconfirm", what=self.describe()))
                if p.no and not p.yes:
                    was_rto = d.get("rto")
                    # What they said so far is kept, so that "evening" after a "no" changes only the time.
                    self.s.update(draft={} if was_rto else d, awaiting="open" if was_rto else "change", misses=0)
                    return self.reply(prefix + (self.t("ask_when", days=self.days()) if was_rto else self.t("ask_change")))
                return self.missed(prefix + self.t("reconfirm", what=self.describe()))

        if changed or (d.get("address") is not None and self.s["awaiting"] == "address" and "address_ok" in i):
            self.s["misses"] = 0
            return self.progress(p, prefix)

        # ---- no new data
        if self.s["awaiting"] == "address" and self.missing_address() == ["landmark"] and not i & {"info", "trust", "off_topic", "human"}:
            if self.s.get("asked_landmark"):  # asked twice already: the courier can call instead
                d["address"]["landmark"] = ""
                self.s["extra"]["call"] = True
                return self.progress(p, prefix)
            self.s["asked_landmark"] = True
        elif self.s["awaiting"] == "address" and self.missing_address() and not i & {"info", "trust", "off_topic"} and self.address_stuck():
            return self.hand_over_address(prefix)
        if self.s["awaiting"] == "address" and p.fed_up and not i & {"info", "trust", "off_topic"}:
            return self.reply(prefix + self.t("why_address") + self.question())
        if "trust" in i and not i & {"no_visit", "discount"}:
            return self.reply((prefix + self.question()) if self.s["awaiting"] not in (None, "closed") else prefix.strip())
        if p.map_link or "send_map" in i:
            if self.s["awaiting"] in (None, "closed"):
                return self.reply(prefix.strip())
            return self.reply(prefix + self.question())
        if "no_visit" in i and "reattempt" not in self.s["done"]:
            if self.s["awaiting"] in (None, "closed"):
                self.s["awaiting"] = "open"
            return self.reply(prefix + self.question())
        if self.s["awaiting"] is None or self.s["awaiting"] == "closed":
            return self.after_close(p, prefix)
        if "discount" in i:
            self.s["awaiting"] = "open"
            self.draft.clear()
            return self.reply(prefix + self.t("options"))
        if "info" in i:
            return self.missed(self.t("info") + self.question())
        wants = p.yes or i & {"want", "cash", "address_ok"} or ("no_online" in i)
        if "off_topic" not in i and (wants or p.no or "no_cash" in i or "thanks" in i):
            if self.s["awaiting"] == "open" and p.no and not wants:
                # Offer a return only when "no" answers "do you still want it?". Any other "no" gets a question.
                if asked_want and p.bare_no:
                    return self.offer_rto(prefix)
                self.s["awaiting"] = "change"
                return self.missed(prefix + self.t("ask_change"))
            if self.s["awaiting"] == "pay":
                if i & {"cash", "want", "no_online"} or p.no and "no_cash" not in i:
                    self.s["awaiting"] = "slot"
                    return self.reply(prefix + self.t("ask_when", days=self.days()))
                return self.missed(prefix + self.t("ask_online"))
            if self.s["awaiting"] == "slot" and p.no and not wants:
                self.s["awaiting"] = None
                self.turn.status, self.turn.note = "needs_human", "customer gave no delivery slot"
                return self.reply(prefix + self.t("human"))
            return self.missed(prefix + self.question(), soft=bool(wants))
        return self.missed(self.t("redirect") + self.question())

    def about(self, topic):
        if topic == "days":
            return ""
        paid = self.may_have_paid()
        key = {"coins": "paid" if paid else "coins", "cash": "paid" if paid else "cash" if "prepaid" in self.allowed else "cost", "cost": "paid" if paid else "cost",
               "home": "home_paid" if paid else "home"}.get(topic, topic)
        return self.t("a_" + key, first=day(self.open_days()[0], self.lang))

    def other_days(self, topic, visit):
        """The days they could have instead, for someone who asks what is possible."""
        if topic not in ("days", "urgent", "help") or not visit:
            return ""
        days = [d for d in self.open_days() if d.isoformat() != visit["date"] and (topic != "urgent" or d.isoformat() < visit["date"])]
        return " " + self.t("a_days_booked", days=", ".join(day(d, self.lang) for d in days)) if days else ""

    def answer(self, p, prefix):
        """Answer the question, then say where the delivery stands or ask for what is still missing."""
        done, waiting = self.s["done"], self.s["awaiting"]
        if waiting == "confirm" and self.draft:
            lead = "" if p.ask in ("when", "days", "urgent") else self.about(p.ask)
            return self.reply(prefix + lead + self.t("reconfirm", what=self.describe()) + self.other_days(p.ask, self.draft.get("reattempt")))
        if waiting in (None, "closed"):
            if "rto" in done:
                return self.reply(prefix + self.t("same_rto"))
            booked = done.get("reattempt")
            if booked and booked["date"] >= self.today.isoformat():
                lead = "" if p.ask in ("when", "days", "urgent", "status", "help") else self.about(p.ask)
                return self.reply(prefix + lead + self.t("same_reattempt", **self.when(booked)) + self.other_days(p.ask, booked))
            self.s["awaiting"] = waiting = "open"
        if p.ask == "days" and not self.draft.get("address"):
            return self.reply(prefix + self.t("ask_when", days=self.days()))
        if waiting == "change" and not self.draft:
            self.s["awaiting"] = "open"
        return self.missed(prefix + self.about(p.ask) + self.question(), soft=p.ask != "help")

    def offer_rto(self, prefix=""):
        if "rto" not in self.allowed:
            self.turn.status, self.turn.note = "needs_human", "customer refuses; returns not allowed for this brand"
            return self.reply(prefix + self.t("human"))
        self.s.update(draft={"rto": True}, awaiting="confirm", misses=0)
        return self.reply(prefix + self.t("confirm", what=self.describe()))

    def after_close(self, p, prefix):
        done = self.s["done"]
        if p.intents & {"info", "discount"} or "want" in p.intents and "reattempt" not in done or p.no and not p.yes:
            if "reattempt" not in done:
                self.s["awaiting"] = "open"
                return self.reply((prefix or self.t("info")) + self.question())
            if p.no:
                self.s["awaiting"] = "change"
                return self.reply(self.t("ask_change"))
        if "reattempt" in done and p.wants_change:
            self.s["awaiting"] = "change"
            return self.reply(prefix + self.t("ask_change"))
        if "reattempt" in done and (p.intents & {"info", "want", "discount", "no_visit", "off_topic"} or p.empty):
            r = done["reattempt"]
            if p.empty or "off_topic" in p.intents:
                prefix += self.t("redirect")
            elif "info" in p.intents and not prefix:
                prefix = self.t("info")
            return self.reply(prefix + self.t("same_reattempt", date=day(date.fromisoformat(r["date"]), self.lang),
                                              slot=SLOT[self.lang][r["slot"]]))
        if p.empty or "off_topic" in p.intents:
            return self.reply(self.t("redirect").strip())
        return self.reply(prefix + self.t("thanks"))

    def question(self):
        """Repeat whatever we still need."""
        a, d = self.s["awaiting"], self.draft
        if a == "stop_or":
            return self.t("ask_stop_or")
        if a == "address" and d.get("address") is not None:
            return self.ask_address()
        if a == "pay":
            return self.t("ask_online")
        if a == "change":
            return self.t("ask_change")
        r = d.get("reattempt") or {}
        if self.s.get("which") and not r.get("date"):
            return self.t("ask_which", days=self.t("or").join(day(date.fromisoformat(x), self.lang) for x in self.s["which"]))
        if r.get("date"):
            return self.t("ask_slot", date=day(date.fromisoformat(r["date"]), self.lang))
        if r.get("slot"):
            return self.t("ask_day", slot=SLOT[self.lang][r["slot"]], days=self.days())
        return self.t("ask_when", days=self.days())

    def missed(self, text, soft=False):
        self.s["misses"] += 0.5 if soft else 1
        if self.s["misses"] >= MAX_MISSES:
            self.s["misses"] = 0
            self.turn.status, self.turn.note = "needs_human", "agent could not make progress"
            return self.reply(self.t("handoff"))
        return self.reply(text)

    def address_stuck(self):
        """We have asked for exactly these parts of the address twice."""
        fields, times = self.s.get("addr_asked") or [None, 0]
        return times >= 2 and fields == self.missing_address()

    def hand_over_address(self, prefix=""):
        """A third time would not help. What they gave so far, a day included, stays in the draft."""
        self.s.pop("addr_asked", None)
        self.s.pop("pin_problem", None)
        self.s["misses"] = 0
        self.turn.status, self.turn.note = "needs_human", "customer could not complete the address"
        return self.reply(prefix + self.t("address_help"))

    # ------------------------------------------------------------ collecting
    def merge(self, p):
        """Fold the message into the draft. True if it added or changed something."""
        d, i, before = self.draft, p.intents, repr(self.draft)
        wants = {"rto"} if "rto" in i else set()
        if p.date or p.slot or p.too_far:
            wants.add("reattempt")
        if (p.avoid and not p.date) or p.leave:
            wants.add("reattempt")
        if p.address or "address_change" in i:
            wants.add("address")
        if "prepaid" in i and "no_online" not in i:
            wants.add("prepaid")
        if wants - self.allowed:
            return "blocked"

        if "rto" in i:
            if d.get("rto"):
                return False
            self.s["draft"] = {"rto": True}
            return True
        other = wants or i & {"want", "cash"}
        if d.get("rto") and other and not p.yes:
            d.pop("rto")
            before = ""
        self.s.pop("date_problem", None)
        if p.date:
            self.s.pop("avoid", None)
            self.s.pop("which", None)
        elif p.avoid:
            self.s["avoid"] = sorted({*self.s.get("avoid", []), *(x.isoformat() for x in p.avoid)})
            r = d.setdefault("reattempt", {})
            if r.get("date") in self.s["avoid"]:
                r.pop("date")
        if p.leave:
            d.setdefault("reattempt", {})
        if p.date or p.slot or p.too_far:
            r = d.setdefault("reattempt", {})
            booked = self.s["done"].get("reattempt")
            if booked and not p.too_far:  # they change one part of a booked visit, so the other part stays
                if not p.date and not r.get("date") and booked["date"] not in self.s.get("avoid", []):
                    r["date"] = booked["date"]
                if p.slot in (None, "any") and not r.get("slot"):
                    r["slot"] = booked["slot"]
            if p.slot and p.slot != "any":
                r["slot"] = p.slot
            elif p.slot == "any" and not r.get("slot"):
                r["slot"] = "afternoon"
            if p.date or p.too_far:
                problem = self.date_problem(p.date, r.get("slot")) if p.date else "bad_far"
                r.pop("date", None)
                if problem:
                    self.s["date_problem"] = problem
                else:
                    r["date"] = p.date.isoformat()
            elif r.get("date"):
                problem = self.date_problem(date.fromisoformat(r["date"]), r.get("slot"))
                if problem:
                    r.pop("date")
                    self.s["date_problem"] = problem
        if "prepaid" in wants and not (self.s["done"].get("prepaid")):
            d["prepaid"] = True
        if "cash" in i and d.pop("prepaid", None):
            pass
        if "address_ok" in i and d.get("address") is not None:
            old = self.ndr.get("address") or {}
            d.pop("address")
            stuck = self.ndr.get("reason_code") == "ADDRESS_ISSUE" and old.get("line1") and not old.get("landmark")
            if stuck and (p.call_first or self.s.get("asked_landmark")):
                self.s["extra"]["call"] = self.s["address_kept"] = True  # they have said it is right: a call will find them
                return True
            if stuck:
                self.s["asked_landmark"] = True
                # The courier still could not find it, so a landmark is the one useful thing to add.
                d["address"] = {"line1": old["line1"], "pincode": old.get("pincode"), "line1_ok": True}
        if "address" in wants:
            self.merge_address(p.address)
        if self.s["awaiting"] == "change" and (p.date or p.slot or p.address or p.leave or "prepaid" in wants):
            return True  # the same answer again after a "no" is still an answer
        return bool(p.avoid and not p.date or p.leave) or bool(self.s.get("date_problem")) or bool(self.s.get("pin_problem")) or repr(self.draft) != before

    def merge_address(self, new):
        a = self.draft.get("address")
        if a is None:
            last = self.s["done"].get("address")
            a = self.draft["address"] = dict(last) if last and new else {}
            if not last and new and self.ndr.get("reason_code") != "ADDRESS_ISSUE" and "line1" not in new:
                old = self.ndr.get("address") or {}  # "near SBI ATM" on its own adds to a known address
                a.update({k: old[k] for k in ("line1", "pincode") if old.get(k)})
            a.pop("city", None)
        self.s.pop("pin_problem", None)
        if new.get("line1"):
            # A complete new address replaces the old one; a fragment corrects it.
            a["line1"] = new["line1"] if {"pincode", "landmark"} <= new.keys() else nlu.merge_line1(a.get("line1"), new["line1"])
        if new.get("landmark") is not None:
            a["landmark"] = new["landmark"]
        if new.get("pincode"):
            a["pincode"] = new["pincode"]
        elif new.get("bad_pincode"):
            a.pop("pincode", None)
            self.s["pin_problem"] = ["bad_pin", new["bad_pincode"]]

    def ask_address(self):
        problem = self.s.pop("pin_problem", None)
        missing = self.missing_address()
        fields, times = self.s.get("addr_asked") or [None, 0]
        self.s["addr_asked"] = [missing, times + 1 if fields == missing else 1]
        text = ""
        if problem:
            text = self.t(problem[0], pin=problem[1])
            missing = [m for m in missing if m != "pincode"]
        if missing:
            text += (" " if text else "") + self.t("ask_address", fields=", ".join(self.t(f"f_{m}") for m in missing))
        return text

    def progress(self, p, prefix=""):
        """Ask for the next missing thing, or ask for confirmation."""
        d = self.draft
        if d.get("rto"):
            if "rto" in self.s["done"]:
                self.s.update(draft={}, awaiting=None)
                return self.reply(prefix + self.t("same_rto"))
            return self.offer_rto(prefix)
        if d.get("address") is not None:
            pin = d["address"].get("pincode")
            if pin and not self.check_pincode(pin):
                d["address"].pop("pincode")
                self.s["pin_problem"] = ["no_service", pin]
            if self.missing_address() == ["landmark"] and self.address_stuck():
                d["address"]["landmark"] = ""  # the courier can call instead
                self.s["extra"]["call"] = True
            elif self.missing_address() and self.address_stuck():
                self.s["awaiting"] = "address"
                return self.hand_over_address(prefix)
            if self.missing_address() or self.s.get("pin_problem"):
                self.s["awaiting"] = "address"
                return self.reply(prefix + self.ask_address())
        problem = self.s.pop("date_problem", None)
        r = d.get("reattempt")
        if r is not None and not r.get("date") and p.avoid and not self.free_days():
            self.s["awaiting"] = "slot"  # "busy Monday to Wednesday": offering those days again would not help
            self.turn.status, self.turn.note = "needs_human", "customer wants a day we cannot book yet"
            return self.reply(prefix + self.t("away"))
        if problem:
            self.s["awaiting"] = "slot"
            self.s["far"] = self.s.get("far", 0) + (problem == "bad_far")
            if problem == "bad_far" and p.returns_later:  # none of the days we can offer would work
                self.turn.status, self.turn.note = "needs_human", "customer is away and wants a day we cannot book yet"
                return self.reply(prefix + self.t("away"))
            if problem == "bad_far" and self.s["far"] == 2:  # they are away: repeating the same three days does not help
                self.turn.status, self.turn.note = "needs_human", "customer wants a day we cannot book yet"
                return self.reply(prefix + self.t("human"))
            return self.reply(prefix + self.t(problem, days=self.days()))
        if r is not None and not (r.get("date") and r.get("slot")):
            self.s["awaiting"] = "slot"
            return self.reply(prefix + self.question())
        if r and not (d.get("address") or d.get("prepaid")) and self.same_booking(r):
            self.s.update(draft={}, awaiting=None)
            return self.reply(prefix + self.t("same_reattempt", **self.when(r)))
        if not d:
            self.s["awaiting"] = "open"
            return self.reply(prefix + self.t("ask_when", days=self.days()))
        self.s["awaiting"] = "confirm"
        return self.reply(prefix + self.t("confirm", what=self.describe()))

    check_pincode = staticmethod(lambda pin: True)  # replaced by the service with the TMS lookup

    # ------------------------------------------------------------ confirming
    def may_have_paid(self):
        return "prepaid" in self.s["done"] or self.ndr.get("payment_mode") not in (None, "COD")

    def unpaid(self):
        """Switched to online payment, and the TMS has not said that the money arrived."""
        return "prepaid" in self.s["done"] and not self.s.get("paid")

    def when(self, r):
        return {"date": day(date.fromisoformat(r["date"]), self.lang), "slot": SLOT[self.lang][r["slot"]]}

    def same_booking(self, r):
        last = self.s["done"].get("reattempt")
        return bool(last) and (last["date"], last["slot"]) == (r["date"], r["slot"])

    def city(self, a):
        old = self.ndr.get("address") or {}
        return nlu.CITY_BY_PIN.get(a["pincode"][:3]) or old.get("city", "")

    def describe(self):
        d, parts = self.draft, []
        if d.get("rto"):
            return self.t("w_rto")
        if d.get("address"):
            a = d["address"]
            lm = self.t("w_landmark", landmark=a["landmark"]) if a.get("landmark") else ""
            parts.append(self.t("w_address", line1=a["line1"], landmark=lm, city=self.city(a), pincode=a["pincode"]))
        if d.get("prepaid"):
            parts.append(self.t("w_prepaid"))
        if d.get("reattempt"):
            who = self.s.get("extra", {}).get("leave")
            tail = ""
            if who:
                cash = not (d.get("prepaid") or "prepaid" in self.s["done"])
                tail = self.t("w_leave_cash" if cash else "w_leave", who=self.t(who.split(",")[0]) + who[len(who.split(",")[0]):])
            parts.append(self.t("w_reattempt", **self.when(d["reattempt"])) + tail)
        return self.t("and").join(parts)

    def commit(self, prefix=""):
        """The customer said yes. Emit the writes; the service performs them and calls `finished`."""
        d, w = self.draft, self.turn.writes
        r = d.get("reattempt")
        if r:  # midnight may have passed since we asked
            problem = self.date_problem(date.fromisoformat(r["date"]), r["slot"])
            if problem:
                r.pop("date")
                self.s["awaiting"] = "slot"
                return self.reply(self.t(problem, days=self.days()))
        if d.get("rto"):
            w.append(("rto", {"reason": "Customer does not want the order (confirmed on chat)"}))
        if d.get("address"):
            a = d["address"]
            w.append(("address", {"line1": a["line1"], "landmark": a.get("landmark") or "", "city": self.city(a),
                                  "pincode": a["pincode"]}))
        if d.get("prepaid"):
            w.append(("prepaid", {"mode": "prepaid"}))
        if r and not self.same_booking(r):
            w.append(("reattempt", {"date": r["date"], "slot": r["slot"], "note": self.courier_note()}))
        self.s.update(draft={}, awaiting=None, misses=0)
        if prefix:
            self.turn.replies.append(prefix.strip())
        return self.turn

    def courier_note(self, first="Confirmed by customer on chat"):
        x = self.s.get("extra", {})
        return ". ".join(filter(None, [
            first, self.s.get("address_kept") and "Customer says the address is right", x.get("call") and "Call before delivery", x.get("no_late") and "Do not call or come late at night", x.get("leave") and f"Can be left with: {x['leave']}",
            x.get("upi") and "Customer would like to pay by UPI at the door",
            self.s.get("disputed") and "Customer says the courier's last report was wrong", x.get("map") and f"Map: {x['map']}"]))

    def finished(self, results):
        """results: [(kind, payload, outcome, response)], outcome in ok | pending | rejected | skipped | opted_out."""
        done, texts, need_slot = self.s["done"], [], False
        for kind, payload, outcome, _ in results:  # keep what the customer already agreed to
            if outcome == "skipped":
                self.draft[kind] = {k: payload[k] for k in ("date", "slot")} if kind == "reattempt" else True
        for kind, payload, outcome, response in results:
            if outcome == "ok":
                if kind == "rto":
                    done.pop("reattempt", None)
                if kind == "reattempt":
                    done.pop("rto", None)
                done[kind] = payload
                if kind == "reattempt":
                    texts.append(self.t("done_reattempt", **self.when(payload)))
                elif kind == "prepaid":
                    link = (response or {}).get("payment_link")
                    texts.append(self.t("done_prepaid", link=link) if link else self.t("done_prepaid_nolink"))
                elif kind != "opt_out":
                    texts.append(self.t(f"done_{kind}"))
                need_slot |= kind in ("address", "prepaid")
            elif outcome == "pending":
                if kind != "opt_out" and self.t("queued") not in texts:
                    texts.append(self.t("queued"))
            elif outcome == "rejected" and kind == "address":
                self.draft["address"] = {k: payload[k] for k in ("line1", "landmark")}
                self.s.update(awaiting="address", pin_problem=["no_service", payload["pincode"]])
                texts.append(self.ask_address())
                return texts
            elif outcome == "rejected" and kind == "reattempt":
                self.draft["reattempt"] = {}
                self.s["awaiting"] = "slot"
                texts.append(self.t("bad_far", days=self.days()))
                return texts
            elif outcome == "rejected":
                self.turn.status, self.turn.note = "needs_human", f"TMS rejected {kind}"
                texts.append(self.t("failed"))
        if self.unpaid() and "reattempt" in done and any(o == "ok" and k in ("prepaid", "reattempt") for k, _, o, _ in results):
            texts.append(self.t("pay_before"))
        # An address or payment fix leaves the NDR open in the TMS; only a slot gets the courier moving.
        if need_slot and not self.draft and "reattempt" not in done and not any(k == "reattempt" for k, *_ in results):
            self.s["awaiting"] = "slot"
            texts.append(self.t("ask_when", days=self.days()))
        return texts
