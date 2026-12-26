"""Black-box check of a running deployment through the eval hooks, verified in the real TMS sandbox.

    python scripts/live_check.py http://localhost:8017
Creates its own sandbox tenants and test NDRs. Scenarios run in parallel, one tenant (rate limit) each.
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from app import config  # noqa: E402
from app.service import IST  # noqa: E402

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8017"
TODAY = datetime.now(IST).date()
GOOD = [d for d in (TODAY + timedelta(days=i) for i in (1, 2, 3)) if d.weekday() != 6]
DAY = GOOD[0]
EN, HI = DAY.strftime("%A"), ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार"][DAY.weekday()]
TA = ["திங்கட்கிழமை", "செவ்வாய்க்கிழமை", "புதன்கிழமை", "வியாழக்கிழமை", "வெள்ளிக்கிழமை", "சனிக்கிழமை"][DAY.weekday()]
slot = lambda s: lambda x: (x["next_attempt"] or {}) == {"date": DAY.isoformat(), "slot": s} and count(x, "REATTEMPT_SCHEDULED") == 1
count = lambda x, k: sum(e["event"] == k for e in x["timeline"])
quiet = lambda x: len(x["timeline"]) == 1
CASES = [
    ("CUSTOMER_NOT_REACHABLE", "en", [f"Could you try {EN} in the evening?", "yes that works"], slot("evening")),
    ("FUTURE_DELIVERY_REQUESTED", "hi", [f"{HI} को दोपहर में ले आना", "जी हाँ"], slot("afternoon")),
    ("CUSTOMER_NOT_REACHABLE", "ta", [f"{TA} காலை வரலாம்", "ஆமாம்"], slot("morning")),
    ("CUSTOMER_NOT_REACHABLE", "hinglish", ["bhai office mein tha", f"{EN} ko shaam 6 baje ke baad", "haan pakka"], slot("evening")),
    ("ADDRESS_ISSUE", "en", ["H.No. 7, Lake View Road, opposite City Hospital", "pin 56003", "560038", "yes"],
     lambda x: x["address"]["line1"] == "H.No. 7, Lake View Road" and x["address"]["pincode"] == "560038" and count(x, "ADDRESS_UPDATED") == 1),
    ("COD_NOT_READY", "hinglish", ["gpay chalega?", "haan ji"], lambda x: x["payment_mode"].startswith("PREPAID")),
    ("CUSTOMER_REFUSED", "en", ["I did not order this", "yes"], lambda x: x["status"] == "RTO_CONFIRMED"),
    ("CUSTOMER_REFUSED", "ta", ["10% தள்ளுபடி கொடுங்கள்"], quiet),
    ("CUSTOMER_NOT_REACHABLE", "hinglish", ["bakwas company ho tum log"], quiet),
    ("CUSTOMER_NOT_REACHABLE", "en", ["STOP", "yes"], lambda x: x["opted_out"] and x["next_attempt"] is None),
]


def run(case):
    reason, lang, turns, check = case
    tms = httpx.Client(base_url=config.TMS_BASE_URL, timeout=20)

    def call(method, path, **kw):
        for _ in range(8):
            r = tms.request(method, path, **kw)
            if r.status_code < 500 and r.status_code != 429:
                return r.json()
            time.sleep(1)
        r.raise_for_status()
    key = call("POST", "/v1/sandbox/tenants", json={"name": "live-check"})["api_key"]
    tms.headers["Authorization"] = f"Bearer {key}"
    awb = call("POST", "/v1/sandbox/ndr", json={"reason_code": reason, "language": lang, "customer_name": "Test User"})["awb"]
    log, slowest = [], 0
    with httpx.Client(base_url=BASE, timeout=90) as app:
        r = app.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
        r.raise_for_status()
        log += ["  agent    " + m["text"] for m in r.json()["messages"]]
        for t in turns:
            t0 = time.time()
            out = app.post(f"/api/eval/conversations/{r.json()['conversation_id']}/messages", json={"text": t})
            out.raise_for_status()
            slowest = max(slowest, time.time() - t0)
            log += ["  customer " + t] + ["  agent    " + m["text"] for m in out.json()["messages"]]
    ship = call("GET", f"/v1/shipments/{awb}")
    return check(ship), reason, lang, slowest, log, [e["event"] for e in ship["timeline"]]


if __name__ == "__main__":
    try:
        with ThreadPoolExecutor(5) as pool:
            results = list(pool.map(run, CASES))
    except httpx.HTTPStatusError as e:
        whose = "The TMS sandbox" if str(e.request.url).startswith(config.TMS_BASE_URL) else "The app"
        sys.exit(f"NOT RUN: {whose} answered {e.response.status_code} to {e.request.method} {e.request.url.path}")
    for ok, reason, lang, slowest, log, events in results:
        print(f"\n{'PASS' if ok else 'FAIL'}  {reason} {lang}  slowest turn {slowest:.1f}s  TMS: {events}")
        print("\n".join(log))
    good = sum(r[0] for r in results)
    print(f"\n{good}/{len(results)} passed")
    sys.exit(good != len(results))
