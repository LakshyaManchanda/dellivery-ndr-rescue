"""Orchestration: conversations, TMS writes through an outbox, reminders, polling, takeover, metrics."""
import hashlib
import json
import logging
import math
import secrets
import statistics
import threading
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import config, llm, messages, nlu, privacy
from .agent import Agent
from .db import DB
from .tms import TMSClient, TMSRejected, TMSUnavailable, applied

log = logging.getLogger("service")
IST = ZoneInfo("Asia/Kolkata")
OPEN = ("active", "needs_human", "human")
TEST = ("eval", "demo", "sample")  # the sandbox gives every test NDR the same phone, so nothing is linked by phone for these
# A visit is coming, and the online payment they chose has not arrived. Takes today's date.
UNPAID = ("json_extract(c.state,'$.done.prepaid') IS NOT NULL AND json_extract(c.state,'$.paid') IS NULL "
          "AND json_extract(c.state,'$.done.reattempt.date')>=? AND c.status<>'opted_out'")
DISPUTE = {"asked": "proof requested from the courier", "proof": "courier showed proof of the visit", "no_proof": "courier has no proof of the visit"}


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class Held(Exception):
    """Not now: this customer is already in a chat with us, or it is night."""


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _parse(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


class Promise(Conflict):
    """A desk message that seems to promise money. The person has to reword it or confirm it."""


class Service:
    def __init__(self, db=None, client_factory=None, reader=None, now=None):
        self.db = db or DB(config.DB_PATH)
        self.client_factory = client_factory or (lambda key: TMSClient(key))
        self.reader = reader or llm.Reader()
        self.now = now or (lambda: datetime.now(IST))
        self.clients, self.locks = {}, defaultdict(threading.RLock)
        self.guard = threading.Lock()
        self.retry_at, self.payment_checked = {}, {}
        self.listeners = []  # called with (conv_id, text) for every message we send, e.g. by the Telegram bot
        self.actor = threading.local()
        self.stop_event = threading.Event()
        self.poll_state = {"last_poll": None, "last_sweep": None, "error": None}
        self.db.run("INSERT OR IGNORE INTO meta VALUES('started_at',?)", _iso(self.now()))

    # ------------------------------------------------------------ plumbing
    def lock(self, name):
        with self.guard:
            return self.locks[name]

    def tenant(self, api_key):
        tid = hashlib.sha256(api_key.encode()).hexdigest()[:16]
        self.db.run("INSERT OR IGNORE INTO tenants VALUES(?,?)", tid, api_key)
        return tid

    def client(self, tenant):
        with self.guard:
            if tenant not in self.clients:
                row = self.db.one("SELECT api_key FROM tenants WHERE id=?", tenant)
                self.clients[tenant] = self.client_factory(row["api_key"])
            return self.clients[tenant]

    @contextmanager
    def acting(self, name):
        """Everything done inside is recorded under this desk user's name."""
        self.actor.name = name
        try:
            yield
        finally:
            self.actor.name = None

    def who(self):
        return getattr(self.actor, "name", None) or "NDR desk"

    def waiting_write(self, conv_id):
        """A write the TMS has not confirmed yet."""
        return bool(self.db.one("SELECT 1 FROM outbox WHERE conv_id=? AND status='pending' AND kind<>'opt_out'", conv_id))

    def conv(self, conv_id):
        c = self.db.one("SELECT * FROM conversations WHERE id=?", conv_id)
        if not c:
            raise NotFound("no such conversation")
        c["ndr"], c["state"] = json.loads(c["ndr"]), json.loads(c["state"])
        return c

    def event(self, conv, kind, detail=""):
        self.db.run("INSERT INTO events(conv_id,awb,kind,detail,at) VALUES(?,?,?,?,?)",
                    conv["id"], conv["awb"], kind, privacy.mask(detail, privacy.known_pii(conv["ndr"])), _iso(self.now()))

    def send(self, conv, text, sender="agent", via=None):
        """The only way a message reaches a customer. The opt-out check cannot be bypassed."""
        row = self.db.one("SELECT status FROM conversations WHERE id=?", conv["id"])
        if row["status"] == "opted_out":
            raise Conflict("customer opted out")
        now = _iso(self.now())
        self.db.run('INSERT INTO messages(conv_id,sender,text,at,via,"by") VALUES(?,?,?,?,?,?)', conv["id"], sender, text, now, via,
                    self.who() if sender == "desk" else None)
        for tell in self.listeners:
            tell(conv["id"], text)
        self.db.update_conv(conv["id"], last_agent_at=now)
        return text

    def messages(self, conv_id, after=0, names=False):
        """`names` adds which desk user wrote it. The customer's page never shows that."""
        return self.db.all("SELECT id,sender,text,at,via" + (',"by"' if names else "") + " FROM messages WHERE conv_id=? AND id>? ORDER BY id", conv_id, after)

    @staticmethod
    def _phone_hash(ndr):
        phone = "".join(ch for ch in str((ndr.get("customer") or {}).get("phone", "")) if ch.isdigit())[-10:]
        return hashlib.sha256(phone.encode()).hexdigest() if phone else None

    def quiet_hours(self):
        """Night in India. Nobody gets a first message or a reminder then."""
        hour, start, end = self.now().astimezone(IST).hour, config.QUIET_FROM, config.QUIET_TO
        return start <= hour < end if start <= end else hour >= start or hour < end

    # ------------------------------------------------------------ starting
    def start(self, awb, api_key, source):
        """Start (or return) the conversation for a shipment. Returns (conv_id, first messages)."""
        tenant = self.tenant(api_key)
        with self.lock(f"start:{tenant}:{awb}"):
            existing = self.db.one(
                "SELECT id,status,source FROM conversations WHERE tenant=? AND awb=? ORDER BY rowid DESC LIMIT 1", tenant, awb)
            if existing and source == "demo" and existing["source"] in ("poll", "webhook"):
                self.db.update_conv(existing["id"], source="demo")  # automatic outreach saw our own test NDR first
            if existing and existing["status"] in (*OPEN, "opted_out"):
                msgs = [] if existing["status"] == "opted_out" else \
                    [m["text"] for m in self.messages(existing["id"]) if m["sender"] == "agent"]
                return existing["id"], msgs
            client = self.client(tenant)
            background = source in ("poll", "webhook")
            ndr = client.ndr(awb)
            if not ndr:
                raise NotFound("no NDR for this AWB")
            if existing and source != "eval" and self.conv(existing["id"])["ndr"].get("ndr_id") == ndr.get("ndr_id"):
                return existing["id"], []  # this very failure was already dealt with
            if source in TEST:
                return self._open(tenant, ndr, client.shipment(awb, background=background), source)
            if background and self.quiet_hours():
                raise Held("night")
            # One person, one chat. Two webhooks for the same phone are serialised here.
            with self.lock(f"phone:{tenant}:{self._phone_hash(ndr)}"):
                other = self._same_phone(tenant, ndr)
                if other and other["status"] == "active":
                    raise Held("already in a chat about another parcel")
                return self._open(tenant, ndr, client.shipment(awb, background=background), source, other)

    def _same_phone(self, tenant, ndr):
        """The latest chat with this phone number that still matters: open, or with a visit still to come."""
        phone = self._phone_hash(ndr)
        if not phone:
            return None
        rows = self.db.all("SELECT id FROM conversations WHERE tenant=? AND phone_hash=? AND awb<>? AND source NOT IN ('eval','demo') "
                           "AND status IN ('active','needs_human','human','resolved') ORDER BY rowid DESC", tenant, phone, ndr["awb"])
        convs = [self.conv(r["id"]) for r in rows]
        busy = [c for c in convs if c["status"] != "resolved"]
        today = self.now().astimezone(IST).date().isoformat()
        booked = [c for c in convs if (c["state"].get("done", {}).get("reattempt") or {}).get("date", "") >= today]
        return next((c for c in busy if c["status"] == "active"), None) or next(iter(busy or booked), None)

    def _open(self, tenant, ndr, shipment, source, other=None):
        ndr = {**ndr, "address": shipment.get("address") or ndr.get("address")}
        customer = ndr.get("customer") or {}
        known = customer.get("preferred_language")
        lang = known if known in config.LANGS else None
        conv_id, now = "c_" + secrets.token_hex(8), self.now()
        # For test chats an opt-out covers the shipment only. Everywhere else it covers the phone number.
        opted = bool(shipment.get("opted_out")) or (source not in TEST and bool(self.db.one(
            "SELECT 1 FROM optouts WHERE tenant=? AND phone_hash=?", tenant, self._phone_hash(ndr))))
        state = {"done": {}}
        nxt = shipment.get("next_attempt")
        if shipment.get("status") == "REATTEMPT_SCHEDULED" and nxt:
            state["done"]["reattempt"] = {"date": nxt["date"], "slot": nxt["slot"]}
        settled = shipment.get("status") not in (None, "NDR") and source != "eval"
        with_desk = bool(other) and other["status"] != "resolved" and not (opted or settled)
        status = "opted_out" if opted else "closed" if settled else "needs_human" if with_desk else "active"
        self.db.run(
            "INSERT INTO conversations(id,token,tenant,awb,source,ndr,brand,reason,lang,status,created_at,phone_hash) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", conv_id, secrets.token_urlsafe(18), tenant, ndr["awb"], source,
            json.dumps(ndr, ensure_ascii=False), ndr.get("brand"), ndr.get("reason_code"), lang, status, _iso(now), self._phone_hash(ndr))
        conv = self.conv(conv_id)
        self.event(conv, "ndr_received", f"{ndr.get('reason_code')} attempt {ndr.get('attempt_no')} via {source}")
        if opted or settled:
            self.event(conv, "not_contacted", "customer opted out" if opted else f"already {shipment.get('status')} in TMS")
            return conv_id, []
        if with_desk:  # they did not answer, or a person has them: do not start a second chat
            note = f"same customer as {other['awb']}, already with the desk"
            self.db.update_conv(conv_id, state=Agent(ndr, state, lang or "en", now).s, note=note)
            self.event(conv, "flagged", note)
            return conv_id, []
        lang = lang or (other or {}).get("lang")
        self.db.update_conv(conv_id, lang=lang)
        agent = Agent(ndr, state, lang or "en", now)
        slot = other and other["state"]["done"]["reattempt"]
        same = slot and ndr.get("reason_code") not in ("ADDRESS_ISSUE", "CUSTOMER_REFUSED") and \
            not agent.date_problem(datetime.strptime(slot["date"], "%Y-%m-%d").date(), slot["slot"])
        text = (agent.opener_same_visit(slot) if same else agent.opener()) + ("" if lang else messages.ANY_LANGUAGE)
        self.send(conv, text)
        self.db.update_conv(conv_id, state=agent.s)
        self.event(conv, "contacted", f"opening message in {lang or 'en (language unknown)'}")
        return conv_id, [text]

    # ------------------------------------------------------------ customer messages
    def customer_message(self, conv_id, text, via=None):
        """Process one message to completion, including TMS writes. Returns the replies."""
        text = (text or "").strip()[:2000]
        with self.lock(conv_id):
            conv = self.conv(conv_id)
            now = self.now()
            self.db.run("INSERT INTO messages(conv_id,sender,text,at,via) VALUES(?,?,?,?,?)", conv_id, "customer", text, _iso(now), via)
            self.db.update_conv(conv_id, last_customer_at=_iso(now))
            if not text or conv["status"] == "opted_out":
                return []
            if conv["status"] == "needs_human" and (conv["note"] or "").startswith(("no reply", "no answer")):
                conv["status"] = "active"  # the desk was waiting for exactly this: they answered
                self.db.update_conv(conv_id, status="active", note=None)
            # The agent speaks in conv.lang (English until the customer shows otherwise).
            lang = nlu.detect_language(text, conv["lang"]) or "en"
            if lang != conv["lang"]:
                self.db.update_conv(conv_id, lang=lang)
            agent = Agent(conv["ndr"], conv["state"], lang, now)
            client = self.client(conv["tenant"])
            agent.check_pincode = lambda pin: self._serviceable(conv, client, pin)
            parsed = self._understand(conv, agent, text, now.date())

            if conv["status"] == "human" and "opt_out" not in parsed.intents:
                return []  # a person is handling this; opting out still works
            turn = agent.handle(parsed)
            replies = list(turn.replies)
            results = self._write_all(conv, turn.writes)
            if any(r[2] == "opted_out" for r in results):
                self._opt_out_locally(conv, agent)
                return []
            if results:
                replies = [t for t in replies + agent.finished(results) if t]
                replies = ["\n".join(replies)] if replies else []
            for r in replies:
                self.send(conv, r, via=via)
            self._finish_turn(conv, agent, turn, results)
            return replies

    def set_language(self, conv_id, lang):
        """The customer picked a language. Say the current question again in it."""
        with self.lock(conv_id):
            conv = self.conv(conv_id)
            if lang not in config.brand_config(conv["brand"])["languages"]:
                raise Conflict("language not available")
            if lang == conv["lang"] or conv["status"] == "opted_out":
                return
            self.db.update_conv(conv_id, lang=lang)
            self.event(conv, "language_chosen", lang)
            if conv["status"] == "human":
                return
            agent = Agent(conv["ndr"], conv["state"], lang, self.now())
            text = agent.restate() if conv["last_customer_at"] else agent.opener()
            if text:
                self.send(conv, text)
                self.db.update_conv(conv_id, state=agent.s)

    def chat_view(self, conv_id, after=0):
        """Everything the customer's page shows. No phone number and no address on file."""
        conv = self.conv(conv_id)
        agent = Agent(conv["ndr"], conv["state"], conv["lang"] or "en", self.now())
        done, ctx = agent.s["done"], agent.ctx()
        view = {"id": "return" if "rto" in done else "booked" if "reattempt" in done else "open"}
        if view["id"] == "booked":
            view.update(agent.when(done["reattempt"]))
        live = conv["status"] in ("active", "needs_human", "resolved")
        return {"brand": conv["brand"], "item": ctx["item"], "amount": ctx["amount"], "prepaid": "prepaid" in done,
                "status": conv["status"], "lang": agent.lang, "lang_known": bool(conv["lang"]), "delivery": view,
                "languages": config.brand_config(conv["brand"])["languages"], "ui": messages.UI[agent.lang],
                "choices": agent.choices() if live else {"kind": None}, "messages": self.messages(conv_id, after)}

    def _understand(self, conv, agent, text, today):
        awaiting = agent.awaiting_fields()
        expect = conv["reason"] == "ADDRESS_ISSUE" or agent.draft.get("address") is not None
        rules = nlu.understand(text, today, awaiting, expect)
        if agent.s["awaiting"] == "stop_or" and "opt_out" not in rules.intents:
            rules.intents |= nlu.stop_or_return(text)
        # Address text never leaves the process, and a plain STOP needs no model.
        if rules.address or nlu.has_address(text, awaiting) or nlu.may_hold_address(text) or "opt_out" in rules.intents:
            return rules
        if not self.reader.services or not (self.reader.always or nlu.unsure(rules)):
            return rules
        pending = None
        if agent.s["awaiting"] == "confirm":
            d = agent.draft
            pending = ", ".join(filter(None, [
                "return the order" if d.get("rto") else "", "change the delivery address" if d.get("address") else "",
                "switch to online payment" if d.get("prepaid") else "",
                "deliver on {date} in the {slot}".format(**d["reattempt"]) if d.get("reattempt") else ""]))
        elif agent.s["awaiting"] == "slot":
            pending = "none yet; we asked which day and time suits them"
        read, usage = self.reader.read(text, today, pending, privacy.known_pii(conv["ndr"]))
        if usage.tokens_in:
            self.db.run("UPDATE conversations SET llm_in=llm_in+?, llm_out=llm_out+?, llm_inr=llm_inr+? WHERE id=?",
                        usage.tokens_in, usage.tokens_out, usage.inr, conv["id"])
        return llm.combine(rules, read, returning=bool(agent.draft.get("rto")))

    def _serviceable(self, conv, client, pin):
        try:
            ok = client.serviceable(pin)
            self.event(conv, "pincode_checked", "serviceable" if ok else "not serviceable")
            return ok
        except TMSUnavailable:
            # The address write repeats this check on the TMS side, so carrying on is safe.
            self.event(conv, "pincode_checked", "TMS unavailable, will be checked on write")
            return True

    def _finish_turn(self, conv, agent, turn, results):
        status, note = conv["status"], turn.note or conv["note"]
        ok = [r[0] for r in results if r[2] == "ok"]
        fields = {}
        if turn.status:
            status = turn.status
        elif status in ("human", "opted_out"):
            pass
        elif any(r[2] == "pending" for r in results):
            status = "active"  # we keep retrying; `flush_outbox` tells the desk if it takes too long
        elif ok and agent.s["awaiting"] is None:
            status = "resolved"
        elif status in ("closed", "resolved") and agent.s["awaiting"] not in (None, "closed"):
            status = "active"
        elif status == "needs_human" and ok:
            status = "active"
        if ok and ok != ["opt_out"]:
            fields["outcome"] = next(k for k in ("rto", "reattempt", "address", "prepaid") if k in ok)
            if not conv["resolved_at"] and {"reattempt", "rto"} & set(ok):  # an address alone moves no parcel
                fields["resolved_at"] = _iso(self.now())
        if status == "opted_out":
            self._remember_opt_out(conv)
            fields["outcome"] = conv["outcome"] or "opt_out"
        self.db.update_conv(conv["id"], state=agent.s, status=status,
                            note=note if status == "needs_human" else None, **fields)
        if turn.disputed:
            self.event(conv, "visit_disputed", "customer says the courier's report is wrong")
            self.db.run("INSERT OR IGNORE INTO disputes(conv_id,awb,city,at) VALUES(?,?,?,?)", conv["id"], conv["awb"],
                        (conv["ndr"].get("address") or {}).get("city") or "Not known", _iso(self.now()))
        if turn.note:
            self.event(conv, "flagged" if status == "needs_human" else "closed", turn.note)

    def _remember_opt_out(self, conv):
        phone = self._phone_hash(conv["ndr"])
        if phone and conv["source"] not in TEST:
            self.db.run("INSERT OR IGNORE INTO optouts VALUES(?,?,?)", conv["tenant"], phone, _iso(self.now()))
            # Their other shipments go quiet too.
            self.db.run("UPDATE conversations SET status='opted_out' WHERE tenant=? AND phone_hash=? AND source NOT IN ('eval','demo')",
                        conv["tenant"], phone)

    def _opt_out_locally(self, conv, agent):
        agent.s.update(draft={}, awaiting=None)
        self.db.update_conv(conv["id"], status="opted_out", state=agent.s, outcome=conv["outcome"] or "opt_out")
        self._remember_opt_out(conv)
        self.event(conv, "opted_out", "TMS says the customer opted out")

    # ------------------------------------------------------------ TMS writes
    def _write_all(self, conv, writes):
        """Perform writes in order. After a rejection the rest are not sent: a slot must not be booked
        to an address the TMS refused. After a timeout the rest are queued behind the pending write."""
        # An address from an earlier message may still be waiting: a slot then waits behind it too.
        stuck = bool(self.db.one("SELECT 1 FROM outbox WHERE conv_id=? AND status='pending' AND kind='address'", conv["id"])) \
            and not {k for k, _ in writes} & {"address", "rto", "opt_out"}
        results = []
        for kind, payload in writes:
            if results and results[-1][2] in ("rejected", "opted_out", "skipped"):
                results.append((kind, payload, "skipped", None))
                continue
            results.append((kind, payload, *self._write(conv, kind, payload, send=not stuck)))
            stuck = stuck or results[-1][2] == "pending"
        return results

    def _write(self, conv, kind, payload, send=True):
        """Record the write with its key, then perform it. Returns (outcome, response)."""
        body, now = json.dumps(payload, ensure_ascii=False, sort_keys=True), _iso(self.now())
        with self.db.tx():
            # A newer instruction of the same kind replaces one that never got through.
            self.db.run("UPDATE outbox SET status='superseded' WHERE conv_id=? AND status='pending' "
                        "AND (kind=? OR ? IN ('rto','opt_out') OR (kind='rto' AND ?<>'opt_out'))", conv["id"], kind, kind, kind)
            row_id = self.db.run("INSERT INTO outbox(conv_id,kind,payload,key,status,created_at) VALUES(?,?,?,?,'pending',?)",
                                 conv["id"], kind, body, f"ndr-{secrets.token_hex(12)}", now)
        return self._perform(conv, row_id) if send else ("pending", None)

    def _perform(self, conv, row_id, background=False):
        row = self.db.one("SELECT * FROM outbox WHERE id=?", row_id)
        if row["status"] != "pending":
            return row["status"], None
        by = f"by {self.actor.name}" if getattr(self.actor, "name", None) else ""
        kind, payload, client = row["kind"], json.loads(row["payload"]), self.client(conv["tenant"])
        self.db.run("UPDATE outbox SET attempts=attempts+1 WHERE id=?", row_id)
        try:
            response = client.write(kind, conv["awb"], payload, row["key"], background=background)
            if not applied(kind, payload, response):
                response = client.shipment(conv["awb"], background=background)
                if not applied(kind, payload, response):
                    raise TMSRejected(200, "NOT_APPLIED", "TMS accepted the call but the shipment did not change")
        except TMSUnavailable as e:
            response = None
            try:  # the write may have worked even though every response was lost
                current = client.shipment(conv["awb"], background=background)
                response = current if applied(kind, payload, current) else None
            except (TMSUnavailable, TMSRejected):
                pass
            if response is None:
                self.db.run("UPDATE outbox SET error=? WHERE id=?", str(e), row_id)
                self.event(conv, "tms_write_pending", f"{kind}: {e}")
                return "pending", None
        except TMSRejected as e:
            already = kind == "opt_out" and e.code == "OPTED_OUT"
            if not already:
                self.db.run("UPDATE outbox SET status='rejected', error=?, done_at=? WHERE id=?", e.code, _iso(self.now()), row_id)
                self.event(conv, "tms_write_rejected", f"{kind}: {e.code}")
                return ("opted_out" if e.code == "OPTED_OUT" else "rejected"), None
            response = {}
        self.db.run("UPDATE outbox SET status='ok', error=NULL, done_at=? WHERE id=?", _iso(self.now()), row_id)
        detail = {"reattempt": lambda: f"{payload['date']} {payload['slot']}", "address": lambda: "new address and pincode saved",
                  "prepaid": lambda: "switched to online payment", "rto": lambda: "return confirmed", "opt_out": lambda: ""}[kind]()
        detail = ", ".join(filter(None, [detail, by]))
        self.event(conv, {"reattempt": "reattempt_scheduled", "address": "address_updated", "prepaid": "payment_switched",
                          "rto": "rto_confirmed", "opt_out": "opted_out"}[kind], detail)
        return "ok", response

    def flush_outbox(self, due_only=False):
        """Retry writes that never got a clear answer, with their original keys, and tell the customer.
        `due_only` waits longer after each failure, up to 10 minutes, so an outage is not made worse."""
        waiting = set()
        for row in self.db.all("SELECT id,conv_id,attempts FROM outbox WHERE status='pending' ORDER BY id"):
            if row["conv_id"] in waiting:  # writes of one chat go in order
                continue
            now, due = self.now(), self.retry_at.get(row["id"])
            if due_only and due and now < due:
                waiting.add(row["conv_id"])
                continue
            self.retry_at[row["id"]] = now + timedelta(seconds=min(600, 15 * 2 ** min(row["attempts"], 6)))
            with self.lock(row["conv_id"]):
                conv = self.conv(row["conv_id"])
                fresh = self.db.one("SELECT * FROM outbox WHERE id=?", row["id"])
                if fresh["status"] != "pending":
                    continue
                payload = json.loads(fresh["payload"])
                outcome, response = self._perform(conv, row["id"], background=True)
                if outcome == "pending":
                    waiting.add(row["conv_id"])
                    if conv["status"] == "active" and self.now() - _parse(fresh["created_at"]) > timedelta(minutes=config.SLOW_WRITE_MIN):
                        note = "TMS write not confirmed yet, retrying"
                        self.db.update_conv(conv["id"], status="needs_human", note=note)
                        self.event(conv, "flagged", note)
                    continue
                self.retry_at.pop(row["id"], None)
                if outcome == "rejected":
                    self.db.run("UPDATE outbox SET status='superseded' WHERE conv_id=? AND status='pending'", conv["id"])
                agent = Agent(conv["ndr"], conv["state"], conv["lang"] or "en", self.now())
                if outcome == "opted_out":
                    self._opt_out_locally(conv, agent)
                    continue
                texts = agent.finished([(fresh["kind"], payload, outcome, response)])
                if conv["status"] != "opted_out" and texts:
                    self.send(conv, "\n".join(texts))
                self._finish_turn(conv, agent, agent.turn, [(fresh["kind"], payload, outcome, response)])

    def check_payments(self):
        """Ask the TMS, at most twice an hour for each parcel, whether an online payment has arrived."""
        now = self.now()
        for r in self.db.all(f"SELECT id FROM conversations c WHERE {UNPAID} LIMIT 200", *self.unpaid_args()):
            if now - self.payment_checked.get(r["id"], now - timedelta(days=1)) < timedelta(minutes=30):
                continue
            self.payment_checked[r["id"]] = now
            conv = self.conv(r["id"])
            if conv["source"] == "sample":
                continue
            mode = self.client(conv["tenant"]).shipment(conv["awb"], background=True).get("payment_mode")
            if mode in ("PREPAID", "PAID", "PREPAID_PAID"):
                with self.lock(r["id"]):
                    state = self.conv(r["id"])["state"]
                    self.db.update_conv(r["id"], state={**state, "paid": True})
                    self.event(conv, "payment_received")

    def unpaid_args(self):
        return [self.now().astimezone(IST).date().isoformat()]

    # ------------------------------------------------------------ reminders
    def remind(self, conv_id):
        with self.lock(conv_id):
            conv = self.conv(conv_id)
            if conv["reminded_at"]:
                raise Conflict("a reminder was already sent")
            if conv["status"] != "active":
                raise Conflict(f"conversation is {conv['status']}")
            if conv["source"] not in TEST and self.quiet_hours():
                raise Conflict(f"it is night, reminders go out after {config.QUIET_TO}:00")
            lang = conv["lang"] or "en"
            self.send(conv, messages.say(lang, "reminder", brand=conv["brand"]))
            self.db.update_conv(conv_id, reminded_at=_iso(self.now()))
            self.event(conv, "reminder_sent", "the only reminder")

    def run_reminders(self):
        now, night = self.now(), self.quiet_hours()
        for c in self.db.all("SELECT id,source,last_customer_at,last_agent_at,reminded_at FROM conversations c WHERE status='active' AND source<>'sample' "
                             "AND json_extract(state,'$.done.reattempt') IS NULL AND json_extract(state,'$.done.rto') IS NULL "  # settled: leave them alone
                             "AND NOT EXISTS (SELECT 1 FROM outbox WHERE conv_id=c.id AND status='pending')"):
            if night and c["source"] not in TEST:
                continue
            last_agent, last_customer = _parse(c["last_agent_at"]), _parse(c["last_customer_at"])
            if not last_agent or (last_customer and last_customer > last_agent):
                continue
            quiet = now - last_agent
            if not c["reminded_at"]:
                if quiet >= timedelta(minutes=config.REMINDER_AFTER_MIN):
                    try:
                        self.remind(c["id"])
                    except Conflict:
                        pass
            elif quiet >= timedelta(minutes=config.HANDOFF_AFTER_MIN):
                call = voice.row(self, c["id"])
                if config.VOICE_CALLS and not call:
                    try:
                        voice.place(self, c["id"])
                    except Conflict:
                        pass
                    continue
                if call and (call["status"] in voice.LIVE or now - _parse(call["ended_at"]) < timedelta(minutes=config.HANDOFF_AFTER_MIN)):
                    continue
                with self.lock(c["id"]):
                    conv = self.conv(c["id"])
                    if conv["status"] == "active" and conv["last_customer_at"] == c["last_customer_at"]:
                        note = "no reply after one reminder" + (" and one call" if call else "")
                        self.db.update_conv(c["id"], status="needs_human", note=note)
                        self.event(conv, "flagged", note)

    # ------------------------------------------------------------ desk actions
    def takeover(self, conv_id, on):
        with self.lock(conv_id):
            conv = self.conv(conv_id)
            if conv["status"] == "opted_out":
                raise Conflict("customer opted out")
            if on:
                self.db.update_conv(conv_id, status="human", note=None)
            elif conv["status"] == "human":
                settled = bool({"reattempt", "rto"} & conv["state"].get("done", {}).keys())
                conv["state"].update(draft={}, misses=0, awaiting=None if settled else "open")
                self.db.update_conv(conv_id, status="resolved" if settled else "active", state=conv["state"])
            self.event(conv, "human_takeover" if on else "returned_to_agent", f"by {self.who()}")

    def desk_message(self, conv_id, text, confirmed=False):
        with self.lock(conv_id):
            conv = self.conv(conv_id)
            if conv["status"] != "human":
                raise Conflict("take over the conversation first")
            if nlu.promises_money(text, conv["ndr"].get("cod_amount")):
                if not confirmed:
                    raise Promise("This may read as a promise of money or free delivery, and the brand would have to pay for it.")
                self.event(conv, "promise_confirmed", f"by {self.who()}")
            self.send(conv, text.strip()[:2000], sender="desk")

    def desk_write(self, conv_id, kind, payload):
        """The desk books an outcome itself, through the same outbox and the same date rules."""
        with self.lock(conv_id):
            conv = self.conv(conv_id)
            if conv["status"] != "human":
                raise Conflict("take over the conversation first")
            agent = Agent(conv["ndr"], conv["state"], conv["lang"] or "en", self.now())
            if kind == "reattempt":
                day = datetime.strptime(payload["date"], "%Y-%m-%d").date()
                if payload["slot"] not in ("morning", "afternoon", "evening") or agent.date_problem(day, payload["slot"]):
                    raise Conflict("choose a time still to come, up to 3 days ahead and not a Sunday")
                if agent.same_booking(payload):
                    raise Conflict("this slot is already booked")
                payload = {"date": payload["date"], "slot": payload["slot"], "note": agent.courier_note("Booked by NDR desk")}
            elif kind == "rto":
                if "rto" in agent.s["done"]:
                    raise Conflict("already marked for return")
                payload = {"reason": "Return confirmed by NDR desk"}
            elif kind == "address":
                line1, landmark, pin = (str(payload.get(k) or "").strip() for k in ("line1", "landmark", "pincode"))
                if not line1 or not (pin.isascii() and pin.isdigit() and len(pin) == 6 and pin[0] != "0"):
                    raise Conflict("give the house and street, and a 6-digit pincode")
                if not self._serviceable(conv, self.client(conv["tenant"]), pin):
                    raise Conflict(f"we do not deliver to pincode {pin}")
                payload = {"line1": line1[:200], "landmark": landmark[:120], "city": agent.city({"pincode": pin}), "pincode": pin}
                if agent.s["done"].get("address") == payload:
                    raise Conflict("this address is already saved")
            elif kind == "prepaid":
                if agent.may_have_paid():
                    raise Conflict("already switched to online payment")
                payload = {"mode": "prepaid"}
            else:
                raise Conflict("unknown action")
            result = (kind, payload, *self._write(conv, kind, payload))
            if result[2] == "opted_out":
                self._opt_out_locally(conv, agent)
                raise Conflict("customer opted out")
            if result[2] == "rejected" and kind in ("address", "prepaid"):
                raise Conflict("the TMS refused this change")  # our typing, so the customer need not hear of it
            texts = agent.finished([result])
            if texts:
                self.send(conv, "\n".join(texts))
            self._finish_turn(conv, agent, agent.turn, [result])
            return result[2]

    def dispute(self, conv_id, status):
        """The desk follows up a visit the customer says never happened."""
        if status not in DISPUTE:
            raise Conflict("unknown step")
        with self.lock(conv_id):
            conv = self.conv(conv_id)
            if not self.db.one("SELECT 1 FROM disputes WHERE conv_id=?", conv_id):
                raise Conflict("the customer has not disputed this visit")
            self.db.run("UPDATE disputes SET status=?, updated_at=? WHERE conv_id=?", status, _iso(self.now()), conv_id)
            self.event(conv, "dispute_" + status, DISPUTE[status])

    def dispute_view(self, conv):
        row = self.db.one("SELECT status,at FROM disputes WHERE conv_id=?", conv["id"])
        if not row:
            return None
        ndr = conv["ndr"]
        when = _parse(ndr["attempted_at"]).astimezone(IST)
        # No name, phone number or address: the courier company can find the visit from the AWB.
        row["request"] = (f"AWB {conv['awb']}: attempt {ndr.get('attempt_no') or 1} was reported failed on {when:%d %b %Y at %I:%M %p} "
                          f"with the remark \"{ndr.get('courier_remark') or 'none'}\". The customer says this is not what happened. "
                          "Please send the call log and the GPS point or door photo for this attempt.")
        return row

    # ------------------------------------------------------------ NDR intake
    def poll(self):
        """Read the feed. New NDRs join at the end, so most polls read only the tail; an hourly full
        sweep catches anything that moved, and covers webhooks that the TMS drops."""
        if not config.TMS_API_KEY:
            return 0
        tenant, now = self.tenant(config.TMS_API_KEY), self.now()
        client = self.client(tenant)
        sweep = self.poll_state["last_sweep"]
        full = sweep is None or now - sweep > timedelta(hours=1)
        first = client.ndr_page(1)
        last = max(1, -(-first["total"] // max(1, first["per_page"])))
        new = 0
        for ndr in client.iter_open_ndrs(1 if full else max(1, last - 1)):
            seen = self.db.one("SELECT json_extract(ndr,'$.ndr_id') id FROM ndrs WHERE tenant=? AND awb=?", tenant, ndr["awb"])
            if not seen or seen["id"] != ndr["ndr_id"]:  # a second failed attempt is a new NDR on the same AWB
                new += 1
                self.db.run("INSERT OR REPLACE INTO ndrs(tenant,awb,ndr,attempted_at,seen_at,handled) VALUES(?,?,?,?,?,0)",
                            tenant, ndr["awb"], json.dumps(ndr, ensure_ascii=False), ndr["attempted_at"], _iso(now))
        self.poll_state["last_poll"] = now
        if full:
            self.poll_state["last_sweep"] = now
        return new

    def outreach_left(self):
        """How many more customers may be contacted without a person starting it (OUTREACH_MAX)."""
        if not config.OUTREACH_MAX:
            return math.inf
        return config.OUTREACH_MAX - self.db.one("SELECT COUNT(*) n FROM conversations WHERE source IN ('poll','webhook')")["n"]

    def outreach(self, limit):
        """Contact waiting customers, most recent failure first: those are the ones still inside 30 minutes."""
        limit = min(limit, self.outreach_left())
        if not config.TMS_API_KEY or self.quiet_hours() or limit <= 0:
            return
        tenant, tried = self.tenant(config.TMS_API_KEY), 0
        busy = {r["phone_hash"] for r in self.db.all("SELECT phone_hash FROM conversations WHERE tenant=? AND status='active' "
                                                     "AND source NOT IN ('eval','demo')", tenant)}
        for row in self.db.all("SELECT awb,ndr FROM ndrs WHERE tenant=? AND handled=0 ORDER BY attempted_at DESC", tenant):
            if tried >= limit:
                break
            if self._phone_hash(json.loads(row["ndr"])) in busy:
                continue  # stays in the queue until their current chat ends
            tried += 1
            try:
                self.start(row["awb"], config.TMS_API_KEY, "poll")
            except Held:
                continue
            except (NotFound, TMSRejected) as e:
                log.warning("cannot contact %s: %s", row["awb"], e)
            self.db.run("UPDATE ndrs SET handled=1 WHERE tenant=? AND awb=?", tenant, row["awb"])

    def webhook(self, awb):
        """A webhook only names the AWB; the NDR itself is always read from the TMS."""
        if self.outreach_left() <= 0:
            return None
        try:
            conv_id, _ = self.start(awb, config.TMS_API_KEY, "webhook")
        except Held:
            return None  # polling stores this NDR, and outreach returns to it
        self.db.run("UPDATE ndrs SET handled=1 WHERE tenant=? AND awb=?", self.tenant(config.TMS_API_KEY), awb)
        return conv_id

    def background(self):
        last_poll = None
        while not self.stop_event.wait(config.TICK_SECONDS if last_poll else 1):
            now = self.now()
            jobs = [lambda: self.flush_outbox(due_only=True), lambda: voice.expire(self), self.run_reminders, self.check_payments]
            if last_poll is None or (now - last_poll).total_seconds() >= config.POLL_SECONDS:
                jobs.append(self.poll)
                last_poll = now
            if config.AUTO_OUTREACH:
                jobs.append(lambda: self.outreach(config.OUTREACH_PER_TICK))
            for job in jobs:
                try:
                    job()
                    if job == self.poll:
                        self.poll_state["error"] = None
                except Exception as e:  # one failed job must not stop the loop
                    if job == self.poll:
                        self.poll_state["error"] = type(e).__name__
                    log.warning("background job failed: %s: %s", type(e).__name__, e)

    # ------------------------------------------------------------ metrics
    def metrics(self):
        """Rescued means a new visit is booked in the TMS. A corrected address or a payment link alone does not count.
        Percentages are of everyone contacted, and times run from the failed attempt, so silence counts against us."""
        now = self.now()
        rows = self.db.all("SELECT * FROM conversations WHERE last_agent_at IS NOT NULL")
        for r in rows:
            r["done"] = json.loads(r["state"]).get("done", {})
            r["failed_at"] = _parse(json.loads(r["ndr"])["attempted_at"])
        ids = lambda sql: {x["id"] for x in self.db.all(sql)}
        wrote = ids("SELECT DISTINCT conv_id id FROM outbox WHERE kind='reattempt' AND status='ok'")
        with_desk = ids("SELECT DISTINCT conv_id id FROM events WHERE kind IN ('flagged','human_takeover')")
        pct = lambda n, d: round(100 * n / d, 1) if d else None
        rescued = [r for r in rows if r["id"] in wrote and "reattempt" in r["done"]]
        rto = [r for r in rows if "rto" in r["done"]]
        no_slot = [r for r in rows if r["done"].keys() & {"address", "prepaid"} and not r["done"].keys() & {"reattempt", "rto"}]
        minutes = lambda r: (_parse(r["resolved_at"]) - r["failed_at"]).total_seconds() / 60
        solved = sorted(minutes(r) for r in rows if r["resolved_at"])
        # The median customer. If more than half are still open there is no median yet, however fast the others were.
        median = statistics.median_high(solved + [math.inf] * (len(rows) - len(solved))) if rows else math.inf
        half_hour = timedelta(minutes=30)
        # Nobody could contact a parcel in 30 minutes that failed before this service was running, so those are counted apart.
        started = _parse(self.db.one("SELECT v FROM meta WHERE k='started_at'")["v"])
        new = [r for r in rows if r["source"] == "sample" or r["failed_at"] >= started]
        fast = sum(_parse(r["created_at"]) - r["failed_at"] <= half_hour for r in new)
        first = [(_parse(r["created_at"]) - r["failed_at"]).total_seconds() / 60 for r in new]
        queue = [_parse(x["attempted_at"]) for x in self.db.all("SELECT attempted_at FROM ndrs WHERE handled=0")]
        older = sum(at < started for at in queue)
        late = sum(at >= started and now - at > half_hour for at in queue)
        sent = self.db.one("SELECT COUNT(*) n FROM messages WHERE sender<>'customer' AND via IS NULL")["n"]
        calls = self.db.all("SELECT conv_id,answered_at FROM calls")
        answered = [c for c in calls if c["answered_at"]]
        cost = {"messages": sent * config.WA_MESSAGE_INR, "calls": len(answered) * config.CALL_INR, "model": sum(r["llm_inr"] for r in rows), "desk": len(with_desk) * config.DESK_CASE_INR}
        total = sum(cost.values())
        by = lambda key: {k: sum(1 for r in rows if (r[key] or "none") == k) for k in sorted({r[key] or "none" for r in rows})}
        disputes = self.db.all("SELECT d.status,d.city FROM disputes d")
        places = {}
        for r in rows:
            city = (json.loads(r["ndr"]).get("address") or {}).get("city") or "Not known"
            places.setdefault(city, {"place": city, "contacted": 0, "disputed": 0, "no_proof": 0})["contacted"] += 1
        for d in disputes:
            place = places.setdefault(d["city"], {"place": d["city"], "contacted": 0, "disputed": 0, "no_proof": 0})
            place["disputed"] += 1
            place["no_proof"] += d["status"] == "no_proof"
        ended = [r for r in rows if r["status"] in ("opted_out", "closed") and not r["done"].keys() & {"reattempt", "rto"}]
        return {
            "contacted": len(rows), "test_chats": sum(r["source"] in ("eval", "demo") for r in rows), "sample_chats": sum(r["source"] == "sample" for r in rows),
            "replied": sum(bool(r["last_customer_at"]) for r in rows), "resolved": len(rescued) + len(rto),
            "rescued": len(rescued), "rescued_pct": pct(len(rescued), len(rows)), "fixed_no_slot": len(no_slot),
            "rto": len(rto), "ended_without_fix": len(ended), "unresolved": len(rows) - len(rescued) - len(rto) - len(ended),
            "needs_human": self.db.one("SELECT COUNT(*) n FROM conversations WHERE status='needs_human'")["n"],
            "median_minutes_to_resolve": None if median == math.inf else round(median, 1),
            "median_minutes_resolved_only": round(statistics.median(solved), 1) if solved else None,
            "resolved_within_2h_pct": pct(sum(m <= 120 for m in solved), len(rows)),
            "contacted_within_30_min_pct": pct(fast, len(new) + late), "timed_cases": len(new) + late, "timed_samples": sum(r["source"] == "sample" for r in new),
            "older_contacted": len(rows) - len(new), "older_waiting": older, "started_at": _iso(started),
            "median_minutes_to_contact": round(statistics.median(first), 1) if first else None,
            "unpaid": self.db.one(f"SELECT COUNT(*) n FROM conversations c WHERE {UNPAID}", *self.unpaid_args())["n"],
            "cost_inr": round(total, 2), "cost_parts": {k: round(v, 2) for k, v in cost.items()}, "desk_cases": len(with_desk),
            "cost_per_rescued_inr": round(total / len(rescued), 2) if rescued else None,
            "calls": len(calls), "calls_answered": len(answered),
            "disputed": len(disputes), "disputes_open": sum(d["status"] in ("open", "asked") for d in disputes),
            "disputes_no_proof": sum(d["status"] == "no_proof" for d in disputes),
            "disputes_by_place": sorted((p for p in places.values() if p["disputed"]), key=lambda p: -p["disputed"])[:8],
            "waiting": len(queue), "auto_outreach": config.AUTO_OUTREACH, "outreach_max": config.OUTREACH_MAX, "quiet_now": self.quiet_hours(),
            "quiet_hours": [config.QUIET_FROM, config.QUIET_TO],
            "by_status": by("status"), "by_outcome": by("outcome"), "by_reason": by("reason"), "by_brand": by("brand"),
            "llm": self.reader.name,
            "poll": {k: str(v) if v else None for k, v in self.poll_state.items()},
        }


from . import voice  # noqa: E402  (voice builds on the names above)
