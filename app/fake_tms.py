"""In-memory TMS that behaves like the sandbox, with fault injection. Used by tests and the eval harness."""
import json
import random
from datetime import date, timedelta

import httpx


class FakeTMS:
    def __init__(self, today, fail=0.0, lose=0.0, seed=1):
        self.today, self.fail, self.lose = today, fail, lose
        self.rng, self.ships, self.ndrs, self.keys, self.calls = random.Random(seed), {}, {}, {}, []
        self.script = []  # faults to apply to the next writes: "500", "lost", "timeout", "429"
        self.unserviceable = {"999999", "302001"}

    def add(self, awb="DLV1", reason="CUSTOMER_NOT_REACHABLE", lang=None, name="Kavya Sharma", brand="Plum",
            remark="Phone switched off, no answer at door", city="Mumbai", phone="9167021521", ndr_id=None):
        addr = {"line1": "108, Civil Lines", "city": city, "pincode": "400013"}
        self.ndrs[awb] = {
            "ndr_id": ndr_id or "N" + awb, "awb": awb, "brand": brand, "reason_code": reason, "courier_remark": remark, "attempt_no": 1,
            "attempted_at": f"{self.today}T04:00:00.000Z", "payment_mode": "COD", "cod_amount": 399,
            "customer": {"name": name, "phone": phone, "preferred_language": lang}, "address": addr,
            "items": [{"sku": "S1", "name": "Kurta", "qty": 1}]}
        self.ships[awb] = {"awb": awb, "status": "NDR", "payment_mode": "COD", "address": addr, "next_attempt": None,
                           "opted_out": False, "payment_link": None, "timeline": [{"event": "DELIVERY_FAILED", "detail": reason}]}
        return awb

    def events(self, awb, kind=None):
        return [e for e in self.ships[awb]["timeline"] if kind in (None, e["event"])]

    def transport(self):
        return httpx.MockTransport(self.handle)

    def handle(self, req):
        path, method = req.url.path, req.method
        self.calls.append((method, path, req.headers.get("Idempotency-Key")))
        fault = self.script.pop(0) if self.script and method == "POST" else None
        if fault == "429":
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": {"code": "RATE_LIMITED"}})
        if fault == "500" or (not fault and self.rng.random() < self.fail):
            return httpx.Response(500, json={"error": {"code": "INTERNAL"}})
        r = self.route(method, path, req)
        if method == "POST" and r.status_code < 300:
            if fault == "timeout":
                raise httpx.ReadTimeout("lost", request=req)
            if fault == "lost" or (not fault and self.rng.random() < self.lose):
                return httpx.Response(502, text="bad gateway")
        return r

    def route(self, method, path, req):
        err = lambda s, c: httpx.Response(s, json={"error": {"code": c, "message": c}})
        parts = path.strip("/").split("/")[1:]
        if parts[0] == "ndr":
            q = req.url.params
            rows = [n for a, n in self.ndrs.items() if (q.get("awb") in (None, a)) and
                    (q.get("status") != "open" or self.ships[a]["status"] == "NDR")]
            page, per = int(q.get("page", 1)), min(50, int(q.get("per_page", 50)))
            return httpx.Response(200, json={"data": rows[(page - 1) * per:page * per], "page": page, "per_page": per,
                                             "total": len(rows), "next_page": page + 1 if page * per < len(rows) else None})
        if parts[0] == "pincodes":
            ok = len(parts[1]) == 6
            return httpx.Response(200, json={"pincode": parts[1], "valid": ok, "serviceable": ok and parts[1] not in self.unserviceable})
        s = self.ships.get(parts[1])
        if not s:
            return err(404, "NOT_FOUND")
        if method == "GET":
            return httpx.Response(200, json=s)
        key, body, action = req.headers.get("Idempotency-Key"), json.loads(req.content or b"{}"), parts[2]
        if key and key in self.keys:
            return httpx.Response(200, json=self.keys[key])
        if s["opted_out"]:
            return err(409, "OPTED_OUT")
        if action == "reattempt":
            d = date.fromisoformat(body["date"])
            if not self.today <= d <= self.today + timedelta(days=3) or d.weekday() == 6:
                return err(422, "BAD_DATE")
            s.update(status="REATTEMPT_SCHEDULED", next_attempt={"date": body["date"], "slot": body["slot"]})
            ev = "REATTEMPT_SCHEDULED", f"{body['date']} {body['slot']}"
        elif action == "address":
            if len(body["pincode"]) != 6:
                return err(422, "BAD_PINCODE")
            if body["pincode"] in self.unserviceable:
                return err(422, "NOT_SERVICEABLE")
            s["address"] = body
            ev = "ADDRESS_UPDATED", body["line1"]
        elif action == "payment-mode":
            s.update(payment_mode="PREPAID_PENDING", payment_link=f"https://pay.example/{parts[1]}")
            ev = "PAYMENT_LINK_SENT", ""
        elif action == "rto":
            s["status"] = "RTO_CONFIRMED"
            ev = "RTO_CONFIRMED", body["reason"]
        else:
            s["opted_out"] = True
            ev = "CUSTOMER_OPTED_OUT", ""
        s["timeline"] = [*s["timeline"], {"event": ev[0], "detail": ev[1]}]
        snapshot = json.loads(json.dumps(s))
        if key:
            self.keys[key] = snapshot
        return httpx.Response(200, json=snapshot)
