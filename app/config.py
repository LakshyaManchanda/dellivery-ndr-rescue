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
# One login for each person: "asha:password one,ravi:password two". Their names are recorded with what they do.
OPS_USERS = dict(pair.strip().split(":", 1) for pair in os.environ.get("OPS_USERS", "").split(",") if ":" in pair)
# Public demo only: shown on the front page, used in place of OPS_PASSWORD, and fills the desk with sample cases.
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "").strip()
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")

AUTO_OUTREACH = _bool("AUTO_OUTREACH")
# Stop after this many customers from the feed. 0 = no limit.
OUTREACH_MAX = int(os.environ.get("OUTREACH_MAX", "0"))
OUTREACH_PER_TICK = int(os.environ.get("OUTREACH_PER_TICK", "2"))
POLL_SECONDS = float(os.environ.get("POLL_SECONDS", "60"))
TICK_SECONDS = float(os.environ.get("TICK_SECONDS", "15"))
REMINDER_AFTER_MIN = float(os.environ.get("REMINDER_AFTER_MIN", "60"))
HANDOFF_AFTER_MIN = float(os.environ.get("HANDOFF_AFTER_MIN", "60"))

# One automatic call after an unanswered reminder. It rings on the customer's page; no phone company is involved.
VOICE_CALLS = _bool("VOICE_CALLS")
CALL_RING_SECONDS = float(os.environ.get("CALL_RING_SECONDS", "45"))
# Assumed price of one answered call of about a minute.
CALL_INR = float(os.environ.get("CALL_INR", "1"))

# A Telegram bot token turns on chat in the Telegram app. Without it the chat is on the web page only.
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()

# A TMS write that is still not confirmed after this long goes to the desk.
SLOW_WRITE_MIN = float(os.environ.get("SLOW_WRITE_MIN", "10"))

# No first message or reminder is sent between these hours (IST). Replies to a customer who writes are always sent.
QUIET_FROM = int(os.environ.get("QUIET_FROM", "21"))
QUIET_TO = int(os.environ.get("QUIET_TO", "9"))

# The language model layer is off without a key; the rule-based parser then handles every message.
# Both services have a free plan. They are tried in this order, so the second covers the first one's daily limit.
_SERVICES = (
    {"name": "groq", "key": os.environ.get("GROQ_API_KEY", "").strip(), "url": "https://api.groq.com/openai/v1/chat/completions",
     "model": os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"), "extra": {"reasoning_effort": "low"}},
    # data_collection=deny: only hosts that do not store or train on prompts may answer.
    {"name": "openrouter", "key": os.environ.get("OPENROUTER_API_KEY", "").strip(), "url": "https://openrouter.ai/api/v1/chat/completions",
     "model": os.environ.get("OPENROUTER_MODEL", "z-ai/glm-5.3:free"),
     "extra": {"provider": {"data_collection": "deny", "require_parameters": True}, "reasoning": {"effort": "low"}}},
)
LLM_SERVICES = [s for s in _SERVICES if s["key"]] if _bool("LLM_ENABLED", True) else []
# Free plans allow about 100 requests a day, so by default the model is asked only when the parser is unsure.
LLM_ALWAYS = _bool("LLM_ALWAYS")
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "6"))
# USD per million tokens, input and output. Zero on the free plans.
LLM_PRICE_IN, LLM_PRICE_OUT = float(os.environ.get("LLM_PRICE_IN", "0")), float(os.environ.get("LLM_PRICE_OUT", "0"))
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
