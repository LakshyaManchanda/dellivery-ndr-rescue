import hmac
import logging
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, demo, preview, privacy, telegram, voice
from .service import UNPAID, Conflict, NotFound, Promise, Service
from .tms import TMSRejected, TMSUnavailable

STATIC = Path(__file__).parent / "static"
log = logging.getLogger("web")
PAGE = {"Cache-Control": "no-cache", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"}


class StartIn(BaseModel):
    awb: str = Field(min_length=1, max_length=64, pattern=r"^[\w-]+$")
    tms_api_key: str = Field(min_length=1, max_length=200, pattern=r"^[\x21-\x7e]+$")


class TextIn(BaseModel):
    text: str = Field(max_length=4000)


class DeskTextIn(TextIn):
    confirmed: bool = False


class LangIn(BaseModel):
    lang: str = Field(max_length=10)


class KeyIn(BaseModel):
    key: str = Field(pattern=r"^[0-9*]$")


class DisputeIn(BaseModel):
    status: str


class ActionIn(BaseModel):
    kind: str
    date: str | None = Field(None, pattern=r"^\d{4}-\d\d-\d\d$")
    slot: str | None = None
    line1: str | None = Field(None, max_length=200)
    landmark: str | None = Field(None, max_length=120)
    pincode: str | None = Field(None, max_length=10)


class TestNdrIn(BaseModel):
    reason_code: str = Field(pattern=r"^[A-Z_]+$")
    language: str | None = None
    customer_name: str = Field("Asha Verma", max_length=60)


def create_app(service=None, eval_hooks=None, background=True):
    privacy.setup_logging()
    password = config.DEMO_PASSWORD or config.OPS_PASSWORD or secrets.token_urlsafe(9)

    @asynccontextmanager
    async def lifespan(app):
        if config.DEMO_PASSWORD:
            demo.load_safely(app.state.svc)
        elif not config.OPS_PASSWORD:
            print(f"OPS_PASSWORD is not set. Console login for this run: {config.OPS_USER} / {password}", flush=True)
        if background:
            threading.Thread(target=app.state.svc.background, daemon=True).start()
            if app.state.bot:
                app.state.bot.start()
            if config.PUBLIC_URL and config.TMS_API_KEY and config.WEBHOOK_SECRET:
                threading.Thread(target=register_webhook, daemon=True).start()
        yield
        app.state.svc.stop_event.set()

    app = FastAPI(title="Dellivery NDR Rescue", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.svc = svc = service or Service()
    app.state.bot = bot = telegram.Bot(svc, config.TELEGRAM_BOT_TOKEN) if config.TELEGRAM_BOT_TOKEN else None
    logins = {config.OPS_USER: password}
    if config.OPS_USERS:  # named logins replace the shared one, except on the public demo
        logins = {**config.OPS_USERS, **(logins if config.DEMO_PASSWORD else {})}

    def register_webhook():
        try:
            svc.client(svc.tenant(config.TMS_API_KEY)).register_webhook(
                f"{config.PUBLIC_URL}/api/webhooks/tms/{config.WEBHOOK_SECRET}")
            log.info("webhook registered")
        except Exception as e:
            log.warning("webhook not registered, polling covers it: %s", type(e).__name__)

    @app.exception_handler(NotFound)
    def _nf(_, e):
        return _error(404, str(e))

    @app.exception_handler(Conflict)
    def _cf(_, e):
        return _error(409, str(e))

    @app.exception_handler(Promise)
    def _pr(_, e):
        return _error(409, str(e), promise=True)

    @app.exception_handler(TMSUnavailable)
    def _tu(_, e):
        return _error(503, "TMS is unavailable, try again")

    @app.exception_handler(TMSRejected)
    def _tr(_, e):
        return _error(e.status if e.status in (401, 403, 404) else 422, f"TMS: {e.code}")

    basic = HTTPBasic()

    def ops(cred: HTTPBasicCredentials = Depends(basic)):
        name = None
        for user, secret in logins.items():
            if hmac.compare_digest(cred.username.encode(), user.encode()) & hmac.compare_digest(cred.password.encode(), secret.encode()):
                name = user
        if not name:
            raise HTTPException(401, "wrong login", headers={"WWW-Authenticate": "Basic"})
        return name

    def ops_write(name=Depends(ops), x_ops: str = Header(None)):
        if x_ops != "1":  # a custom header cannot be sent cross-site, so this blocks CSRF
            raise HTTPException(403, "missing X-Ops header")
        return name

    # Uptime monitors often send HEAD.
    @app.api_route("/healthz", methods=["GET", "HEAD"])
    def health():
        svc.db.one("SELECT 1")
        return {"ok": True}

    @app.api_route("/", methods=["GET", "HEAD"])
    def home():
        return FileResponse(STATIC / "home.html", headers=PAGE)

    @app.get("/api/desk-login")
    def desk_login():
        """The front page shows this login on the public demo. A real deployment has no DEMO_PASSWORD and shows nothing."""
        return {"user": config.OPS_USER, "password": config.DEMO_PASSWORD} if config.DEMO_PASSWORD else {}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/preview")
    def example(reason: str = "CUSTOMER_NOT_REACHABLE", lang: str = "en"):
        try:
            return preview.example(reason, lang)
        except KeyError:
            raise NotFound("no such example")

    # ---------------------------------------------------------- eval hooks (EVAL_HOOKS=1)
    if config.EVAL_HOOKS if eval_hooks is None else eval_hooks:
        @app.post("/api/eval/conversations")
        def eval_start(body: StartIn):
            conv_id, texts = svc.start(body.awb, body.tms_api_key, "eval")
            return {"conversation_id": conv_id, "messages": [{"text": t} for t in texts]}

        @app.post("/api/eval/conversations/{conv_id}/messages")
        def eval_message(conv_id: str, body: TextIn):
            if svc.conv(conv_id)["source"] != "eval":
                raise NotFound("no such conversation")
            return {"messages": [{"text": t} for t in svc.customer_message(conv_id, body.text)]}

    # ---------------------------------------------------------- customer chat
    def by_token(token):
        row = svc.db.one("SELECT id FROM conversations WHERE token=?", token)
        if not row:
            raise NotFound("no such chat")
        return row["id"]

    @app.get("/c/{token}")
    def chat_page(token: str):
        by_token(token)
        return FileResponse(STATIC / "chat.html", headers=PAGE)

    @app.get("/api/chat/{token}")
    def chat_read(token: str, after: int = 0):
        conv_id = by_token(token)
        return {**svc.chat_view(conv_id, after), "ringing": voice.screen(svc, conv_id),
                "telegram": bot.link(token) if bot else None}

    @app.post("/api/chat/{token}/call/answer")
    def call_answer(token: str):
        return voice.answer(svc, by_token(token))

    @app.post("/api/chat/{token}/call/press")
    def call_press(token: str, body: KeyIn):
        return voice.press(svc, by_token(token), body.key)

    @app.post("/api/chat/{token}/call/end")
    def call_end(token: str):
        voice.hang_up(svc, by_token(token))
        return {"ok": True}

    @app.post("/api/chat/{token}/language")
    def chat_language(token: str, body: LangIn):
        svc.set_language(by_token(token), body.lang)
        return {"ok": True}

    @app.post("/api/chat/{token}")
    def chat_send(token: str, body: TextIn):
        svc.customer_message(by_token(token), body.text)
        return {"ok": True}

    # ---------------------------------------------------------- TMS webhook
    @app.post("/api/webhooks/tms/{secret}")
    async def tms_webhook(secret: str, request: Request):
        if not config.WEBHOOK_SECRET or not hmac.compare_digest(secret.encode(), config.WEBHOOK_SECRET.encode()):
            raise HTTPException(404)
        body = await request.json()
        inner = next((body[k] for k in ("data", "ndr", "payload") if isinstance(body, dict) and isinstance(body.get(k), dict)), body)
        awb = inner.get("awb") if isinstance(inner, dict) else None
        if isinstance(awb, str) and awb and config.AUTO_OUTREACH:
            # Answer at once; the work continues in the background and polling is the safety net.
            threading.Thread(target=_quietly, args=(svc.webhook, awb), daemon=True).start()
        return {"ok": True}

    # ---------------------------------------------------------- ops console
    @app.get("/ops", dependencies=[Depends(ops)])
    def console():
        return FileResponse(STATIC / "console.html", headers=PAGE)

    @app.get("/api/ops/metrics", dependencies=[Depends(ops)])
    def metrics():
        return svc.metrics()

    @app.get("/api/ops/conversations", dependencies=[Depends(ops)])
    def conversations(status: str = "", reason: str = "", brand: str = "", lang: str = "", outcome: str = "", q: str = "", disputed: bool = False, unpaid: bool = False, limit: int = 200):
        where, args = [], []
        for col, val in (("status", status), ("reason", reason), ("brand", brand), ("lang", lang), ("outcome", outcome)):
            if val:
                where.append(f"c.{col}=?")
                args.append(val)
        if disputed:
            where.append("c.id IN (SELECT conv_id FROM disputes WHERE status IN ('open','asked'))")
        if unpaid:
            where.append(UNPAID)
            args += svc.unpaid_args()
        if q:
            where.append("(c.awb LIKE ? OR json_extract(c.ndr,'$.customer.name') LIKE ?)")
            args += [f"%{q}%"] * 2
        sql = ("SELECT c.id,c.awb,c.brand,c.reason,c.lang,c.status,c.outcome,c.note,c.source,c.created_at,c.reminded_at,c.last_customer_at,"
               "COALESCE((SELECT status FROM disputes WHERE conv_id=c.id),'') disputed,"
               "json_extract(c.ndr,'$.customer.name') customer, m.text last_text, m.sender last_sender, m.at last_at "
               "FROM conversations c LEFT JOIN messages m ON m.id=(SELECT MAX(id) FROM messages WHERE conv_id=c.id) "
               + ("WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY (c.status='needs_human') DESC, COALESCE(m.at,c.created_at) DESC LIMIT ?")
        return svc.db.all(sql, *args, min(limit, 500))

    @app.get("/api/ops/conversations/{conv_id}", dependencies=[Depends(ops)])
    def conversation(conv_id: str):
        c = svc.conv(conv_id)
        ndr, customer = c["ndr"], c["ndr"].get("customer") or {}
        return {
            **{k: c[k] for k in ("id", "awb", "brand", "reason", "lang", "status", "outcome", "note", "source", "created_at",
                                 "resolved_at", "reminded_at", "llm_inr")},
            "disputed": bool(c["state"].get("disputed")), "dispute": svc.dispute_view(c), "booked": c["state"].get("done", {}).get("reattempt"),
            "unpaid": "prepaid" in c["state"].get("done", {}) and not c["state"].get("paid"),
            "draft": c["state"].get("draft") or {}, "last_customer_at": c["last_customer_at"],
            "chat_url": f"/c/{c['token']}", "call": (voice.row(svc, conv_id) or {}).get("status"), "calls_on": config.VOICE_CALLS,
            "customer": {"name": customer.get("name"), "phone": privacy.mask_phone(customer.get("phone"))},
            "shipment": {k: ndr.get(k) for k in ("attempt_no", "attempted_at", "courier_remark", "cod_amount", "items", "address")}
            | ({"address": c["state"]["done"]["address"]} if c["state"].get("done", {}).get("address") else {}),
            "online": "prepaid" in c["state"].get("done", {}) or ndr.get("payment_mode") not in (None, "COD"),
            "messages": svc.messages(conv_id, names=True),
            "events": svc.db.all("SELECT kind,detail,at FROM events WHERE conv_id=? ORDER BY id", conv_id),
            "writes": svc.db.all("SELECT kind,status,attempts,error,created_at FROM outbox WHERE conv_id=? ORDER BY id", conv_id),
        }

    @app.get("/api/ops/conversations/{conv_id}/tms", dependencies=[Depends(ops)])
    def tms_view(conv_id: str):
        c = svc.conv(conv_id)
        s = svc.client(c["tenant"]).shipment(c["awb"])
        return {k: s.get(k) for k in ("status", "payment_mode", "next_attempt", "opted_out", "timeline")}

    @app.post("/api/ops/conversations/{conv_id}/phone")
    def phone(conv_id: str, who: str = Depends(ops_write)):
        c = svc.conv(conv_id)
        if c["status"] == "opted_out":
            raise Conflict("customer opted out")
        with svc.acting(who):
            svc.event(c, "phone_viewed", f"by {who}")
        return {"phone": (c["ndr"].get("customer") or {}).get("phone")}

    @app.post("/api/ops/conversations/{conv_id}/takeover")
    def takeover(conv_id: str, who: str = Depends(ops_write)):
        with svc.acting(who):
            svc.takeover(conv_id, True)
        return {"ok": True}

    @app.post("/api/ops/conversations/{conv_id}/release")
    def release(conv_id: str, who: str = Depends(ops_write)):
        with svc.acting(who):
            svc.takeover(conv_id, False)
        return {"ok": True}

    @app.post("/api/ops/conversations/{conv_id}/messages")
    def desk_message(conv_id: str, body: DeskTextIn, who: str = Depends(ops_write)):
        if not body.text.strip():
            raise HTTPException(422, "empty message")
        with svc.acting(who):
            svc.desk_message(conv_id, body.text, body.confirmed)
        return {"ok": True}

    @app.post("/api/ops/conversations/{conv_id}/dispute")
    def dispute(conv_id: str, body: DisputeIn, who: str = Depends(ops_write)):
        with svc.acting(who):
            svc.dispute(conv_id, body.status)
        return {"ok": True}

    @app.post("/api/ops/conversations/{conv_id}/remind")
    def remind(conv_id: str, who: str = Depends(ops_write)):
        with svc.acting(who):
            svc.remind(conv_id)
        return {"ok": True}

    @app.post("/api/ops/conversations/{conv_id}/call")
    def call(conv_id: str, who: str = Depends(ops_write)):
        with svc.acting(who):
            voice.place(svc, conv_id, by="desk")
        return {"ok": True}

    @app.post("/api/ops/conversations/{conv_id}/action")
    def action(conv_id: str, body: ActionIn, who: str = Depends(ops_write)):
        if body.kind == "reattempt" and not (body.date and body.slot):
            raise HTTPException(422, "date and slot are required")
        with svc.acting(who):
            return {"result": svc.desk_write(conv_id, body.kind, body.model_dump(exclude={"kind"}))}

    @app.post("/api/ops/test-ndr", dependencies=[Depends(ops_write)])
    def test_ndr(body: TestNdrIn):
        if not config.TMS_API_KEY:
            raise Conflict("TMS_API_KEY is not set")
        client = svc.client(svc.tenant(config.TMS_API_KEY))
        ndr = client.create_test_ndr(body.reason_code, body.language, body.customer_name)
        # "demo" is scoped like eval: the sandbox gives every test NDR the same phone number.
        conv_id, _ = svc.start(ndr["awb"], config.TMS_API_KEY, "demo")
        return {"id": conv_id}

    return app


def _quietly(fn, *args):
    try:
        fn(*args)
    except Exception as e:
        log.warning("webhook work failed, polling will retry: %s", type(e).__name__)


def _error(status, message, **more):
    from fastapi.responses import JSONResponse
    return JSONResponse({"error": message, **more}, status_code=status)


app = create_app()
