"""Chat with the agent in the Telegram app, so that a message arrives on the customer's own phone.

Telegram does not let a bot write first. The customer opens the bot once from their chat page, and from then on every
message we send, reminders and desk replies included, also reaches them there. Replies follow the same path as the web
chat, so the same checks, confirmation and single TMS write apply. Off unless TELEGRAM_BOT_TOKEN is set.
"""
import logging
import queue
import threading

import httpx

from .messages import say

log = logging.getLogger("telegram")


class Bot:
    def __init__(self, svc, token, client=None):
        self.svc, self.base, self.name = svc, f"https://api.telegram.org/bot{token}/", None
        self.client = client or httpx.Client(timeout=40)
        self.out = queue.Queue()
        svc.listeners.append(self.tell)

    def api(self, method, **body):
        r = self.client.post(self.base + method, json=body)
        r.raise_for_status()
        return r.json()["result"]

    def link(self, token):
        """Opens the bot with this chat already chosen."""
        return f"https://t.me/{self.name}?start={token}" if self.name else None

    # ------------------------------------------------------------ to the customer
    def tell(self, conv_id, text):
        """Called for every message we send. A slow Telegram must not slow down the chat, so it only joins a queue."""
        for r in self.svc.db.all("SELECT chat_id FROM telegram WHERE conv_id=?", conv_id):
            self.out.put((r["chat_id"], conv_id, text))

    def buttons(self, conv_id):
        """The same choices as on the chat page. Taking the lock waits until the current turn is saved."""
        with self.svc.lock(conv_id):
            view = self.svc.chat_view(conv_id)
        c, u = view["choices"], view["ui"]
        rows = []
        if c["kind"] == "when":
            rows = [[f"{d['label']}, {s['label']}" for s in d["slots"]] for d in c["days"]]
        elif c["kind"] == "pay":
            rows = [[u["say_online"]], [u["say_cash"]]]
        elif c["kind"] == "stop_or":
            rows = [["STOP"], [u["say_nowant"]]]
        elif c["kind"] == "confirm":
            rows = [[u["say_yes_return"]], [u["say_no_return"]]] if c["is_return"] else [[u["say_yes"]], [u["say_no"]]]
        if not rows:
            return {"remove_keyboard": True}
        return {"keyboard": [[{"text": t} for t in row] for row in rows], "resize_keyboard": True, "one_time_keyboard": True}

    def deliver(self, chat_id, conv_id, text):
        self.api("sendMessage", chat_id=chat_id, text=text, reply_markup=self.buttons(conv_id) if conv_id else {"remove_keyboard": True})

    # ------------------------------------------------------------ from the customer
    def receive(self, update):
        m = update.get("message") or {}
        chat = m.get("chat") or {}
        if chat.get("type") != "private":
            return
        text = (m.get("text") or "").strip()
        if text.startswith("/start"):
            token = text.partition(" ")[2].strip()
            conv = self.svc.db.one("SELECT id,status FROM conversations WHERE token=?", token) if token else None
            if not conv:
                return self.out.put((chat["id"], None, say("en", "tg_start")))
            if conv["status"] == "opted_out":
                return
            self.svc.db.run("INSERT OR REPLACE INTO telegram(chat_id,conv_id) VALUES(?,?)", chat["id"], conv["id"])
            self.svc.event(self.svc.conv(conv["id"]), "telegram_opened")
            last = [x["text"] for x in self.svc.messages(conv["id"]) if x["sender"] != "customer"][-1:]
            for x in last:
                self.out.put((chat["id"], conv["id"], x))
            return
        row = self.svc.db.one("SELECT conv_id FROM telegram WHERE chat_id=?", chat["id"])
        if not row:
            return self.out.put((chat["id"], None, say("en", "tg_start")))
        conv = self.svc.conv(row["conv_id"])
        if m.get("location"):
            text = "https://maps.google.com/?q={latitude:.5f},{longitude:.5f}".format(**m["location"])
        if not text:
            if conv["status"] not in ("opted_out", "human"):
                self.out.put((chat["id"], conv["id"], say(conv["lang"] or "en", "text_only")))
            return
        self.svc.customer_message(conv["id"], "STOP" if text.lower() == "/stop" else text)

    # ------------------------------------------------------------ threads
    def start(self):
        for loop in (self._send_loop, self._read_loop):
            threading.Thread(target=loop, daemon=True).start()

    def _send_loop(self):
        while not self.svc.stop_event.is_set():
            try:
                item = self.out.get(timeout=2)
            except queue.Empty:
                continue
            try:
                self.deliver(*item)
            except Exception as e:  # the web page still has the message
                log.warning("message not delivered: %s", type(e).__name__)

    def _read_loop(self):
        offset = 0
        while not self.svc.stop_event.is_set():
            try:
                if not self.name:
                    self.name = self.api("getMe")["username"]
                    log.info("bot is ready")
                updates = self.api("getUpdates", offset=offset, timeout=25, allowed_updates=["message"])
            except Exception as e:  # never log the address: it holds the token
                log.warning("cannot read: %s", type(e).__name__)
                self.svc.stop_event.wait(5)
                continue
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    self.receive(update)
                except Exception as e:
                    log.warning("update failed: %s", type(e).__name__)
