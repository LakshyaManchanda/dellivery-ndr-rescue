"""Dellivery TMS client: rate limit, retries with backoff, pagination, idempotent writes.

Facts about the TMS learned by probing the sandbox (see docs/tms-notes.md):
* Reusing an Idempotency-Key with a *different* body silently returns the first result, so a key
  must identify one exact write. Callers pass a key that was persisted together with the payload.
* A 5xx or timeout on a write is ambiguous: it may have been applied. We only ever retry a write
  with the same key.
"""
import logging
import random
import threading
import time
from collections import deque

import httpx

from . import config

log = logging.getLogger("tms")


class TMSError(Exception):
    pass


class TMSUnavailable(TMSError):
    """Retries exhausted. For a write, the outcome is unknown."""


class TMSRejected(TMSError):
    """The TMS understood the request and said no (4xx)."""

    def __init__(self, status, code, message=""):
        super().__init__(f"{status} {code}")
        self.status, self.code, self.message = status, code, message


class RateLimiter:
    """Sliding window. Background callers stop early so that customers are never kept waiting."""

    def __init__(self, rpm, reserved=0, window=60.0, clock=time.monotonic, sleep=time.sleep):
        self.rpm, self.background_rpm = rpm, max(1, rpm - reserved)
        self.window, self.clock, self.sleep = window, clock, sleep
        self.calls, self.blocked_until, self.lock = deque(), 0.0, threading.Lock()

    def acquire(self, deadline, background=False):
        limit = self.background_rpm if background else self.rpm
        while True:
            with self.lock:
                now = self.clock()
                while self.calls and now - self.calls[0] >= self.window:
                    self.calls.popleft()
                wait = max(0.0, self.blocked_until - now)
                if not wait and len(self.calls) < limit:
                    self.calls.append(now)
                    return
                if not wait:
                    wait = self.window - (now - self.calls[len(self.calls) - limit])
            if self.clock() + wait > deadline:
                raise TMSUnavailable("rate limit: no capacity before deadline")
            self.sleep(max(wait, 0.01))

    def block(self, seconds):
        with self.lock:
            self.blocked_until = max(self.blocked_until, self.clock() + seconds)


class TMSClient:
    MAX_ATTEMPTS = 7

    def __init__(self, api_key, base_url=None, transport=None, limiter=None,
                 clock=time.monotonic, sleep=time.sleep):
        self.http = httpx.Client(
            base_url=base_url or config.TMS_BASE_URL, timeout=config.TMS_TIMEOUT, transport=transport,
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "ndr-rescue/1.0"})
        self.clock, self.sleep = clock, sleep
        self.limiter = limiter or RateLimiter(config.TMS_RPM, config.TMS_RESERVED_RPM, clock=clock, sleep=sleep)
        self.pincodes = {}

    def _request(self, method, path, *, params=None, body=None, key=None, background=False, deadline=None):
        deadline = self.clock() + (deadline or config.TMS_DEADLINE)
        headers = {"Idempotency-Key": key} if key else {}
        last = "no attempt"
        for attempt in range(self.MAX_ATTEMPTS):
            self.limiter.acquire(deadline, background)
            retry_after = None
            try:
                r = self.http.request(method, path, params=params, json=body, headers=headers)
                if r.status_code == 429:
                    try:
                        retry_after = float(r.headers.get("Retry-After", 5))
                    except ValueError:
                        retry_after = 5.0
                    self.limiter.block(retry_after)
                    last = "429"
                elif r.status_code >= 500:
                    last = str(r.status_code)
                elif r.status_code >= 400:
                    try:
                        err = r.json().get("error") or {}
                    except (ValueError, AttributeError):
                        err = {}
                    if not isinstance(err, dict):
                        err = {"code": str(err)}
                    raise TMSRejected(r.status_code, err.get("code", "UNKNOWN"), err.get("message", ""))
                else:
                    return r.json()
            except (httpx.TransportError, ValueError) as e:  # timeout, dropped or truncated response
                last = type(e).__name__
            if attempt == self.MAX_ATTEMPTS - 1:
                break
            if retry_after is None:
                wait = min(8.0, 0.25 * 2 ** attempt) * random.uniform(0.7, 1.3)
                if self.clock() + wait > deadline:
                    break
                self.sleep(wait)
            log.info("retry %s %s after %s (attempt %d)", method, path.split("/")[2], last, attempt + 1)
        raise TMSUnavailable(f"{method} failed after retries: {last}")

    # reads
    def ndr(self, awb):
        rows = self._request("GET", "/v1/ndr", params={"awb": awb}).get("data") or []
        return rows[0] if rows else None

    def ndr_page(self, page, status="open", background=True):
        return self._request("GET", "/v1/ndr", params={"status": status, "page": page, "per_page": 50},
                             background=background, deadline=180)

    def iter_open_ndrs(self, from_page=1):
        """Yield every open NDR from the last page back to `from_page`.

        NDRs close while we read, which shifts later rows to earlier pages. Reading forwards would
        skip rows; reading backwards at worst shows one twice.
        """
        first = self.ndr_page(1)
        last = max(1, -(-first["total"] // max(1, first["per_page"])))
        for page in range(last, max(2, from_page) - 1, -1):
            yield from self.ndr_page(page)["data"]
        # Rows may have slid onto page 1 since we read it.
        yield from (self.ndr_page(1) if last > 1 else first)["data"]

    def shipment(self, awb, background=False):
        return self._request("GET", f"/v1/shipments/{awb}", background=background)

    def serviceable(self, pincode):
        if pincode not in self.pincodes:
            r = self._request("GET", f"/v1/pincodes/{pincode}")
            self.pincodes[pincode] = bool(r.get("valid") and r.get("serviceable"))
        return self.pincodes[pincode]

    # writes
    PATHS = {"reattempt": "reattempt", "address": "address", "prepaid": "payment-mode", "rto": "rto",
             "opt_out": "opt-out"}

    def write(self, kind, awb, payload, key, background=False):
        if not key:
            raise ValueError("TMS writes need an idempotency key")
        return self._request("POST", f"/v1/shipments/{awb}/{self.PATHS[kind]}", body=payload, key=key,
                             background=background)

    def register_webhook(self, url):
        return self._request("POST", "/v1/webhooks", body={"url": url}, background=True)

    def create_test_ndr(self, reason, language, name):
        body = {"reason_code": reason, "customer_name": name}
        if language:
            body["language"] = language
        return self._request("POST", "/v1/sandbox/ndr", body=body)


def applied(kind, payload, shipment):
    """Does the shipment state show that this write took effect?"""
    if kind == "reattempt":
        n = shipment.get("next_attempt") or {}
        return (shipment.get("status") == "REATTEMPT_SCHEDULED"
                and (n.get("date"), n.get("slot")) == (payload["date"], payload["slot"]))
    if kind == "address":
        a = shipment.get("address") or {}
        return all((a.get(k) or "") == (payload.get(k) or "") for k in ("line1", "landmark", "pincode"))
    if kind == "prepaid":
        return str(shipment.get("payment_mode", "")).upper().startswith("PREPAID")
    if kind == "rto":
        return shipment.get("status") == "RTO_CONFIRMED"
    if kind == "opt_out":
        return bool(shipment.get("opted_out"))
    return False
