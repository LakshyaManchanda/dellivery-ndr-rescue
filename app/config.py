"""All settings come from the environment. See .env.example."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _bool(name, default=False):
    return os.environ.get(name, str(int(default))).strip().lower() in ("1", "true", "yes", "on")


TMS_BASE_URL = os.environ.get("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")
TMS_API_KEY = os.environ.get("TMS_API_KEY", "")
TMS_RPM = int(os.environ.get("TMS_RPM", "30"))
# Background work leaves this many requests a minute free for live conversations.
TMS_RESERVED_RPM = int(os.environ.get("TMS_RESERVED_RPM", "10"))
TMS_TIMEOUT = float(os.environ.get("TMS_TIMEOUT", "8"))
# How long one customer turn may wait on the TMS before the write moves to the background.
TMS_DEADLINE = float(os.environ.get("TMS_DEADLINE", "45"))

DB_PATH = os.environ.get("DB_PATH", str(ROOT / "ndr.db"))
PUBLIC_URL = os.environ.get("PUBLIC_URL", os.environ.get("RENDER_EXTERNAL_URL", "")).rstrip("/")
EVAL_HOOKS = _bool("EVAL_HOOKS")
OPS_USER = os.environ.get("OPS_USER", "ops")
OPS_PASSWORD = os.environ.get("OPS_PASSWORD", "")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")

AUTO_OUTREACH = _bool("AUTO_OUTREACH")
OUTREACH_PER_TICK = int(os.environ.get("OUTREACH_PER_TICK", "2"))
POLL_SECONDS = float(os.environ.get("POLL_SECONDS", "60"))
TICK_SECONDS = float(os.environ.get("TICK_SECONDS", "15"))
REMINDER_AFTER_MIN = float(os.environ.get("REMINDER_AFTER_MIN", "60"))
HANDOFF_AFTER_MIN = float(os.environ.get("HANDOFF_AFTER_MIN", "60"))

# No first message or reminder is sent between these hours (IST). Replies to a customer who writes are always sent.
QUIET_FROM = int(os.environ.get("QUIET_FROM", "21"))
QUIET_TO = int(os.environ.get("QUIET_TO", "9"))

# The LLM layer is off without a key; the deterministic parser then handles every message.
LLM_ENABLED = _bool("LLM_ENABLED", True) and bool(os.environ.get("ANTHROPIC_API_KEY"))
LLM_MODEL = os.environ.get("LLM_MODEL", "claude-opus-5-6")
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "12"))
# USD per million tokens (input, output).
LLM_PRICES = {
    "claude-opus-5-6": (4.0, 20.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
USD_INR = float(os.environ.get("USD_INR", "90"))
# Three assumed prices, to be replaced with contract rates. Every message we send is counted, although WhatsApp
# gives some replies free, and every case that reaches the desk costs about four minutes of a person's time.
WA_MESSAGE_INR = float(os.environ.get("WA_MESSAGE_INR", "0.15"))
DESK_CASE_INR = float(os.environ.get("DESK_CASE_INR", "8"))

OPS_CONTACT = os.environ.get("OPS_CONTACT", "Dellivery support")

LANGS = ("en", "hinglish", "hi", "ta")
ACTIONS = ("reattempt", "address", "prepaid", "rto")
_brands = json.loads((ROOT / "app" / "brands.json").read_text(encoding="utf-8"))


def brand_config(brand):
    return {**_brands["default"], **_brands.get(brand, {})}
