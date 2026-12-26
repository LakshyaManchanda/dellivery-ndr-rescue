"""PII masking for anything that leaves the process: LLM prompts and logs."""
import logging
import re

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_UPI = re.compile(r"\b[\w.-]{2,}@[a-zA-Z]{2,}\b")
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
_SPACED = re.compile(r"(?<!\d)(?:\d[\s-]?){9,13}\d(?!\d)")
_LONG = re.compile(r"\d{5,}")
_PIN = re.compile(r"(?<!\d)\d{3}\s\d{3}(?!\d)")
_MAP = re.compile(r"(?:https?://)?\S*(?:maps?\.|/maps|goo\.gl)\S*", re.I)
_KEY = re.compile(r"(tms_|gsk_|sk-or-|Bearer\s+|(?<!\d)\d{6,12}:(?=[\w-]{30}))[\w-]+")


def mask(text, known=()):
    """Mask emails, UPI ids, phones, pincodes and any known values (customer name, address)."""
    text = _MAP.sub("[MAP]", _KEY.sub("[SECRET]", str(text)))
    text = _UPI.sub("[UPI]", _EMAIL.sub("[EMAIL]", text))
    for value in sorted({v.strip() for v in known if v and len(v.strip()) > 2}, key=len, reverse=True):
        text = re.sub(re.escape(value), "[REDACTED]", text, flags=re.I)
    text = _PHONE.sub("[PHONE]", text)
    text = _SPACED.sub("[NUMBER]", text)
    text = _PIN.sub("[PIN]", text)
    return _LONG.sub("[NUMBER]", text)


def known_pii(ndr):
    c, a = ndr.get("customer") or {}, ndr.get("address") or {}
    return [c.get("name"), *(c.get("name") or "").split(), c.get("phone"),
            a.get("line1"), a.get("landmark"), a.get("pincode")]


def mask_phone(phone):
    phone = str(phone or "")
    return "•" * max(0, len(phone) - 4) + phone[-4:]


class MaskingFilter(logging.Filter):
    def filter(self, record):
        record.msg, record.args = mask(record.getMessage()), ()
        return True


def setup_logging():
    handler = logging.StreamHandler()
    handler.addFilter(MaskingFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    # httpx logs full URLs at INFO; pincode lookups carry the pincode in the path.
    for name in ("httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
